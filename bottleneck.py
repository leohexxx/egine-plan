"""
瓶颈分析引擎 V6

V5→V6: 与 decoder 统一使用 working_hours_between 时间基准，
       efficiency 保证 ≤ 100%。
V6 优化: 工种工时计算复用 decoder.compute_trade_hours_and_utilization，
       消除重复代码。
"""
from 调度引擎V6.models import Project, Worker, ScheduleResult, BottleneckReport, TradeAnalysis
from 调度引擎V6.working_calendar import WorkingCalendar
from 调度引擎V6.decoder import compute_trade_hours_and_utilization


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
          3. 理论最优工期 = max(各工种串行时间)
          4. 瓶颈排序
        """
        report = BottleneckReport()

        if not schedule.step_schedules:
            return report

        # V6: 复用公共函数计算工种工时（消除重复代码）
        trade_hours, _ = compute_trade_hours_and_utilization(
            schedule, trade_index, calendar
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
            available_h = worker_count * total_available_per_person if total_available_per_person > 0 else 1.0
            utilization = total_h / available_h if available_h > 0 else float('inf')
            serial_time = total_h / worker_count if worker_count > 0 else total_h
            max_serial_time = max(max_serial_time, serial_time)

            # 瓶颈等级
            if utilization > 1.0:
                level = "严重"
                extra = max(1, int(total_h / total_available_per_person) - worker_count + 1) if total_available_per_person > 0 else 0
                rec = f"建议增加 {extra}-{extra+1} 名{trade}人员"
            elif utilization > 0.8:
                level = "紧张"
                rec = f"可考虑增加 {trade} 人员或延长工时"
            else:
                level = "正常"
                rec = "—"

            analyses.append(TradeAnalysis(
                trade=trade,
                total_hours=round(total_h, 1),
                worker_count=worker_count,
                available_hours=round(available_h, 1),
                utilization=round(utilization, 3),
                serial_time=round(serial_time, 1),
                bottleneck_level=level,
                recommendation=rec,
            ))

        # 按利用率降序
        analyses.sort(key=lambda a: a.utilization, reverse=True)

        # 理论最优工期
        # = 各工种串行时间的最大值（瓶颈工种的单线程约束）
        # 但要考虑工作日历
        theoretical_makespan = max_serial_time

        # 实际工期（日历工作小时，与 makespan 统一基准）
        actual_makespan = schedule.makespan

        # 🆕 V6: 效率 = 理论最优 / 实际，因为统一了时间基准，保证 ≤ 100%
        efficiency = theoretical_makespan / actual_makespan if actual_makespan > 0 else 0.0

        # 首要瓶颈
        primary = analyses[0].trade if analyses else ""

        report.trades = analyses
        report.theoretical_makespan = round(theoretical_makespan, 1)
        report.actual_makespan = round(actual_makespan, 1)
        report.efficiency = round(efficiency, 3)
        report.primary_bottleneck = primary

        return report
