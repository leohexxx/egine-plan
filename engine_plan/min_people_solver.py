"""
工期受限排程求解器 V4.1
=======================

逻辑二（min_people）的正向求解：
  给定目标工期 → 迭代计算出每个工种的最少人数 → 验证排程满足工期

与简单公式（总需求/可用时间）的区别：
  - 考虑了 DAG 依赖结构（前驱未完成时后人阻塞）
  - 考虑了工序不可拆分（单人连续干完）
  - 考虑了并发峰值（多项目同工种同时就绪需要更多人手）

算法流程:
  1. 初始估计: workers = ceil(total_demand_hours / (deadline_hours))
  2. 用初估人数生成虚拟人员
  3. 跑 GA 排程(min_time) → 得到实际 makespan
  4. makespan > deadline?
     → 分析瓶颈工种，迭代加人
     → 跳到步骤 2
  5. makespan <= deadline?
     → 尝试精简非瓶颈工种（可选）
  6. 输出: 每工种最少人数 + 验证排程结果
"""
import copy
import math
from dataclasses import dataclass, field
from typing import Optional

from engine_plan.models import Project, Worker, StepSchedule, ScheduleResult
from engine_plan.reader import build_worker_trade_index
from engine_plan.decoder import parallel_sgs, normalize_trade, _build_trade_code_map, reset_trade_cache
from engine_plan.ga import run_ga, GAConfig
from engine_plan.bottleneck import BottleneckAnalyzer
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.fitness import fitness_mode2_fixed_people
from engine_plan.log_utils import get_logger
from engine_plan.config import (
    MP_MAX_ITERATIONS, MP_CONVERGENCE_TOL, MP_INITIAL_BUFFER,
    MP_STAGNATION_LIMIT, MP_REDUCE_RATIO, MP_REDUCE_DAMPING,
    MP_VIRTUAL_FAMILIARITY,
)

logger = get_logger(__name__)


# ============================================================
# 求解结果
# ============================================================

@dataclass
class MinPeopleResult:
    """min_people 求解的完整结果"""
    # 最终人员方案
    workers: list[Worker] = field(default_factory=list)
    trade_worker_counts: dict[str, int] = field(default_factory=dict)

    # 调度结果
    schedule: Optional[ScheduleResult] = None

    # 统计
    target_deadline: float = 0.0           # 目标工期(h)
    actual_makespan: float = 0.0           # 实际工期(h)
    iterations: int = 0                    # 迭代次数
    converged: bool = False                # 是否收敛

    # 迭代历史
    history: list[dict] = field(default_factory=list)

    # 是否超出原始人员库
    original_worker_counts: dict[str, int] = field(default_factory=dict)
    exceeded_trades: dict[str, int] = field(default_factory=dict)  # 超出的人数
    recommendations: list[str] = field(default_factory=list)       # 建议文本

    # V5: 两个缺人选项
    option_a_shortage: dict[str, int] = field(default_factory=dict)  # 现有持证缺口
    option_b_shortage: dict[str, int] = field(default_factory=dict)  # 持证全齐缺口
    total_shortage_a: int = 0
    total_shortage_b: int = 0
    total_workers_available: int = 0       # 现有人数


# ============================================================
# 核心求解函数
# ============================================================

