"""
两级编排器 V4.1 — 双模式清晰分离

  min_time (逻辑一): 定人员池 → 最短工期
    输入: 固定人员列表 + 项目
    求解: GA 优化项目优先级排列 → parallel_sgs 解码 → 输出排程
    输出: 排程结果 + 瓶颈报告

  min_people (逻辑二): 定工期 → 最少各工种人数
    输入: 目标工期 + 项目 + 现有人员库（参考）
    求解: 迭代瓶颈分析 → 调整虚拟人员数量 → GA验证排程 → 收敛
    输出: 每工种最少人数 + 验证排程 + 招聘建议
"""
import time
from collections import defaultdict

from engine_plan.models import Project, Worker
from engine_plan.decoder import ScheduleResult, parallel_sgs
from engine_plan.ga import run_ga, GAConfig, swap_mutate as _swap_mutate
from engine_plan.cache import InspectorCache
from engine_plan.bottleneck import BottleneckAnalyzer
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.min_people_solver import solve_min_people, MinPeopleResult
from engine_plan.log_utils import get_logger

logger = get_logger(__name__)


def group_by_inspector(projects: list[Project]) -> dict[str, list[Project]]:
    groups: dict[str, list[Project]] = defaultdict(list)
    for p in projects:
        inspector = p.inspector or "UNKNOWN"
        groups[inspector].append(p)
    return dict(groups)


def two_level_schedule(
    projects,
    workers: list[Worker],
    trade_index: dict,
    mode,
    resource_limits=None,
    target_deadline=None,
    ga_config=None,
    cache=None,
    event_id=None,
    seed_ratio=0.3,
    calendar=None,
    do_bottleneck=True,
):
    """
    两级排程编排器。

    两个模式:
      - "min_time":  定人员 → 求最短工期（逻辑一）
      - "min_people": 定工期 → 求最少各工种人数（逻辑二）
    """
    if not projects:
        return None
    if ga_config is None:
        ga_config = GAConfig()
    if cache is None:
        cache = InspectorCache()

    # ================================================================
    # 逻辑一: min_time — 定人员池，求最短工期
    # ================================================================
    if mode == "min_time":
        return _run_min_time(
            projects=projects, workers=workers, trade_index=trade_index,
            ga_config=ga_config, cache=cache, event_id=event_id,
            seed_ratio=seed_ratio, calendar=calendar,
            do_bottleneck=do_bottleneck, resource_limits=resource_limits,
        )

    # ================================================================
    # 逻辑二: min_people — 定工期，求最少各工种人数
    # ================================================================
    elif mode == "min_people":
        return _run_min_people(
            projects, workers, trade_index,
            target_deadline=target_deadline,
            ga_config=ga_config,
            cache=cache,
            event_id=event_id,
            calendar=calendar,
            resource_limits=resource_limits,
        )

    else:
        raise ValueError(f"未知模式: {mode}，支持 min_time / min_people")


# ================================================================
# 逻辑一实现: min_time
# ================================================================

