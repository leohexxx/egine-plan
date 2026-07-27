"""
瓶颈分析引擎 V6.1

V5→V6: 与 decoder 统一使用 working_hours_between 时间基准，
       efficiency 保证 ≤ 100%。
V6 优化: 工种工时计算复用 decoder.compute_trade_hours_and_utilization，
       消除重复代码。
V6.1: 新增 DAG 拓扑下界（考虑依赖结构），efficiency 改用 max(资源下界, DAG下界) / 实际
"""
import math
from collections import defaultdict

from engine_plan.models import Project, Worker, ScheduleResult, BottleneckReport, TradeAnalysis
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.decoder import compute_trade_hours_and_utilization


class BottleneckAnalyzer:
    """瓶颈分析器（V6: 时间基准与 makespan 一致）"""

    def analyze(
        self,
        schedule: ScheduleResult,
        projects: list[Project],
        workers: list[Worker],
        trade_index: dict[str, list[Worker]],
        calendar: WorkingCalendar = None,
    ) -> BottleneckReport:
        """
        分析流程:
          1. 遍历所有工序，按工种累加总需求工时
          2. 对每个工种计算利用率、串行时间
          3. 资源下界 = max(各工种串行时间)
          4. DAG下界 = 全局有向图关键路径长度
          5. 综合下界 = max(资源下界, DAG下界)
          6. 瓶颈排序
        """
        report = BottleneckReport()

        if not schedule.step_schedules:
            return report

        # V6: 复用公共函数计算工种工时（消除重复代码）
        trade_hours, _ = compute_trade_hours_and_utilization(
            schedule, trade_index, calendar
        )
        peak_physical_need: dict[str, int] = defaultdict(int)
        for step_schedule in schedule.step_schedules.values():
            for trade, count in step_schedule.workers_used.items():
                peak_physical_need[trade] = max(
                    peak_physical_need[trade], count
                )

        # 2. 计算排程期内可用工作小时
        raw_makespan = max(s.end for s in schedule.step_schedules.values())
        min_start = min(s.start for s in schedule.step_schedules.values())

        if calendar:
            total_available_per_person = calendar.working_hours_between(min_start, raw_makespan)
        else:
            total_available_per_person = raw_makespan - min_start

        # 3. 各工种分析
        analyses: list[TradeAnalysis] = []
        max_serial_time = 0.0

        for trade in sorted(trade_hours.keys()):
            total_h = trade_hours[trade]
            worker_count = len(trade_index.get(trade, []))
            available_h = (
                worker_count * total_available_per_person
                if total_available_per_person > 0 else 1.0
            )
            utilization = total_h / available_h if available_h > 0 else float('inf')
            serial_time = (
                total_h / worker_count
                if worker_count > 0 else total_h
            )
            max_serial_time = max(max_serial_time, serial_time)

            # 瓶颈等级 → 业务影响 + 行动方案
            if utilization > 1.0:
                level = "严重"
                workload_gap = (
                    max(0.0, total_h / total_available_per_person - worker_count)
                    if total_available_per_person > 0 else 0.0
                )
                workload_extra = math.ceil(workload_gap)
                physical_extra = max(
                    0, peak_physical_need.get(trade, 0) - worker_count
                )
                extra = max(1, workload_extra, physical_extra)
                rec = f"建议增加 {extra} 名{trade}人员"
                # 业务影响：该工种的理论最短时间超出排程期
                impact = max(0, serial_time - total_available_per_person) / 8.0
                cert_impact = (
                    min(
                        serial_time / worker_count
                        - total_available_per_person / worker_count,
                        impact,
                    )
                    if worker_count > 0 else 0.0
                )
                actions = [
                    f"方案A: 增加 {extra} 名{trade}人员 → 预计缩短 {impact:.1f} 天",
                    f"方案B: {trade}每日加班1h → 预计缩短 {min(impact*0.4, impact):.1f} 天",
                    f"方案C: 为现有人员补{trade}证 → 最多缩短 {cert_impact:.1f} 天",
                ]
            elif utilization > 0.8:
                level = "紧张"
                desired_effective = (
                    total_h / total_available_per_person * 1.1
                    if total_available_per_person > 0 else 0.0
                )
                shortage = math.ceil(
                    max(0.0, desired_effective - worker_count)
                )
                shortage = max(
                    shortage,
                    peak_physical_need.get(trade, 0) - worker_count,
                    0,
                )
                rec = f"建议增加 {shortage} 名{trade}或补证" if shortage > 0 else f"可考虑为该工种补证"
                impact = max(0, serial_time * 1.05 - total_available_per_person) / 8.0
                actions = [
                    f"方案A: 增加 {max(1,shortage)} 名{trade} → 预计缩短 {impact:.1f} 天",
                    f"方案B: 安排{trade}适当加班 → 预计缩短 {impact*0.3:.1f} 天",
                    f"方案C: 调整工序顺序减少{trade}空闲 → 可能缩短 {impact*0.2:.1f} 天",
                ]
            else:
                level = "正常"
                rec = "—"
                impact = 0.0
                actions = []

            analyses.append(TradeAnalysis(
                trade=trade,
                total_hours=round(total_h, 1),
                worker_count=worker_count,
                available_hours=round(available_h, 1),
                utilization=round(utilization, 3),
                serial_time=round(serial_time, 1),
                bottleneck_level=level,
                recommendation=rec,
                impact_days=round(impact, 1),
                action_options=actions,
            ))

        # 按利用率降序
        analyses.sort(key=lambda a: a.utilization, reverse=True)

        # 理论最优工期 = 各工种串行时间的最大值（资源下界）
        trade_lower_bound = max_serial_time

        # 🆕 V6.1: DAG 拓扑下界 = 全局有向图关键路径长度
        # 考虑跨项目依赖和工序间前后关系，不可并行
        dag_lower_bound = _compute_dag_lower_bound(projects)

        # 综合下界 = max(资源下界, DAG下界)
        comprehensive_lower_bound = max(trade_lower_bound, dag_lower_bound)

        # 实际工期（日历工作小时，与 makespan 统一基准）
        actual_makespan = schedule.makespan

        # 🆕 V6.1: 效率 = 综合下界 / 实际，统一了资源+拓扑约束
        efficiency = comprehensive_lower_bound / actual_makespan if actual_makespan > 0 else 0.0

        # 首要瓶颈
        primary = analyses[0].trade if analyses else ""

        report.trades = analyses
        report.theoretical_makespan = round(trade_lower_bound, 1)
        report.dag_lower_bound = round(dag_lower_bound, 1)       # 🆕 V6.1
        report.actual_makespan = round(actual_makespan, 1)
        report.efficiency = round(efficiency, 3)
        report.primary_bottleneck = primary

        return report


