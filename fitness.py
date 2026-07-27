"""
适应度函数 V4.1 — 双模式清晰分离

  fitness_min_time:    定人员 → 最短工期（逻辑一）
                       目标: 最小化 makespan
                       惩罚: 跨天、班组切换、作业区不熟悉、项目插空

  fitness_min_people:  定工期 → 最少人力（逻辑二）
                       目标: 最小化总人数
                       惩罚: 超工期重罚
                       注: 逻辑二的实际求解在 min_people_solver.py，
                           此函数保留用于 GA 内评估（如有需要）
"""
from bisect import bisect_left
from 调度引擎V5.decoder import ScheduleResult


# ============================================================
# 惩罚系数
# ============================================================
P_OVERDUE        = 10000.0   # 超工期惩罚（min_people 用）
P_CROSS_DAY      = 10.0      # 跨天惩罚
P_TEAM_SWITCH    = 5.0       # 班组切换惩罚
P_ZONE_UNFAMILIAR = 20.0     # 作业区不熟悉惩罚
P_PROJECT_GAP    = 15.0      # 项目插空惩罚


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


# ============================================================
# 适应度函数
# ============================================================

def fitness_min_time(
    schedule: ScheduleResult,
) -> float:
    """
    逻辑一：定人员池 → 最短工期。

    适应度 = makespan + 过载惩罚 + 质量惩罚
    - makespan: 排程工期（工作小时），越小越好
    - 过载惩罚: 任一工种利用率 > 100% 时重罚
    - 惩罚项: 跨天、班组切换、作业区不熟悉、项目插空
    """
    makespan = schedule.makespan

    # V5: 工种利用率过载惩罚 (利用率 ≤ 100% 硬约束)
    overload_penalty = 0.0
    if schedule.trade_utilization:
        for trade, util in schedule.trade_utilization.items():
            if util > 1.0:
                overload_penalty += (util - 1.0) * 50000.0  # 重罚

    return (
        makespan
        + overload_penalty
        + P_CROSS_DAY * count_cross_day_steps(schedule)
        + P_TEAM_SWITCH * count_team_switches(schedule)
        + calc_zone_penalty(schedule)
        + P_PROJECT_GAP * count_project_gaps(schedule)
    )


def fitness_min_people(
    schedule: ScheduleResult,
    target_deadline: float,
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
        + P_PROJECT_GAP * count_project_gaps(schedule)
    )


# ============================================================
# 向后兼容别名（V4 旧接口）
# ============================================================

# 保留旧名称避免其他模块报错
fitness_mode1_fixed_time = fitness_min_people
fitness_mode2_fixed_people = fitness_min_time
