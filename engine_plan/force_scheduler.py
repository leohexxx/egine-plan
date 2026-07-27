"""允许加班时的工期评估。

这里没有 A/B/C 独立班组，也不假设三班倒。现有人员仍是同一人员池；
用户可以为每个工种填写每日最长工作时长，范围为 8～12 小时。算法
在解码时执行个人每日上限，并在完成后再次逐人、逐日复核。若复核
不满足，结果会明确提示，但主流程仍正常返回。
"""
from collections import defaultdict
from dataclasses import dataclass, field
import math
from typing import Optional

from engine_plan.models import Project, Worker, ScheduleResult
from engine_plan.orchestrator import _run_min_time
from engine_plan.ga import GAConfig
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.config import DEFAULT_DAILY_HOURS, MAX_DAILY_HOURS


def build_overtime_calendar_config(daily_hours: float) -> dict:
    """构建工作日加班日历，保留午休且不自动占用周末。"""
    hours = min(MAX_DAILY_HOURS, max(DEFAULT_DAILY_HOURS, daily_hours))
    afternoon_end = 18.0 + (hours - DEFAULT_DAILY_HOURS)
    end_hour = int(afternoon_end)
    end_minute = int(round((afternoon_end - end_hour) * 60))
    end_text = f"{end_hour:02d}:{end_minute:02d}"
    weekday_slots = [["08:00", "12:00"], ["14:00", end_text]]
    return {
        "default": {
            "Monday": weekday_slots,
            "Tuesday": weekday_slots,
            "Wednesday": weekday_slots,
            "Thursday": weekday_slots,
            "Friday": weekday_slots,
            "Saturday": [],
            "Sunday": [],
        },
        "overtime_threshold": 4,
        "overrides": {},
    }


@dataclass
class ForceScheduleResult:
    """加班候选排程及逐人逐日复核结果。"""

    schedule: Optional[ScheduleResult] = None
    mode: str = "overtime"
    daily_hours: float = DEFAULT_DAILY_HOURS
    daily_hour_limits: dict[str, float] = field(default_factory=dict)
    daily_limits_satisfied: bool = True
    daily_limit_violations: list[str] = field(default_factory=list)
    makespan_h: float = 0.0
    makespan_days: float = 0.0
    calendar_days: float = 0.0
    target_deadline: Optional[float] = None
    deadline_achievable: bool = True
    bottleneck_trade: str = ""
    bottleneck_utilization: float = 0.0
    elapsed_s: float = 0.0


def _validated_limits(
    trade_index: dict[str, list[Worker]],
    limits: Optional[dict[str, float]],
) -> dict[str, float]:
    result = {}
    for trade in trade_index:
        default = (
            MAX_DAILY_HOURS
            if limits is None else DEFAULT_DAILY_HOURS
        )
        value = (limits or {}).get(trade, default)
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            numeric = DEFAULT_DAILY_HOURS
        if not math.isfinite(numeric):
            numeric = DEFAULT_DAILY_HOURS
        result[trade] = min(
            MAX_DAILY_HOURS, max(DEFAULT_DAILY_HOURS, numeric)
        )
    return result


def evaluate_daily_hour_limits(
    schedule: ScheduleResult,
    limits: dict[str, float],
) -> list[str]:
    """返回逐人逐日超过工种上限的可读反馈。"""
    usage: dict[tuple[str, int], float] = defaultdict(float)
    worked_trades: dict[tuple[str, int], set[str]] = defaultdict(set)
    for step in schedule.step_schedules.values():
        intervals = step.occupied_intervals or [(step.start, step.end)]
        for name in step.assigned_names:
            trade = step.assigned_trades.get(name, "ANY")
            for start, end in intervals:
                day = math.floor(start / 24.0)
                cursor = start
                while cursor < end:
                    day_end = (math.floor(cursor / 24.0) + 1) * 24.0
                    part_end = min(end, day_end)
                    usage[(name, day)] += part_end - cursor
                    worked_trades[(name, day)].add(trade)
                    cursor = part_end

    violations = []
    for (name, day), hours in sorted(usage.items()):
        trades = worked_trades[(name, day)]
        limit = min(
            (limits.get(trade, DEFAULT_DAILY_HOURS) for trade in trades),
            default=DEFAULT_DAILY_HOURS,
        )
        if hours > limit + 1e-9:
            trade_text = "/".join(sorted(trades))
            violations.append(
                f"{name} 第{day + 1}天以{trade_text}工作 {hours:.1f}h，"
                f"超过当日所做工种的最低填写上限 {limit:.1f}h"
            )
    return violations