def solve_min_people(
    projects: list[Project],
    trade_index: dict[str, list[Worker]],
    target_deadline: float,                # 目标工期（小时）
    ga_config: GAConfig = None,
    calendar: WorkingCalendar = None,
    max_iterations: int = MP_MAX_ITERATIONS,
    convergence_tolerance: float = MP_CONVERGENCE_TOL,   # 5% 容差
    verbose: bool = True,
) -> MinPeopleResult:
    """
    正向求解：给定工期 → 最少需要每工种多少人。

    参数:
      projects: 项目列表
      trade_index: 工种→人员 倒排索引（来自原始人员表）
      target_deadline: 目标工期（小时）
      ga_config: GA 配置
      calendar: 工作日历
      max_iterations: 最大迭代次数
      convergence_tolerance: 收敛容差（实际工期与目标的允许偏差比例）
      verbose: 打印详细过程

    返回:
      MinPeopleResult: 包含人员方案、验证排程、迭代历史
    """
    try:
        target_deadline = float(target_deadline)
    except (TypeError, ValueError):
        raise ValueError("目标工期必须是大于 0 的有限数") from None
    if not math.isfinite(target_deadline) or target_deadline <= 0:
        raise ValueError("目标工期必须是大于 0 的有限数")

    if ga_config is None:
        ga_config = GAConfig(pop_size=50, max_gens=50)

    # V6.1: 构建工种代码映射（用于 normalize_trade）
    code_map = _build_trade_code_map(trade_index)
    reset_trade_cache()

    # 统一的工种标准化函数
    def norm_trade(t: str, _ti=None) -> str:
        return normalize_trade(t, code_map, trade_index)

    result = MinPeopleResult()
    result.target_deadline = target_deadline

    # 保存原始人数（用于判断是否需要外部招聘）
    original_counts: dict[str, int] = {}
    for trade, wlist in trade_index.items():
        original_counts[trade] = len(wlist)
    result.original_worker_counts = original_counts

    # ---- 步骤1: 计算各工种总需求工时 ----
    trade_demand: dict[str, float] = {}
    trade_peak: dict[str, int] = {}
    for proj in projects:
        for step in proj.steps:
            duration = step.duration
            for wa in step.workers:
                trade = norm_trade(wa.trade, trade_index)
                if trade == "ANY":
                    continue
                count = max(1, wa.count)
                trade_demand[trade] = trade_demand.get(trade, 0.0) + duration * count
                trade_peak[trade] = max(trade_peak.get(trade, 0), count)
            # 未提供精确工种公式时不猜测工种分配。reader 会把这类
            # 工序保存为 ANY 实际到岗人数；人员建议必须提醒补数据，
            # 不能把总人数平均到项目工种后给出看似精确的结果。

    if verbose:
        logger.info(f"\n  [step1] 各工种总需求工时:")
        for trade in sorted(trade_demand.keys(), key=lambda t: trade_demand[t], reverse=True):
            logger.info(f"    {trade}: {trade_demand[trade]:.0f} 人时")

    # ---- 步骤2: 初始估计人数 ----
    deadline_hours = target_deadline
    # 考虑工作时段效率（每天实际工作小时 vs 自然小时）
    daily_work_hours = _estimate_daily_work_hours(calendar, deadline_hours)

    current_counts: dict[str, int] = {}
    for trade, demand in trade_demand.items():
        # 修正: deadline_hours 已经是工作小时(8h/天)，
        # 每个人员在 deadline 期间可用的工时 = deadline_hours
        # (原公式 deadline_hours * (daily_work_hours/24) 错误地将工作小时再除以24h制)
        available_per_person = deadline_hours
        if available_per_person <= 0:
            available_per_person = 1.0
        # 给 10% 缓冲（因为 DAG 依赖和并发峰值）
        estimated = max(
            1,
            trade_peak.get(trade, 1),
            int(math.ceil(demand / available_per_person * MP_INITIAL_BUFFER)),
        )
        current_counts[trade] = estimated

    # 确保所有工种至少1人（有些工种可能需求量很小但必须有）
    all_trades_in_projects = set()
    for p in projects:
        all_trades_in_projects.update(p.job_inputs.keys())
        for s in p.steps:
            for wa in s.workers:
                t = norm_trade(wa.trade, trade_index)
                if t != "ANY":
                    all_trades_in_projects.add(t)
    for t in all_trades_in_projects:
        t_norm = norm_trade(t, trade_index)
        if t_norm not in current_counts:
            current_counts[t_norm] = 1

    if verbose:
        logger.info(f"\n  [step2] 初始人数估计 (deadline={deadline_hours:.0f}h, daily_work={daily_work_hours:.0f}h):")
        for trade in sorted(current_counts.keys(), key=lambda t: current_counts[t], reverse=True):
            orig = original_counts.get(trade, 0)
            flag = " *** 超出原始人员!" if current_counts[trade] > orig else ""
            logger.info(f"    {trade}: {current_counts[trade]} 人 (原始{orig}人){flag}")

    # ---- 步骤3: 迭代求解 ----
    analyzer = BottleneckAnalyzer()
    best_schedule = None
    best_counts = None
    best_makespan = float('inf')
    best_total_workers = float('inf')
    # Fallback: 当无法满足工期时，记录最接近目标的方案
    fallback_schedule = None
    fallback_counts = None
    fallback_makespan = float('inf')

    # 迭代方向: "add"(工期超了加人) / "reduce"(工期有余减人)
    phase = "add"

    for iteration in range(1, max_iterations + 1):
        if verbose:
            logger.info(f"\n  --- 迭代 {iteration}/{max_iterations} [{phase}] ---")
            logger.info(f"  当前人数: {_format_counts(current_counts)}")

        # 3a. 生成虚拟人员
        virtual_workers = _generate_virtual_workers(
            current_counts, trade_index, projects
        )
        virtual_trade_index = build_worker_trade_index(virtual_workers)
        total_virtual = len(virtual_workers)

        if verbose:
            logger.info(f"  虚拟人员: {total_virtual} 人")

        # 3b. 运行 GA 排程
        schedule, history, best_arrangement = run_ga(
            list(projects),
            virtual_workers,
            virtual_trade_index,
            mode="min_time",  # 用定人求工期模式
            config=ga_config,
            calendar=calendar,
        )

        if schedule is None or not schedule.step_schedules:
            if verbose:
                logger.info(f"  [FAIL] 排程失败")
            # 排程失败说明人不够 → 加人
            for t in current_counts:
                current_counts[t] = max(current_counts[t], current_counts.get(t, 1)) + 1
            phase = "add"
            continue

        actual_makespan = schedule.makespan

        # 3c. 瓶颈分析
        bottleneck = analyzer.analyze(
            schedule, projects, virtual_workers, virtual_trade_index, calendar
        )

        # 记录历史
        iter_record = {
            "iteration": iteration,
            "phase": phase,
            "worker_counts": dict(current_counts),
            "total_workers": total_virtual,
            "makespan": actual_makespan,
            "target": deadline_hours,
            "gap": actual_makespan - deadline_hours,
            "primary_bottleneck": bottleneck.primary_bottleneck,
            "efficiency": bottleneck.efficiency,
        }
        result.history.append(iter_record)

        if verbose:
            gap_pct = (actual_makespan - deadline_hours) / deadline_hours * 100
            logger.info(f"  实际工期: {actual_makespan:.1f}h (目标{deadline_hours:.0f}h, 差距{gap_pct:+.1f}%)")
            logger.info(f"  首要瓶颈: {bottleneck.primary_bottleneck}, 效率: {bottleneck.efficiency:.1%}")

        # 3d. 记录最优（工期满足 + 人最少）
        within_deadline = actual_makespan <= deadline_hours * (1.0 + convergence_tolerance)
        if within_deadline and total_virtual < best_total_workers:
            best_makespan = actual_makespan
            best_schedule = schedule
            best_counts = dict(current_counts)
            best_total_workers = total_virtual
            if verbose:
                logger.info(f"  [BEST] 新最优: {total_virtual}人 → {actual_makespan:.1f}h")

        # Fallback: 当工期未满足时，记录 makespan 最小的方案
        if not within_deadline and actual_makespan < fallback_makespan:
            fallback_makespan = actual_makespan
            fallback_schedule = schedule
            fallback_counts = dict(current_counts)
            if verbose:
                logger.info(f"  [FALLBACK] 记录最接近方案: {total_virtual}人 → {actual_makespan:.1f}h")

        # 3e. 判断收敛
        gap_ratio = actual_makespan / deadline_hours if deadline_hours > 0 else 1.0
        # 收敛条件: 工期在目标容差内 [0.95*target, 1.05*target]
        in_tolerance = abs(gap_ratio - 1.0) <= convergence_tolerance

        if in_tolerance:
            if verbose:
                logger.info(f"  [CONVERGED] 工期 {actual_makespan:.1f}h 在目标 {deadline_hours:.0f}h "
                      f"容差 {convergence_tolerance:.0%} 内")
            result.converged = True
            break

        # 如果工期已满足且处于reduce阶段但找不到可减的 → 收敛
        if within_deadline and phase == "reduce" and not _has_reducible_trade(
            bottleneck, current_counts
        ):
            if verbose:
                logger.info(f"  [CONVERGED] 工期满足目标且无进一步精简空间")
            result.converged = True
            break

        # 停滞检测: 连续3次迭代 makespan 未改善 → 结构性瓶颈，停止迭代
        if len(result.history) >= MP_STAGNATION_LIMIT:
            recent = [h["makespan"] for h in result.history[-MP_STAGNATION_LIMIT:]]
            if all(abs(m - recent[0]) < 0.01 for m in recent):
                if verbose:
                    logger.info(f"  [STOP] 工期连续3次迭代未改善 ({recent[0]:.1f}h)，"
                          f"检测到结构性瓶颈（DAG依赖限制），停止迭代")
                break

        # 3f. 调整人数
        adjusted = False

        if gap_ratio > 1.0 + convergence_tolerance:
            # ---- 工期超标 → 加人 ----
            phase = "add"
            if bottleneck and bottleneck.trades:
                for trade_analysis in bottleneck.trades:
                    trade = trade_analysis.trade
                    if trade not in current_counts:
                        continue
                    if trade_analysis.utilization > 0.8:
                        current_count = current_counts[trade]
                        if trade_analysis.utilization > 1.0:
                            # 严重瓶颈：按利用率超出比例加人
                            added = max(1, int(math.ceil(
                                current_count * (trade_analysis.utilization - 1.0)
                            )))
                        else:
                            added = 1
                        current_counts[trade] += added
                        if verbose:
                            logger.info(f"    +{added} {trade} ({current_count} -> {current_counts[trade]}, "
                                  f"利用率{trade_analysis.utilization:.1%})")
                        adjusted = True
                        break  # 一次只加一个工种

            if not adjusted and bottleneck and bottleneck.trades:
                top_trade = bottleneck.trades[0].trade
                if top_trade in current_counts:
                    current_counts[top_trade] += 1
                    if verbose:
                        logger.info(f"    +1 {top_trade} (微调)")
                    adjusted = True

        elif gap_ratio < 1.0 - convergence_tolerance:
            # ---- 工期有余 → 减人 ----
            phase = "reduce"

            # 优先大步缩减：工期远低于目标时所有工种按比例缩减
            if _aggressive_reduce_counts(current_counts, actual_makespan,
                                         deadline_hours, bottleneck, verbose):
                adjusted = True
            elif bottleneck and bottleneck.trades:
                # 常规微调：按利用率从低到高逐个减
                low_util = [ta for ta in bottleneck.trades
                           if ta.trade in current_counts
                           and current_counts[ta.trade] > 1]
                low_util.sort(key=lambda ta: ta.utilization)

                if low_util:
                    trade = low_util[0].trade
                    if current_counts.get(trade, 0) > 1:
                        current_counts[trade] -= 1
                        if verbose:
                            logger.info(f"    -1 {trade} ({current_counts[trade]+1} -> {current_counts[trade]}, "
                                  f"利用率{low_util[0].utilization:.1%})")
                        adjusted = True
        else:
            # 在容差内
            if verbose:
                logger.info(f"  [CONVERGED] 工期 {actual_makespan:.1f}h 在目标容差内")
            result.converged = True
            break

        if not adjusted:
            # 如果工期已满足目标但无法进一步精简，标记为收敛
            if within_deadline:
                result.converged = True
                if verbose:
                    logger.info(f"  [CONVERGED] 工期 {actual_makespan:.1f}h 满足目标，"
                          f"且无法进一步精简人员")
            else:
                if verbose:
                    logger.info(f"  [STOP] 无法进一步调整，停止迭代")
            break

    # ---- 步骤4: 组装结果 ----
    # 如果未找到满足工期的方案，使用最接近的方案作为 fallback
    if best_schedule is None and fallback_schedule is not None:
        best_schedule = fallback_schedule
        best_counts = fallback_counts
        best_makespan = fallback_makespan
        if verbose:
            logger.info(f"\n  [INFO] 未找到满足工期({deadline_hours:.0f}h)的方案，"
                  f"使用最接近方案: {best_makespan:.1f}h")

    result.iterations = len(result.history)
    result.trade_worker_counts = best_counts if best_counts else current_counts
    result.schedule = best_schedule
    result.actual_makespan = best_makespan if best_makespan < float('inf') else 0

    # 检查超出原始人员库的部分
    for trade, count in result.trade_worker_counts.items():
        orig = original_counts.get(trade, 0)
        if count > orig:
            result.exceeded_trades[trade] = count - orig

    # V5: 计算两个缺人选项
    result.total_workers_available = sum(1 for _ in trade_index.values()
                                         for __ in _) if trade_index else 0
    # 实际去重计数
    all_names: set[str] = set()
    for wlist in trade_index.values():
        for w in wlist:
            all_names.add(w.name)
    result.total_workers_available = len(all_names)

    for trade, need in result.trade_worker_counts.items():
        have = original_counts.get(trade, 0)
        result.option_a_shortage[trade] = max(0, need - have)
        result.option_b_shortage[trade] = max(0, need - result.total_workers_available)
    result.total_shortage_a = sum(result.option_a_shortage.values())
    result.total_shortage_b = sum(result.option_b_shortage.values())

    # 生成建议
    _generate_recommendations(result, projects, calendar)

    if verbose:
        logger.info(f"\n{'='*60}")
        logger.info(f"求解完成: {result.iterations} 次迭代, "
              f"{'已收敛' if result.converged else '未收敛'}")
        logger.info(f"目标工期: {target_deadline:.1f}h ({target_deadline/8:.1f} 工作天)")
        logger.info(f"实际工期: {result.actual_makespan:.1f}h ({result.actual_makespan/8:.1f} 工作天)")
        logger.info(f"\n最少人员方案:")
        for trade in sorted(result.trade_worker_counts.keys(),
                           key=lambda t: result.trade_worker_counts[t], reverse=True):
            count = result.trade_worker_counts[trade]
            orig = original_counts.get(trade, 0)
            flag = f" (现有{orig}人, 缺{count-orig}人)" if count > orig else f" (现有{orig}人, 够)"
            logger.info(f"  {trade}: {count} 人{flag}")
        if result.recommendations:
            logger.info(f"\n建议:")
            for rec in result.recommendations:
                logger.info(f"  - {rec}")

    return result


