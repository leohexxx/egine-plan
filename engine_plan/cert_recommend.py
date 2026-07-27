"""
持证推荐引擎 V5 — 共享模块

为两个逻辑提供持证推荐：
  - 逻辑一 (min_time): 瓶颈工种 → 补证后工期缩短多少
  - 逻辑二 (min_people): 瓶颈工种 → 补证后能否凑够目标所需人数

核心原则:
  - 只推瓶颈工种（利用率 > 80%）
  - 不推荐加人，只推荐现有人员补证
  - 补证上限 = 总人数（不能超过现有人数）
  - 非瓶颈工种不推
"""
import copy
from dataclasses import dataclass, field
from typing import Optional

from engine_plan.models import Project, Worker, ScheduleResult
from engine_plan.reader import build_worker_trade_index
from engine_plan.ga import run_ga, GAConfig
from engine_plan.working_calendar import WorkingCalendar


@dataclass
class CertRecommendation:
    """单条持证推荐"""
    trade: str                         # 工种名
    current_cert_count: int            # 现有持证人数
    peak_demand: int                   # 排程中峰值并发需求
    shortage: int                      # 缺证数
    candidates: list[dict] = field(default_factory=list)  # 推荐考证的人


@dataclass
class CertReport:
    """持证推荐完整报告"""
    recommendations: list[CertRecommendation] = field(default_factory=list)

    # 模拟补证后结果
    simulated_makespan: Optional[float] = None
    original_makespan: Optional[float] = None
    makespan_reduction: Optional[float] = None     # 缩短的工期(h)
    makespan_reduction_pct: Optional[float] = None # 缩短百分比

    # 人员是否够用
    all_certs_sufficient: bool = True    # 所有瓶颈工种是否现有人员能补满
    maxed_out_trades: list[str] = field(default_factory=list)  # 需求超过总人数的工种

    # 文字说明
    summary: str = ""


def _normalize_trade(trade: str, trade_index: dict) -> str:
    """标准化工种名"""
    if trade in trade_index:
        return trade
    upper = trade.upper()
    for key in trade_index:
        if upper in key.upper() or key.upper() in upper:
            return key
    return trade


def _get_trade_holders(trade: str, workers: list[Worker]) -> set[str]:
    """获取持有某工种证的人员名单"""
    return {w.name for w in workers if trade in w.trades}


def _calc_peak_demand(schedule: ScheduleResult, trade: str) -> int:
    """
    计算排程中某工种的峰值并发人数。

    遍历所有工序的时间区间，找同一时刻使用该工种的最大人数。
    """
    events = []  # (time, delta)
    for s in schedule.step_schedules.values():
        if trade in s.workers_used:
            count = s.workers_used[trade]
            events.append((s.start, +count))
            events.append((s.end, -count))

    if not events:
        return 0

    events.sort(key=lambda x: (x[0], -x[1]))  # 同时间 + 在前, - 在后
    current = 0
    peak = 0
    for t, delta in events:
        current += delta
        peak = max(peak, current)
    return peak


def _get_worker_utilization(
    worker_name: str,
    schedule: ScheduleResult,
) -> float:
    """计算单个工人在排程中的利用率（总工作时间 / 总排程窗口）"""
    total_work = 0.0
    for s in schedule.step_schedules.values():
        if worker_name in s.assigned_names:
            total_work += s.end - s.start

    if not schedule.step_schedules:
        return 0.0

    makespan = schedule.makespan
    return total_work / makespan if makespan > 0 else 0.0


def _get_worker_zones(worker: Worker) -> set[str]:
    """获取工人熟悉的作业区"""
    return worker.familiar_zones


