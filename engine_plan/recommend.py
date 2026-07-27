"""
人员推荐引擎 V4

提供查询接口：输入期望工期天数 → 返回三种方案:
  方案A（延长工时）：每天工作时段延长
  方案B（增加人力）：最少需要增加哪些工种
  方案C（混合方案）：时间 + 人力同时调整
"""
from engine_plan.models import (
    Project, Worker, ScheduleResult, BottleneckReport,
    RecommendationResult, TimeExtensionPlan, AddWorkerPlan, CombinedPlan
)
from engine_plan.working_calendar import WorkingCalendar


def recommend(
    target_days: float,
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    current_result: ScheduleResult,
    bottleneck: BottleneckReport,
    calendar: WorkingCalendar = None,
) -> RecommendationResult:
    """
    人员推荐引擎。

    输入: 期望工期（天）
    输出: 三种方案
    """
    result = RecommendationResult()
    result.target_days = target_days

    # 当前工期（天）
    current_days = current_result.total_calendar_days
    if current_days <= 0:
        current_days = current_result.makespan / 8.0
    result.current_days = round(current_days, 1)

    # 理论最小工期
    theoretical_min_days = bottleneck.theoretical_makespan / 8.0 if bottleneck else target_days
    result.theoretical_min_days = round(theoretical_min_days, 1)

    if target_days < theoretical_min_days:
        print(f"⚠️ 警告: 目标 {target_days} 天低于理论最优 {theoretical_min_days:.1f} 天")

    # 当前每天默认工作小时
    daily_hours = 8.0

    # ratio = 当前工期 / 目标工期
    ratio = current_days / target_days if target_days > 0 else 1.0

    # ---- 方案A: 延长工时 ----
    plan_a = TimeExtensionPlan()
    needed_daily = daily_hours * ratio

    if needed_daily <= 16:
        plan_a.extra_hours_per_day = round(needed_daily - daily_hours, 1)
        plan_a.estimated_days = round(current_days * daily_hours / needed_daily, 1)
        plan_a.requires_weekend = False
        # 建议时段
        if needed_daily <= 12:
            plan_a.new_daily_schedule = [
                ("08:00", "12:00"),
                ("14:00", f"{int(14 + needed_daily - 4):02d}:00"),
            ]
        else:
            plan_a.new_daily_schedule = [
                ("08:00", "12:00"),
                ("14:00", f"{int(14 + min(8, needed_daily - 4)):02d}:00"),
            ]
            plan_a.requires_weekend = needed_daily > 12
    else:
        plan_a.extra_hours_per_day = 8.0
        plan_a.estimated_days = round(current_days * daily_hours / 16.0, 1)
        plan_a.requires_weekend = True
        plan_a.new_daily_schedule = [
            ("08:00", "12:00"),
            ("14:00", "18:00"),
            ("19:00", "23:00"),
        ]

    result.plan_a = plan_a

    # ---- 方案B: 增加人力 ----
    plan_b = AddWorkerPlan()
    workers_to_add: dict[str, int] = {}

    if bottleneck and bottleneck.trades:
        for trade_analysis in bottleneck.trades:
            if trade_analysis.bottleneck_level in ("严重", "紧张"):
                current_count = trade_analysis.worker_count
                needed_count = max(1, int(current_count * ratio + 0.5))
                if needed_count > current_count:
                    workers_to_add[trade_analysis.trade] = needed_count - current_count

    if not workers_to_add and bottleneck and bottleneck.trades:
        # 至少增加首要瓶颈
        top = bottleneck.trades[0]
        workers_to_add[top.trade] = max(1, int(top.worker_count * (ratio - 1) + 0.5))

    plan_b.workers_to_add = workers_to_add
    plan_b.total_new_workers = sum(workers_to_add.values())
    plan_b.estimated_days = round(current_days / max(ratio, 1.0), 1)
    plan_b.cost_estimate = (
        f"需增加 {plan_b.total_new_workers} 人"
        if plan_b.total_new_workers > 0
        else "当前人力可满足目标"
    )
    result.plan_b = plan_b

    # ---- 方案C: 混合方案 ----
    plan_c = CombinedPlan()
    extra_hours = 1.0  # 每天多1小时
    adjusted_ratio = ratio / ((daily_hours + extra_hours) / daily_hours)

    mixed_workers: dict[str, int] = {}
    if bottleneck and bottleneck.trades:
        for trade_analysis in bottleneck.trades:
            if trade_analysis.bottleneck_level == "严重":
                current_count = trade_analysis.worker_count
                needed_count = max(1, int(current_count * adjusted_ratio + 0.5))
                if needed_count > current_count:
                    mixed_workers[trade_analysis.trade] = needed_count - current_count

    plan_c.time_extension = TimeExtensionPlan(
        extra_hours_per_day=extra_hours,
        new_daily_schedule=[("08:00", "12:00"), ("14:00", "19:00")],
        estimated_days=round(current_days / ((daily_hours + extra_hours) / daily_hours), 1),
    )
    plan_c.workers_to_add = mixed_workers
    plan_c.estimated_days = round(current_days / (
        (daily_hours + extra_hours) / daily_hours * max(1, adjusted_ratio)
    ), 1)
    result.plan_c = plan_c

    return result
