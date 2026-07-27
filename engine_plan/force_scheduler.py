"""
强行调整工期 V6 — 逻辑一专属（紧急抢修模式）

🆕 V6: 三组人员轮换制
  三班倒覆盖 12h/天，但每名工人每天只工作 8h（一个班次）。
  通过 A/B/C 三组轮换实现全天候覆盖:
    A组(白班): 08:00-12:00 + 14:00-18:00 (8h)
    B组(中班): 14:00-18:00 + 20:00-24:00 (8h)
    C组(夜班): 20:00-24:00 + 次日08:00-12:00 (8h)
  一组工作时另外两组休息，人员需求约为正常模式的 1.5 倍。

⚠️ 此模式仅适用于人员极度紧缺、必须强制压缩工期的紧急抢修场景。
   实际执行需符合劳动法规关于工时和休息的规定。

用法:
  result = force_schedule_shortest(projects, workers, trade_index, ...)
  result = force_schedule_to_deadline(projects, workers, ..., target_hours)
"""
from dataclasses import dataclass, field
from typing import Optional

from engine_plan.models import Project, Worker, ScheduleResult
from engine_plan.reader import build_worker_trade_index
from engine_plan.orchestrator import _run_min_time
from engine_plan.ga import GAConfig
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.bottleneck import BottleneckAnalyzer


# 三班倒时段配置（12h/天覆盖）
THREE_SHIFT_SCHEDULE = {
    "Monday":    [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
    "Tuesday":   [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
    "Wednesday": [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
    "Thursday":  [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
    "Friday":    [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
    "Saturday":  [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
    "Sunday":    [["08:00", "12:00"], ["14:00", "18:00"], ["20:00", "24:00"]],
}

THREE_SHIFT_CONFIG = {
    "default": THREE_SHIFT_SCHEDULE,
    "overtime_threshold": 4,
    "overrides": {},
}

THREE_SHIFT_DAILY_HOURS = 12.0
NORMAL_DAILY_HOURS = 8.0
# 🆕 V6: 三班倒人员倍率（12h覆盖需要 1.5x 8h标准人力）
THREE_SHIFT_WORKER_MULTIPLIER = THREE_SHIFT_DAILY_HOURS / NORMAL_DAILY_HOURS  # 1.5


@dataclass
class ForceScheduleResult:
    """强行调工期结果"""
    schedule: Optional[ScheduleResult] = None
    mode: str = "three_shift"                      # 三班倒
    daily_hours: float = THREE_SHIFT_DAILY_HOURS
    makespan_h: float = 0.0
    makespan_days: float = 0.0
    calendar_days: float = 0.0
    target_deadline: Optional[float] = None        # 用户目标
    deadline_achievable: bool = True               # 是否达成目标
    bottleneck_trade: str = ""
    bottleneck_utilization: float = 0.0
    elapsed_s: float = 0.0


def force_schedule_shortest(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    ga_config: GAConfig = None,
    base_date: str = "2026-06-19",
    verbose: bool = True,
) -> ForceScheduleResult:
    """
    三班倒下求最短工期（不设目标）。
    """
    return _run_force_schedule(
        projects, workers, trade_index,
        target_deadline=None,
        ga_config=ga_config,
        base_date=base_date,
        verbose=verbose,
    )


def force_schedule_to_deadline(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    target_hours: float,
    ga_config: GAConfig = None,
    base_date: str = "2026-06-19",
    verbose: bool = True,
) -> ForceScheduleResult:
    """
    三班倒下检查能否达成目标工期。
    """
    return _run_force_schedule(
        projects, workers, trade_index,
        target_deadline=target_hours,
        ga_config=ga_config,
        base_date=base_date,
        verbose=verbose,
    )


def _run_force_schedule(
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    target_deadline: float = None,
    ga_config: GAConfig = None,
    base_date: str = "2026-06-19",
    verbose: bool = True,
) -> ForceScheduleResult:
    """三班倒排程核心逻辑"""
    import time

    if ga_config is None:
        ga_config = GAConfig(pop_size=50, max_gens=50)

    result = ForceScheduleResult()
    result.target_deadline = target_deadline

    # 构建三班倒日历
    calendar = WorkingCalendar(THREE_SHIFT_CONFIG, base_date=base_date)

    if verbose:
        print(f"\n  [force] 三班倒紧急模式: 08-12/14-18/20-24 (12h/天, A/B/C三组轮换, 不休)")
        print(f"  [force] ⚠️ 人员需求约为正常 1.5x (每组只工作8h/天)")
        if target_deadline:
            print(f"  [force] 目标工期: {target_deadline:.1f}h ({target_deadline/THREE_SHIFT_DAILY_HOURS:.1f}天)")

    t0 = time.time()
    schedule = _run_min_time(
        projects=projects,
        workers=workers,
        trade_index=trade_index,
        ga_config=ga_config,
        cache=None,       # 不用缓存
        event_id=None,
        seed_ratio=0.3,
        calendar=calendar,
        do_bottleneck=True,
        resource_limits=None,
    )
    result.elapsed_s = time.time() - t0

    if schedule is None:
        return result

    result.schedule = schedule
    result.makespan_h = schedule.makespan
    result.makespan_days = schedule.makespan / THREE_SHIFT_DAILY_HOURS
    result.calendar_days = schedule.total_calendar_days

    # 检查是否达成目标
    if target_deadline is not None:
        result.deadline_achievable = schedule.makespan <= target_deadline

    # 瓶颈
    if schedule.bottleneck:
        result.bottleneck_trade = schedule.bottleneck.primary_bottleneck
        if schedule.bottleneck.trades:
            result.bottleneck_utilization = schedule.bottleneck.trades[0].utilization

    if verbose:
        print(f"  [force] 三班倒工期: {result.makespan_h:.1f}h "
              f"({result.makespan_days:.1f}天, {result.calendar_days:.1f}自然天)")
        if target_deadline:
            status = "达成" if result.deadline_achievable else f"未达成 (差{schedule.makespan - target_deadline:.1f}h)"
            print(f"  [force] 目标{target_deadline:.0f}h → {status}")
        if result.bottleneck_trade:
            print(f"  [force] 瓶颈: {result.bottleneck_trade} (利用率{result.bottleneck_utilization:.1%})")

    return result