def _recommend_candidates(
    trade: str,
    shortage: int,
    workers: list[Worker],
    trade_index: dict,
    schedule: ScheduleResult,
    projects: list[Project],
) -> list[dict]:
    """
    为瓶颈工种推荐考证候选人。

    排序优先级:
      1. 利用率低（闲人优先）
      2. 有相近工种（技能相关）
      3. 同作业区
    """
    holders = _get_trade_holders(trade, workers)
    non_holders = [w for w in workers if w.name not in holders]

    if not non_holders:
        return []

    # 跟瓶颈工种相关的工种（同一个一级分类）
    related_trades = _get_related_trades(trade, trade_index)

    # 瓶颈工种涉及的作业区
    bottleneck_zones: set[str] = set()
    for s in schedule.step_schedules.values():
        if trade in s.workers_used:
            for p in projects:
                if p.id == s.proj_id and p.zone:
                    bottleneck_zones.add(p.zone)

    scored = []
    for w in non_holders:
        util = _get_worker_utilization(w.name, schedule)
        has_related = 1 if w.trades & related_trades else 0
        has_zone = 1 if w.familiar_zones & bottleneck_zones else 0
        # 分数越低越优先
        score = util * 100 - has_related * 10 - has_zone * 5
        scored.append((score, w))

    scored.sort(key=lambda x: x[0])

    result = []
    for i in range(min(shortage, len(scored))):
        _, w = scored[i]
        util = _get_worker_utilization(w.name, schedule)
        result.append({
            "name": w.name,
            "utilization": round(util, 3),
            "current_trades": sorted(w.trades),
            "familiar_zones": sorted(w.familiar_zones),
        })

    return result


def _get_related_trades(trade: str, trade_index: dict) -> set[str]:
    """获取与指定工种相关的工种（同前缀或同中文类别）"""
    related = set()
    parts = trade.split("-", 1)
    prefix = parts[0] if parts else trade

    for key in trade_index:
        if key == trade:
            continue
        k_parts = key.split("-", 1)
        k_prefix = k_parts[0] if k_parts else key
        if prefix == k_prefix:
            related.add(key)

    return related


def recommend_certs(
    schedule: ScheduleResult,
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    bottleneck,
    ga_config: GAConfig = None,
    calendar: WorkingCalendar = None,
    total_workers_limit: int = None,
) -> CertReport:
    """
    持证推荐主函数。

    参数:
      schedule: min_time 排程结果
      bottleneck: 瓶颈分析报告
      workers: 全部人员列表
      trade_index: 工种→人员索引
      ga_config: GA配置（用于模拟补证后重排）
      calendar: 工作日历
      total_workers_limit: 总人数上限（默认=len(workers)）

    返回:
      CertReport: 推荐报告
    """
    report = CertReport()

    if total_workers_limit is None:
        total_workers_limit = len(workers)

    if not bottleneck or not bottleneck.trades:
        report.summary = "无瓶颈工种，不需要补证"
        return report

    # 找瓶颈工种（利用率 > 80% 的都考虑）
    bottleneck_trades = [ta for ta in bottleneck.trades if ta.utilization > 0.8]
    if not bottleneck_trades:
        report.summary = "所有工种利用率正常，不需要补证"
        return report

    # 对每个瓶颈工种出推荐
    for ta in bottleneck_trades:
        trade = _normalize_trade(ta.trade, trade_index)
        holders = _get_trade_holders(trade, workers)
        current_cert = len(holders)
        peak = _calc_peak_demand(schedule, trade)

        # 补证上限 = 总人数
        max_possible = total_workers_limit - current_cert
        ideal_need = max(0, peak - current_cert)
        shortage = min(ideal_need, max_possible)

        rec = CertRecommendation(
            trade=trade,
            current_cert_count=current_cert,
            peak_demand=peak,
            shortage=shortage,
        )

        if ideal_need > max_possible:
            # 需求超过总人数
            report.all_certs_sufficient = False
            report.maxed_out_trades.append(trade)

        if shortage > 0:
            rec.candidates = _recommend_candidates(
                trade, shortage, workers, trade_index, schedule, projects
            )

        report.recommendations.append(rec)

    # 模拟补证后重排
    if report.recommendations and ga_config is not None:
        _simulate_cert_fix(report, schedule, projects, workers, trade_index,
                          ga_config, calendar)

    # 生成摘要
    _build_summary(report)

    return report


