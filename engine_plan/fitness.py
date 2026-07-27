"""
适应度函数 V6.1 — 双模式清晰分离 + 配置化惩罚系数

  fitness_min_time:    定人员 → 最短工期（逻辑一）
                       目标: 最小化 makespan
                       惩罚: 跨天、班组切换、作业区不熟悉、项目插空

  fitness_min_people:  定工期 → 最少人力（逻辑二）
                       目标: 最小化总人数
                       惩罚: 超工期重罚
                       注: 逻辑二的实际求解在 min_people_solver.py，
                           此函数保留用于 GA 内评估（如有需要）

V6.1: 惩罚系数迁移到 config.py，过载惩罚改为阶梯式
"""
from bisect import bisect_left
from engine_plan.decoder import ScheduleResult
from engine_plan.config import (
    P_OVERDUE, P_CROSS_DAY, P_TEAM_SWITCH, P_ZONE_UNFAMILIAR,
    P_PROJECT_GAP, P_IDLE_TIME, P_ZONE_SWITCH,
    P_OVERLOAD_MILD, P_OVERLOAD_MODERATE, P_OVERLOAD_SEVERE,
)


# ============================================================
# 辅助统计函数
# ============================================================

def _hours_to_days(hours: float) -> int:
    return int(hours // 8)


def count_cross_day_steps(schedule: ScheduleResult) -> int:
    """统计跨天工序数"""
    count = 0
    for s in schedule.step_schedules.values():
        if _hours_to_days(s.end) > _hours_to_days(s.start):
            count += 1
    return count


def count_team_switches(schedule: ScheduleResult) -> int:
    """统计班组切换次数（同一人被分配到不同项目的次数）"""
    person_assignments: dict[str, list[tuple[float, str]]] = {}
    for s in schedule.step_schedules.values():
        for name in s.assigned_names:
            if name not in person_assignments:
                person_assignments[name] = []
            person_assignments[name].append((s.start, s.proj_id))

    switches = 0
    for name, assigns in person_assignments.items():
        assigns.sort(key=lambda x: x[0])
        for i in range(1, len(assigns)):
            if assigns[i][1] != assigns[i - 1][1]:
                switches += 1
    return switches


def calc_zone_penalty(schedule: ScheduleResult) -> float:
    """计算作业区不熟悉惩罚"""
    total = 0.0
    for s in schedule.step_schedules.values():
        for name, zone, penalty in s.zone_penalties:
            total += penalty * P_ZONE_UNFAMILIAR
    return total


def count_zone_switches(schedule: ScheduleResult) -> int:
    """
    统计跨作业区切换次数。

    对每名工人，按时间顺序追踪其被分配的作业区序列。
    每次作业区变化（如从炼铁厂切换到冷轧厂），计数器+1。
    这惩罚了跨区域的无效移动时间。

    修正版：使用 StepSchedule.zone 字段追踪所有工人的作业区，
    而非仅追踪 zone_penalties 中熟悉度<100%的工人。
    """
    # 按人员收集 (start_time, zone) 序列
    person_zones: dict[str, list[tuple[float, str]]] = {}
    for s in schedule.step_schedules.values():
        zone = s.zone or ""
        if not zone:
            # 回退：从 zone_penalties 提取（兼容旧数据）
            if s.zone_penalties:
                zone = s.zone_penalties[0][1]
            else:
                continue
        for name in s.assigned_names:
            if name not in person_zones:
                person_zones[name] = []
            person_zones[name].append((s.start, zone))

    switches = 0
    for name, assignments in person_zones.items():
        assignments.sort(key=lambda x: x[0])
        for i in range(1, len(assignments)):
            if assignments[i][1] != assignments[i - 1][1]:
                switches += 1

    return switches


def count_project_gaps(schedule: ScheduleResult) -> int:
    """
    统计项目插空次数（同一项目前后工序间被其他项目插入）。

    O(S log S): 对每个项目的相邻工序区间做二分查找。
    """
    proj_steps: dict[str, list] = {}
    for s in schedule.step_schedules.values():
        proj_steps.setdefault(s.proj_id, []).append(s)

    foreign_starts = sorted(
        (s.start, s.proj_id) for s in schedule.step_schedules.values()
    )

    gap_count = 0
    for proj_id, steps in proj_steps.items():
        steps.sort(key=lambda s: s.start)
        for i in range(len(steps) - 1):
            a = steps[i]
            b = steps[i + 1]
            if a.end >= b.start - 0.01:
                continue
            idx = bisect_left(foreign_starts, (a.end, ''))
            while idx < len(foreign_starts) and foreign_starts[idx][0] < b.start:
                if foreign_starts[idx][1] != proj_id:
                    gap_count += 1
                    break
                idx += 1
    return gap_count


def build_resource_profile(schedule: ScheduleResult) -> dict[str, int]:
    """提取各工种投入的峰值人数"""
    profile: dict[str, int] = {}
    for s in schedule.step_schedules.values():
        for trade, count in s.workers_used.items():
            profile[trade] = max(profile.get(trade, 0), count)
    return profile


def calc_idle_time(schedule: ScheduleResult, total_workers: int = 30) -> float:
    """
    计算排程期间的总人员空闲时间(人时)。

    修正版：按工种分别计算空闲时间，避免跨工种误判。
    每个工种的空闲 = makespan × 该工种人数 - 该工种实际工作人时
    总空闲 = sum(各工种空闲)

    原版用 total_workers 全局计算，导致焊工没活干时也算电工的空闲，
    使GA错误地偏好让所有工种都忙碌的方案，而非整体最优方案。
    """
    if not schedule.step_schedules:
        return 0.0

    makespan = schedule.makespan
    if makespan <= 0:
        return 0.0

    # 按工种累加实际工作人时
    trade_actual_work: dict[str, float] = {}
    for s in schedule.step_schedules.values():
        for trade, count in s.workers_used.items():
            if trade == "ANY":
                continue
            trade_actual_work[trade] = trade_actual_work.get(trade, 0.0) + s.step_duration * count

    # 按工种计算空闲时间
    total_idle = 0.0
    for trade, actual_h in trade_actual_work.items():
        # 使用排程中该工种的峰值人数（而非全局 total_workers）
        worker_count = 0
        for s in schedule.step_schedules.values():
            wc = s.workers_used.get(trade, 0)
            worker_count = max(worker_count, wc)
        if worker_count == 0:
            continue
        trade_capacity = makespan * worker_count
        trade_idle = trade_capacity - actual_h
        total_idle += max(0.0, trade_idle)

    return total_idle


# ============================================================
# 适应度函数
# ============================================================

def fitness_min_time(
    schedule: ScheduleResult,
    total_workers: int = 30,
) -> float:
    """
    逻辑一：定人员池 → 最短工期。

    适应度 = makespan + 过载惩罚 + 质量惩罚 + 空闲惩罚
    - makespan: 排程工期（工作小时），越小越好
    - 过载惩罚: 任一工种利用率 > 100% 时重罚
    - 空闲惩罚: 人员空闲时间 × P_IDLE_TIME，激励紧凑排程
    - 惩罚项: 跨天、班组切换、作业区不熟悉、作业区切换、项目插空
    """
    makespan = schedule.makespan

    # V6.1: 阶梯式过载惩罚（替代 V5 的单一重罚）
    overload_penalty = 0.0
    if schedule.trade_utilization:
        for trade, util in schedule.trade_utilization.items():
            excess = (util - 1.0) * 100  # 转为百分比
            if excess <= 0:
                continue
            elif excess <= 10:
                overload_penalty += excess * P_OVERLOAD_MILD
            elif excess <= 20:
                overload_penalty += 10 * P_OVERLOAD_MILD + (excess - 10) * P_OVERLOAD_MODERATE
            else:
                overload_penalty += 10 * P_OVERLOAD_MILD + 10 * P_OVERLOAD_MODERATE + (excess - 20) * P_OVERLOAD_SEVERE

    # 空闲时间惩罚: 激励GA寻找紧凑排程，减少人员闲置
    idle_penalty = P_IDLE_TIME * calc_idle_time(schedule, total_workers)

    return (
        makespan
        + overload_penalty
        + idle_penalty
        + P_CROSS_DAY * count_cross_day_steps(schedule)
        + P_TEAM_SWITCH * count_team_switches(schedule)
        + calc_zone_penalty(schedule)
        + P_ZONE_SWITCH * count_zone_switches(schedule)
        + P_PROJECT_GAP * count_project_gaps(schedule)
    )


def fitness_min_people(
    schedule: ScheduleResult,
    target_deadline: float,
    total_workers: int = 30,
) -> float:
    """
    逻辑二：定工期 → 最少总人数。

    适应度 = 总投入人数 + 超工期重罚 + 质量惩罚
    - total_workers: 排程中实际使用的工种峰值人数之和
    - 超工期: 10000 × 超出小时数（硬约束）
    - 质量惩罚: 同 min_time

    注: 此函数在 GA 内使用较少。
        逻辑二的主要求解在 min_people_solver.py 中通过迭代完成，
        GA 内部始终使用 min_time 模式（固定虚拟人员求工期）。
    """
    profile = build_resource_profile(schedule)
    total_workers = sum(profile.values())
    overdue = max(0.0, schedule.makespan - target_deadline)
    return (
        total_workers
        + P_OVERDUE * overdue
        + P_CROSS_DAY * count_cross_day_steps(schedule)
        + P_TEAM_SWITCH * count_team_switches(schedule)
        + calc_zone_penalty(schedule)
        + P_ZONE_SWITCH * count_zone_switches(schedule)
        + P_PROJECT_GAP * count_project_gaps(schedule)
    )


# ============================================================
# 向后兼容别名（V4 旧接口）
# ============================================================

# 保留旧名称避免其他模块报错
fitness_mode1_fixed_time = fitness_min_people
fitness_mode2_fixed_people = fitness_min_time
