"""工期、人员和加班之间的可选择排程方案。

方案在用户选择前一次性计算并保存在 ``PlanningOptions`` 中。选择方案
只切换已保存的结果，不会再次运行 GA 或最少人员求解器。
"""
from dataclasses import dataclass, field
import math
from typing import Callable, Optional

from engine_plan.ga import GAConfig
from engine_plan.models import Project, Worker, ScheduleResult
from engine_plan.min_people_solver import MinPeopleResult
from engine_plan.working_calendar import WorkingCalendar


@dataclass
class ScheduleOption:
    kind: str
    title: str
    feasible: bool
    summary: str
    schedule: Optional[ScheduleResult] = None
    target_deadline: Optional[float] = None
    extra_workers: dict[str, int] = field(default_factory=dict)
    extension_hours: float = 0.0
    min_people_result: Optional[MinPeopleResult] = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class PlanningOptions:
    """一组已经计算完成、可直接选择的方案。"""

    target_deadline: Optional[float]
    options: dict[str, ScheduleOption] = field(default_factory=dict)
    selected_kind: Optional[str] = None

    def select(self, kind: str) -> ScheduleOption:
        if kind not in self.options:
            raise KeyError(f"未知方案: {kind}")
        option = self.options[kind]
        if not option.feasible:
            raise ValueError(f"方案当前不可选: {option.summary}")
        self.selected_kind = kind
        return option


def calculate_extra_workers(
    projects: list[Project],
    trade_index: dict[str, list[Worker]],
    required_counts: dict[str, int],
) -> dict[str, int]:
    """按工种所需实际人数计算增员数。

    厂部熟悉度只用于人员选择顺序，不折算人数或产能，因此这里严格
    按“1 名人员 = 1 名人员”核算。
    """
    # 把每个工种所需人数展开为“实际人员槽位”，再用二分图匹配把
    # 现有人员分配到槽位。多证人员只能占一个槽位，不能在两个工种
    # 的人数核算中重复计数。
    slots: list[tuple[str, int]] = []
    slot_candidates: dict[tuple[str, int], list[str]] = {}
    for trade, required in sorted(required_counts.items()):
        candidates = sorted(
            {worker.name for worker in trade_index.get(trade, [])}
        )
        for index in range(max(0, int(required))):
            slot = (trade, index)
            slots.append(slot)
            slot_candidates[slot] = candidates

    slots.sort(
        key=lambda slot: (
            len(slot_candidates[slot]),
            slot[0],
            slot[1],
        )
    )
    worker_to_slot: dict[str, tuple[str, int]] = {}

    def augment(slot: tuple[str, int], seen: set[str]) -> bool:
        for name in slot_candidates[slot]:
            if name in seen:
                continue
            seen.add(name)
            previous = worker_to_slot.get(name)
            if previous is None or augment(previous, seen):
                worker_to_slot[name] = slot
                return True
        return False

    extra: dict[str, int] = {}
    for slot in slots:
        if not augment(slot, set()):
            trade = slot[0]
            extra[trade] = extra.get(trade, 0) + 1
    return extra


def precompute_planning_options(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    *,
    target_deadline: Optional[float] = None,
    ga_config: Optional[GAConfig] = None,
    calendar: Optional[WorkingCalendar] = None,
    cached_shortest: Optional[ScheduleResult] = None,
    min_time_runner: Optional[Callable[[], ScheduleResult]] = None,
    min_people_runner: Optional[Callable[[float], MinPeopleResult]] = None,
) -> PlanningOptions:
    """预计算可选择方案。

    ``target_deadline`` 使用工作小时；未指定时只计算固定人员的最短
    工期。指定后，如当前人员无法满足目标，再计算增员方案，并同时
    保存固定人员下需要延长工期的方案。
    """
    if target_deadline is not None and (
        not math.isfinite(target_deadline) or target_deadline <= 0
    ):
        raise ValueError("目标工期必须是大于 0 的有限数")

    config = ga_config or GAConfig()
    result = PlanningOptions(target_deadline=target_deadline)

    if cached_shortest is not None:
        shortest = cached_shortest
    elif min_time_runner is not None:
        shortest = min_time_runner()
    else:
        from engine_plan.orchestrator import _run_min_time

        shortest = _run_min_time(
            projects, workers, trade_index,
            ga_config=config,
            cache=None,
            event_id=None,
            seed_ratio=0.3,
            calendar=calendar,
            do_bottleneck=True,
            resource_limits=None,
        )

    if shortest is None:
        result.options["shortest"] = ScheduleOption(
            kind="shortest",
            title="固定人员最短工期",
            feasible=False,
            summary="当前数据无法生成完整排程",
        )
        return result

    result.options["shortest"] = ScheduleOption(
        kind="shortest",
        title="固定人员最短工期",
        feasible=True,
        summary=f"现有人员最短可在 {shortest.makespan:.1f} 工作小时完成",
        schedule=shortest,
    )

    if target_deadline is None:
        return result
    extension = max(0.0, shortest.makespan - target_deadline)
    result.options["extend_deadline"] = ScheduleOption(
        kind="extend_deadline",
        title="人员固定，延长工期",
        feasible=True,
        summary=(
            f"保持现有人员，目标需延长 {extension:.1f} 工作小时，"
            f"调整到 {shortest.makespan:.1f} 工作小时"
            if extension > 0
            else "现有人员已可在目标工期内完成，无需延长"
        ),
        schedule=shortest,
        target_deadline=target_deadline,
        extension_hours=extension,
    )

    if shortest.makespan <= target_deadline:
        result.options["add_people"] = ScheduleOption(
            kind="add_people",
            title="工期固定，增加人员",
            feasible=True,
            summary="现有人员已可满足目标工期，无需增加人员",
            schedule=shortest,
            target_deadline=target_deadline,
        )
        return result

    if min_people_runner is not None:
        min_people = min_people_runner(target_deadline)
    else:
        from engine_plan.min_people_solver import solve_min_people

        min_people = solve_min_people(
            projects,
            trade_index,
            target_deadline=target_deadline,
            ga_config=config,
            calendar=calendar,
            verbose=False,
        )

    extra = calculate_extra_workers(
        projects, trade_index, min_people.trade_worker_counts
    )
    feasible = bool(min_people.converged and min_people.schedule)
    total_extra = sum(extra.values())
    result.options["add_people"] = ScheduleOption(
        kind="add_people",
        title="工期固定，增加人员",
        feasible=feasible,
        summary=(
            f"建议增加 {total_extra} 人："
            + "、".join(f"{trade} {count} 人" for trade, count in extra.items())
            if extra
            else "不需增员；当前不足来自依赖或日历约束"
        ),
        schedule=min_people.schedule,
        target_deadline=target_deadline,
        extra_workers=extra,
        min_people_result=min_people,
        warnings=(
            []
            if feasible
            else ["最少人员求解尚未收敛，该方案仅供估算，暂不可直接选择"]
        ),
    )
    return result