def _simulate_cert_fix(
    report: CertReport,
    original_schedule: ScheduleResult,
    projects: list[Project],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    ga_config: GAConfig,
    calendar: WorkingCalendar = None,
):
    """
    模拟补证后重排：虚拟地给候选人加上证，重新排程，对比工期。
    """
    # 创建人员副本
    sim_workers = copy.deepcopy(workers)
    name_map = {w.name: w for w in sim_workers}

    for rec in report.recommendations:
        for candidate in rec.candidates:
            name = candidate["name"]
            if name in name_map:
                name_map[name].trades.add(rec.trade)

    sim_trade_index = build_worker_trade_index(sim_workers)

    # 重跑 GA（用较小配置加快速度）
    light_config = GAConfig(
        pop_size=min(20, ga_config.pop_size),
        max_gens=min(10, ga_config.max_gens),
        seed=ga_config.seed,
    )

    sim_result, _, _ = run_ga(
        list(projects),
        sim_workers,
        sim_trade_index,
        mode="min_time",
        config=light_config,
        calendar=calendar,
    )

    if sim_result:
        report.original_makespan = original_schedule.makespan
        report.simulated_makespan = sim_result.makespan
        report.makespan_reduction = original_schedule.makespan - sim_result.makespan
        if original_schedule.makespan > 0:
            report.makespan_reduction_pct = (
                report.makespan_reduction / original_schedule.makespan
            )


def _build_summary(report: CertReport):
    """生成人类可读摘要"""
    lines = []

    if not report.recommendations:
        report.summary = "无需补证"
        return

    for rec in report.recommendations:
        if rec.shortage > 0:
            cand_names = ", ".join(c["name"] for c in rec.candidates[:3])
            if len(rec.candidates) > 3:
                cand_names += f" 等{len(rec.candidates)}人"
            lines.append(
                f"{rec.trade}: 建议补 {rec.shortage} 个证 "
                f"(现有{rec.current_cert_count}人, 峰值需{rec.peak_demand}人) "
                f"→ 候选人: {cand_names}"
            )
        else:
            lines.append(f"{rec.trade}: 持证充足 (现有{rec.current_cert_count}人, 峰值{rec.peak_demand}人)")

    if report.maxed_out_trades:
        lines.append(
            f"以下工种需求超过总人数({len(report.maxed_out_trades)}个): "
            f"{', '.join(report.maxed_out_trades)}"
        )

    if report.makespan_reduction is not None and report.makespan_reduction > 0:
        lines.append(
            f"预计补证后工期: {report.simulated_makespan:.1f}h "
            f"(缩短 {report.makespan_reduction:.1f}h, -{report.makespan_reduction_pct:.1%})"
        )

    report.summary = "\n".join(lines)


# ============================================================
# 逻辑二专用: 补证凑人数
# ============================================================

def recommend_certs_for_min_people(
    needed_counts: dict[str, int],        # 需要的人数 per trade
    original_counts: dict[str, int],       # 现有人数 per trade
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
) -> dict[str, dict]:
    """
    逻辑二的持证推荐：为凑够目标所需人数，给出现有人员补哪些证。

    返回: {trade: {"shortage": n, "candidates": [...]}}
    """
    result = {}

    for trade, needed in sorted(needed_counts.items(), key=lambda x: x[1], reverse=True):
        existing = original_counts.get(trade, 0)
        shortage = max(0, needed - existing)

        if shortage <= 0:
            continue

        holders = _get_trade_holders(trade, workers)
        non_holders = [w for w in workers if w.name not in holders]

        candidates = []
        for w in non_holders[:min(shortage, len(non_holders))]:
            candidates.append({
                "name": w.name,
                "current_trades": sorted(w.trades),
            })

        result[trade] = {
            "needed": needed,
            "existing": existing,
            "shortage": shortage,
            "candidates": candidates,
        }

    return result