def force_schedule_shortest(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    ga_config: GAConfig = None,
    base_date: str = "2026-06-19",
    verbose: bool = True,
    daily_hour_limits: Optional[dict[str, float]] = None,
) -> ForceScheduleResult:
    """在填写的每日工时上限下求候选最短工期。"""
    return _run_force_schedule(
        projects, workers, trade_index,
        target_deadline=None,
        ga_config=ga_config,
        base_date=base_date,
        verbose=verbose,
        daily_hour_limits=daily_hour_limits,
    )


def force_schedule_to_deadline(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    target_hours: float,
    ga_config: GAConfig = None,
    base_date: str = "2026-06-19",
    verbose: bool = True,
    daily_hour_limits: Optional[dict[str, float]] = None,
) -> ForceScheduleResult:
    """检查填写的每日工时上限能否满足目标工期。"""
    return _run_force_schedule(
        projects, workers, trade_index,
        target_deadline=target_hours,
        ga_config=ga_config,
        base_date=base_date,
        verbose=verbose,
        daily_hour_limits=daily_hour_limits,
    )


def _run_force_schedule(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    target_deadline: float = None,
    ga_config: GAConfig = None,
    base_date: str = "2026-06-19",
    verbose: bool = True,
    daily_hour_limits: Optional[dict[str, float]] = None,
) -> ForceScheduleResult:
    import time

    if ga_config is None:
        ga_config = GAConfig(pop_size=50, max_gens=50)
    if target_deadline is not None and (
        not math.isfinite(target_deadline) or target_deadline <= 0
    ):
        raise ValueError("目标工期必须是大于 0 的有限数")

    limits = _validated_limits(trade_index, daily_hour_limits)
    max_hours = max(limits.values(), default=DEFAULT_DAILY_HOURS)
    result = ForceScheduleResult(
        target_deadline=target_deadline,
        daily_hours=max_hours,
        daily_hour_limits=limits,
    )
    calendar = WorkingCalendar(
        build_overtime_calendar_config(max_hours), base_date=base_date
    )

    if verbose:
        print(
            f"\n  [overtime] 同一人员池加班模式：基准8h，"
            f"单人上限不超过{MAX_DAILY_HOURS:g}h/天"
        )
        print(
            "  [overtime] 工种上限: "
            + "、".join(f"{trade}={hours:g}h" for trade, hours in limits.items())
        )

    started = time.time()
    schedule = _run_min_time(
        projects=projects,
        workers=workers,
        trade_index=trade_index,
        ga_config=ga_config,
        cache=None,
        event_id=None,
        seed_ratio=0.3,
        calendar=calendar,
        do_bottleneck=True,
        resource_limits=limits,
    )
    result.elapsed_s = time.time() - started
    if schedule is None:
        return result

    result.schedule = schedule
    result.makespan_h = schedule.makespan
    result.makespan_days = schedule.makespan / max_hours
    result.calendar_days = schedule.total_calendar_days
    result.daily_limit_violations = evaluate_daily_hour_limits(schedule, limits)
    result.daily_limits_satisfied = not result.daily_limit_violations

    if target_deadline is not None:
        target_days = target_deadline / DEFAULT_DAILY_HOURS
        result.deadline_achievable = (
            result.makespan_days <= target_days
            and result.daily_limits_satisfied
        )
    if schedule.bottleneck:
        result.bottleneck_trade = schedule.bottleneck.primary_bottleneck
        if schedule.bottleneck.trades:
            result.bottleneck_utilization = (
                schedule.bottleneck.trades[0].utilization
            )

    if verbose:
        print(
            f"  [overtime] 候选工期: {result.makespan_h:.1f}h "
            f"({result.makespan_days:.1f}工作天)"
        )
        if result.daily_limit_violations:
            print("  [overtime] ⚠ 候选排程超过以下填写上限：")
            for warning in result.daily_limit_violations[:10]:
                print(f"    - {warning}")
        else:
            print("  [overtime] ✓ 逐人逐日工时复核通过")
        if target_deadline is not None:
            status = "满足" if result.deadline_achievable else "不满足"
            print(f"  [overtime] 目标 {target_deadline:.1f}h：{status}")

    return result