def _compute_dag_lower_bound(projects: list[Project]) -> float:
    """按工序级依赖计算全局 DAG 最长路径。

    跨项目依赖只串联明确指定的 ``dep_step``，不会再把依赖项目的
    整条关键路径和当前项目的整条关键路径强行相加。
    """
    if not projects:
        return 0.0

    durations: dict[tuple[str, int], float] = {}
    predecessors: dict[tuple[str, int], list[tuple[str, int]]] = defaultdict(list)
    for p in projects:
        for step in p.steps:
            durations[(p.id, step.end_node)] = max(0.0, step.duration)

    for p in projects:
        by_end: dict[int, list] = defaultdict(list)
        for step in p.steps:
            by_end[step.end_node].append(step)
        for s in p.steps:
            key = (p.id, s.end_node)
            for pred in by_end.get(s.start_node, []):
                pred_key = (p.id, pred.end_node)
                if pred_key != key:
                    predecessors[key].append(pred_key)
            if s.dep_proj and s.dep_step is not None:
                cross_key = (s.dep_proj, s.dep_step)
                if cross_key in durations:
                    predecessors[key].append(cross_key)

    memo: dict[tuple[str, int], float] = {}
    visiting: set[tuple[str, int]] = set()

    def longest_to(key: tuple[str, int]) -> float:
        if key in memo:
            return memo[key]
        if key in visiting:
            # 环由数据校验单独报告；下界计算在环处截断，确保可终止。
            return 0.0
        visiting.add(key)
        pred_length = max(
            (longest_to(pred) for pred in predecessors.get(key, [])),
            default=0.0,
        )
        visiting.remove(key)
        memo[key] = durations.get(key, 0.0) + pred_length
        return memo[key]

    return max((longest_to(key) for key in durations), default=0.0)