# ============================================================
# 辅助函数
# ============================================================

# norm_trade 已移除，统一使用 decoder.normalize_trade
# 调用方式: code_map = _build_trade_code_map(trade_index)
#           norm = normalize_trade(trade, code_map, trade_index)

def _estimate_daily_work_hours(calendar: WorkingCalendar, deadline_hours: float) -> float:
    """估算每天平均工作小时数"""
    if calendar is None:
        return 8.0  # 默认每天8小时
    # 统计一周配置中的工作时段
    def _parse_time(t_str: str) -> float:
        parts = t_str.split(":")
        return float(parts[0]) + float(parts[1]) / 60.0

    total_weekly = 0.0
    for day_name in calendar.DAY_NAMES:
        slots = calendar.config.schedule.get(day_name, [])
        for start_str, end_str in slots:
            total_weekly += _parse_time(end_str) - _parse_time(start_str)
    return total_weekly / 7.0  # 日均工作小时


def _generate_virtual_workers(
    trade_counts: dict[str, int],
    original_trade_index: dict[str, list[Worker]],
    projects: list[Project],
) -> list[Worker]:
    """
    根据工种→人数 生成虚拟人员。
    优先复用原始人员库里的真实人员，不够时用虚拟人员补充。
    """
    workers: list[Worker] = []
    used_names: set[str] = set()

    # 收集所有作业区
    all_zones: set[str] = set()
    for p in projects:
        if p.zone:
            all_zones.add(p.zone)

    for trade, need_count in trade_counts.items():
        original_workers = original_trade_index.get(trade, [])
        # 优先用真实人员
        added = 0
        for w in original_workers:
            if added >= need_count:
                break
            if w.name not in used_names:
                workers.append(w)
                used_names.add(w.name)
                added += 1

        # 不够 → 生成虚拟人员
        for i in range(need_count - added):
            virt_name = f"[虚拟]{trade}_{i+1}"
            while virt_name in used_names:
                i += 1
                virt_name = f"[虚拟]{trade}_{i+1}"
            workers.append(Worker(
                name=virt_name,
                trades={trade},
                familiar_zones=set(),
                total_jobs=0,
                zone_job_counts={},
            ))
            used_names.add(virt_name)

    return workers