def _run_min_time(
    projects, workers, trade_index,
    ga_config, cache=None, event_id=None, seed_ratio=0.3,
    calendar=None, do_bottleneck=True, resource_limits=None,
) -> ScheduleResult | None:
    """定人员池 → GA 优化项目顺序 → 最短工期"""

    if cache is None:
        cache = InspectorCache()

    # ---- 历史种子 ----
    seeds = []
    current_ids = sorted(p.id for p in projects)
    if event_id:
        hist = cache.load_best_arrangements(event_id)
        if hist:
            seeds = cache.extract_seeds_from_history(current_ids, hist)
            if seeds:
                logger.info(f"缓存命中: 事件 '{event_id}', {len(seeds)} 个种子排列")

    if not seeds:
        similar = cache.find_similar_events(current_ids, min_overlap_ratio=0.5)
        if similar:
            best_match = similar[0]
            seeds = cache.extract_seeds_from_history(current_ids, best_match)
            if seeds:
                overlap_pct = int(best_match["overlap_ratio"] * 100)
                logger.info(f"相似事件匹配: '{best_match['event_id']}' "
                            f"(重叠{overlap_pct}%), {len(seeds)} 个种子")

    if not seeds:
        # 🆕 V6: 无历史缓存时，生成瓶颈感知的启发式种子
        from engine_plan.ga import generate_heuristic_seeds
        seeds = generate_heuristic_seeds(projects, trade_index, n_seeds=3)
        if seeds:
            logger.info(f"生成瓶颈启发式种子: {len(seeds)} 个 (按工种需求排序)")
        else:
            logger.info("无缓存命中，从头计算")

    # ---- 点检拓扑缓存 ----
    inspector_groups = group_by_inspector(projects)
    for inspector, group_projects in inspector_groups.items():
        cached = cache.load_inspector_dag(inspector)
        if not cached:
            logger.info(f"首次缓存点检 '{inspector}' 拓扑 ({len(group_projects)}个项目)")
            cache.build_and_cache_inspector_topology(inspector, group_projects)

    # ---- 运行 GA ----
    t0 = time.time()
    result, history, best_arrangement = run_ga(
        list(projects),
        workers,
        trade_index,
        mode="min_time",
        config=ga_config,
        seeds=seeds,
        seed_ratio=seed_ratio,
        calendar=calendar,
        daily_hour_limits=resource_limits,
    )
    elapsed = time.time() - t0
    logger.info(f"GA耗时: {elapsed:.1f}s, 最优适应度: {min(history):.1f}")

    # ---- 瓶颈分析 ----
    if do_bottleneck and result:
        analyzer = BottleneckAnalyzer()
        report = analyzer.analyze(result, projects, workers, trade_index, calendar)
        result.bottleneck = report
        result.trade_utilization = {
            item.trade: item.utilization for item in report.trades
        }
        logger.info(f"首要瓶颈: {report.primary_bottleneck}, "
                    f"效率: {report.efficiency:.1%}, "
                    f"理论最优: {report.theoretical_makespan:.1f}h")

    # ---- 缓存最优排列 ----
    if event_id and best_arrangement:
        arrangements = [best_arrangement]
        for _ in range(2):
            variant = _swap_mutate(best_arrangement, projects, mutation_rate=0.3)
            if variant != best_arrangement:
                arrangements.append(variant)
        cache.save_best_arrangements(
            event_id=event_id, arrangements=arrangements,
            makespan=result.makespan if result else 0,
            mode="min_time",
            resource_info=resource_limits or {},
        )
        logger.info(f"最优排列已缓存至事件 '{event_id}'")

    return result


# ================================================================
# 逻辑二实现: min_people
# ================================================================

def _run_min_people(
    projects, workers, trade_index,
    target_deadline, ga_config, cache, event_id,
    calendar, resource_limits,
) -> ScheduleResult | None:
    """定工期 → 迭代求解最少各工种人数 → 验证排程"""

    if target_deadline is None:
        logger.warning("min_people 模式需要指定 --deadline，回退到 min_time")
        return _run_min_time(
            projects, workers, trade_index,
            ga_config=ga_config, cache=cache, event_id=event_id,
            seed_ratio=0.3, calendar=calendar, do_bottleneck=True,
            resource_limits=resource_limits,
        )

    logger.info(f"min_people: 目标工期 {target_deadline:.1f}h ({target_deadline/8:.1f} 工作天)")
    logger.info(f"现有人力: {len(workers)} 人, {len(trade_index)} 个工种")

    # 调用迭代求解器
    t0 = time.time()
    mp_result = solve_min_people(
        projects=projects,
        trade_index=trade_index,
        target_deadline=target_deadline,
        ga_config=ga_config,
        calendar=calendar,
        verbose=True,
    )
    elapsed = time.time() - t0
    logger.info(f"min_people求解耗时: {elapsed:.1f}s, {mp_result.iterations} 次迭代")

    # 包装为 ScheduleResult（兼容现有接口）
    schedule = mp_result.schedule
    if schedule is None:
        logger.error("min_people 求解失败")
        return None

    # 将人员方案信息附加到瓶颈报告中
    if schedule.bottleneck is None:
        schedule.bottleneck = BottleneckAnalyzer().analyze(
            schedule, projects,
            _build_workers_from_counts(mp_result.trade_worker_counts, trade_index, projects),
            trade_index, calendar,
        )

    # 扩展瓶颈报告，附加 min_people 特有信息
    schedule._min_people_info = {
        "target_deadline": target_deadline,
        "trade_worker_counts": mp_result.trade_worker_counts,
        "exceeded_trades": mp_result.exceeded_trades,
        "recommendations": mp_result.recommendations,
        "iterations": mp_result.iterations,
        "converged": mp_result.converged,
        "original_worker_counts": mp_result.original_worker_counts,
    }

    return schedule


# ================================================================
# 辅助函数
# ================================================================

def _build_workers_from_counts(
    trade_counts: dict[str, int],
    trade_index: dict[str, list[Worker]],
    projects: list[Project],
) -> list[Worker]:
    """根据工种→人数生成 Worker 列表（用于瓶颈分析）"""
    from engine_plan.min_people_solver import _generate_virtual_workers
    return _generate_virtual_workers(trade_counts, trade_index, projects)