def _generate_recommendations(
    result: MinPeopleResult,
    projects: list[Project],
    calendar: WorkingCalendar = None,
):
    """生成人员建议文本"""
    recs = []

    if result.exceeded_trades:
        recs.append(f"现有人员不足，需增加以下工种:")
        for trade, shortage in sorted(result.exceeded_trades.items(),
                                       key=lambda x: x[1], reverse=True):
            total = result.trade_worker_counts[trade]
            recs.append(f"  {trade}: 现有人员不足，需 {total} 人 (缺 {shortage} 人)")

    # 检查是否工期完全不可达成
    if not result.converged:
        gap = result.actual_makespan - result.target_deadline
        if gap > 0:
            recs.append(f"经 {result.iterations} 次迭代后工期仍超 {gap:.1f}h")
            recs.append("建议考虑方案A(延长工时)或方案C(混合方案)")

    if not recs:
        recs.append("现有人员可满足目标工期")

    result.recommendations = recs


def _aggressive_reduce_counts(
    current_counts: dict[str, int],
    actual_makespan: float,
    deadline_hours: float,
    bottleneck,
    verbose: bool,
) -> bool:
    """
    大步缩减：当工期远低于目标时，按比例缩小所有工种人数。

    返回 True 表示进行了调整。
    """
    ratio = deadline_hours / actual_makespan
    if ratio <= MP_REDUCE_RATIO:
        return False  # 差距不大，用常规微调

    adjusted = False
    for trade in list(current_counts.keys()):
        old_count = current_counts[trade]
        if old_count <= 1:
            continue
        # 按比例缩减，但保留一点缓冲（乘0.9让利用率回升）
        new_count = max(1, int(math.ceil(old_count / ratio * MP_REDUCE_DAMPING)))
        if new_count < old_count:
            current_counts[trade] = new_count
            adjusted = True

    if adjusted and verbose:
        logger.info(f"    [大步缩减] ratio={ratio:.1f}x, 当前总人数 {sum(current_counts.values())}")

    return adjusted


def _has_reducible_trade(bottleneck, current_counts: dict[str, int]) -> bool:
    """检查是否还有可以缩减的工种"""
    if bottleneck is None or not bottleneck.trades:
        return False
    for ta in bottleneck.trades:
        trade = ta.trade
        if trade in current_counts and current_counts[trade] > 1:
            return True
    return False


def _format_counts(counts: dict[str, int]) -> str:
    """格式化输出工种人数"""
    items = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    return ", ".join(f"{t}:{c}" for t, c in items[:6]) + (
        "..." if len(items) > 6 else ""
    )
