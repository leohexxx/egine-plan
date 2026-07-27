"""遗传算法引擎 V6.1 — 启发式种子 + 并行评估 + LRU缓存 + 移民策略"""
import random
import copy
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Optional
from engine_plan.models import Project, Worker
from engine_plan.decoder import parallel_sgs, ScheduleResult
from engine_plan.fitness import (
    fitness_min_time, fitness_min_people, build_resource_profile,
)
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.config import (
    GA_POP_SIZE, GA_MAX_GENS, GA_CROSSOVER_RATE, GA_MUTATION_RATE,
    GA_ELITE_RATIO, GA_EARLY_STOP_GENS, GA_SEED_RATIO,
    GA_PARALLEL_MIN_POP, GA_PARALLEL_MAX_WORKERS,
    GA_DECODE_CACHE_MAX, GA_DECODE_CACHE_EVICT,
    GA_IMMIGRATION_RATIO, GA_IMMIGRATION_TRIGGER,
)


def build_dependency_map(projects: list[Project]) -> dict[str, set[str]]:
    deps: dict[str, set[str]] = {}
    for p in projects:
        deps[p.id] = set()
    for p in projects:
        for s in p.steps:
            if s.dep_proj and s.dep_proj in deps and s.dep_proj != p.id:
                deps[p.id].add(s.dep_proj)
    return deps


def is_topologically_valid(priority_list, projects):
    deps = build_dependency_map(projects)
    seen = set()
    for proj_id in priority_list:
        for dep in deps.get(proj_id, set()):
            if dep not in seen:
                return False
        seen.add(proj_id)
    return True


def _make_random_individual(proj_ids, deps, rev_deps):
    remaining = set(proj_ids)
    in_degree = {pid: len(deps.get(pid, set())) for pid in proj_ids}
    individual = []
    while remaining:
        available = [pid for pid in remaining if in_degree[pid] == 0]
        if not available:
            available = list(remaining)
        chosen = random.choice(available)
        individual.append(chosen)
        remaining.remove(chosen)
        for dependent in rev_deps.get(chosen, []):
            if dependent in remaining:
                in_degree[dependent] -= 1
    return individual


def _seeded_individual(seed, all_ids, deps, rev_deps):
    seed_set = set(seed)
    new_ids = [pid for pid in all_ids if pid not in seed_set]
    if not new_ids:
        return seed
    all_remaining = set(all_ids)
    full_in_degree = {pid: len(deps.get(pid, set())) for pid in all_ids}
    seed_pos = {pid: i for i, pid in enumerate(seed)}
    result = []
    while all_remaining:
        available = [pid for pid in all_remaining if full_in_degree[pid] == 0]
        if not available:
            available = list(all_remaining)
        if random.random() < 0.7:
            chosen = min(available, key=lambda pid: seed_pos.get(pid, 9999))
        else:
            chosen = random.choice(available)
        result.append(chosen)
        all_remaining.remove(chosen)
        for dependent in rev_deps.get(chosen, []):
            if dependent in all_remaining:
                full_in_degree[dependent] -= 1
    return result


def generate_heuristic_seeds(projects: list[Project],
                            trade_index: dict[str, list[Worker]] = None,
                            n_seeds: int = 3) -> list[list[str]]:
    """
    🆕 V6: 生成瓶颈感知的启发式种子排列。

    策略:
      1. 计算每个项目对每个工种的"瓶颈压力"
      2. 拓扑排序时，优先选择瓶颈需求最高的就绪项目
      3. 确保最终排列满足跨项目依赖约束（topologically valid）

    这确保瓶颈工种的工时集中在排程前期，减少该工种后期的空闲等待。
    """
    if not trade_index:
        sorted_ids = sorted(projects, key=lambda p: p.critical_path_hours, reverse=True)
        return [[p.id for p in sorted_ids]]

    deps = build_dependency_map(projects)
    proj_ids = [p.id for p in projects]
    rev_deps: dict[str, list[str]] = {pid: [] for pid in proj_ids}
    for pid, dep_set in deps.items():
        for d in dep_set:
            rev_deps.setdefault(d, []).append(pid)

    # 计算各项目对每个工种的需求
    from engine_plan.decoder import _build_trade_code_map, _normalize_trade
    code_map = _build_trade_code_map(trade_index)

    proj_trade_demand: dict[str, dict[str, float]] = {}
    for p in projects:
        demand: dict[str, float] = {}
        for s in p.steps:
            for w in s.workers:
                norm = _normalize_trade(w.trade, code_map, trade_index)
                demand[norm] = demand.get(norm, 0.0) + s.duration * max(1, w.count)
        proj_trade_demand[p.id] = demand

    trades_sorted = sorted(trade_index.keys(),
                          key=lambda t: sum(proj_trade_demand.get(pid, {}).get(t, 0)
                                           for pid in proj_ids), reverse=True)

    seeds = []
    for trade in trades_sorted[:n_seeds]:
        # 🆕 V6: 用 _make_random_individual 生成 50 个候选排列，
        # 按瓶颈需求打分（需求高的项目排前面的得分高），取最优
        best_order = None
        best_score = -1.0
        for _ in range(50):
            candidate = _make_random_individual(proj_ids, deps, rev_deps)
            if len(candidate) != len(proj_ids):
                continue
            # 打分: Σ(position_weight × demand)，越靠前权重越高
            score = 0.0
            for pos, pid in enumerate(candidate):
                weight = len(proj_ids) - pos  # 前面权重高
                score += weight * proj_trade_demand.get(pid, {}).get(trade, 0)
            if score > best_score:
                best_score = score
                best_order = candidate
        if best_order:
            seeds.append(best_order)

    # 🆕 依赖链深度种子: 被其他项目依赖最多的项目排最前
    # 这样可以最小化跨项目依赖的等待时间
    dep_depth_seed = _dependency_depth_seed(proj_ids, deps, rev_deps)
    if dep_depth_seed:
        seeds.append(dep_depth_seed)

    return seeds


def _dependency_depth_seed(
    proj_ids: list[str],
    deps: dict[str, set[str]],
    rev_deps: dict[str, list[str]],
) -> list[str] | None:
    """
    生成基于依赖链深度的种子排列。

    被其他项目依赖最多的项目排最前，以最小化跨项目等待。
    使用修改的拓扑排序: 每次选择"被最多未排程项目依赖"的就绪项目。
    """
    remaining = set(proj_ids)
    in_degree = {pid: len(deps.get(pid, set())) for pid in proj_ids}
    result = []

    while remaining:
        available = [pid for pid in remaining if in_degree[pid] == 0]
        if not available:
            available = list(remaining)
        # 选择被最多剩余项目依赖的项目
        chosen = max(available, key=lambda pid: sum(
            1 for dep in rev_deps.get(pid, []) if dep in remaining
        ))
        result.append(chosen)
        remaining.remove(chosen)
        for dependent in rev_deps.get(chosen, []):
            if dependent in remaining:
                in_degree[dependent] -= 1

    return result if len(result) == len(proj_ids) else None


def initialize_population(projects, pop_size=100, seeds=None, seed_ratio=0.3):
    deps = build_dependency_map(projects)
    proj_ids = [p.id for p in projects]
    rev_deps: dict[str, list[str]] = {pid: [] for pid in proj_ids}
    for pid, dep_set in deps.items():
        for d in dep_set:
            rev_deps.setdefault(d, []).append(pid)

    population = []
    if seeds:
        n_seeded = int(pop_size * seed_ratio)
        for seed in seeds[:n_seeded]:
            if len(seed) < 1:
                continue
            individual = _seeded_individual(seed, proj_ids, deps, rev_deps)
            if individual and is_topologically_valid(individual, projects):
                population.append(individual)
            if len(population) >= n_seeded:
                break

    while len(population) < pop_size:
        individual = _make_random_individual(proj_ids, deps, rev_deps)
        population.append(individual)
    return population


def tournament_select(population, fitnesses, k=2, tournament_size=3):
    selected = []
    effective_ts = min(tournament_size, len(population))
    for _ in range(k):
        candidates = random.sample(range(len(population)), effective_ts)
        winner_idx = min(candidates, key=lambda i: fitnesses[i])
        selected.append(copy.deepcopy(population[winner_idx]))
    return selected


def order_crossover(parent1, parent2, deps=None, rev_deps=None):
    size = len(parent1)
    proj_ids = list(parent1)
    if deps is None:
        deps = {pid: set() for pid in proj_ids}
    if rev_deps is None:
        rev_deps = {pid: [] for pid in proj_ids}
        for pid, dep_set in deps.items():
            for d in dep_set:
                rev_deps.setdefault(d, []).append(pid)
    remaining = set(proj_ids)
    in_degree = {pid: len(deps.get(pid, set())) for pid in proj_ids}
    pos1 = {pid: i for i, pid in enumerate(parent1)}
    pos2 = {pid: i for i, pid in enumerate(parent2)}
    child = []
    while remaining:
        available = [pid for pid in remaining if in_degree[pid] == 0]
        if not available:
            available = list(remaining)
        if random.random() < 0.5:
            chosen = min(available, key=lambda pid: pos1.get(pid, 9999))
        else:
            chosen = min(available, key=lambda pid: pos2.get(pid, 9999))
        child.append(chosen)
        remaining.remove(chosen)
        for dependent in rev_deps.get(chosen, []):
            if dependent in remaining:
                in_degree[dependent] -= 1
    return child


def swap_mutate(individual, projects, mutation_rate=0.1):
    mutated = copy.deepcopy(individual)
    for i in range(len(mutated) - 1):
        if random.random() < mutation_rate:
            j = i + 1
            swapped = copy.deepcopy(mutated)
            swapped[i], swapped[j] = swapped[j], swapped[i]
            if is_topologically_valid(swapped, projects):
                mutated = swapped
    return mutated


@dataclass
class GAConfig:
    pop_size: int = GA_POP_SIZE
    max_gens: int = GA_MAX_GENS
    crossover_rate: float = GA_CROSSOVER_RATE
    mutation_rate: float = GA_MUTATION_RATE
    elite_ratio: float = GA_ELITE_RATIO
    early_stop_gens: int = GA_EARLY_STOP_GENS
    seed: int | None = None
    # 🆕 UX优化: 进度回调
    progress_callback: Optional[Callable[[int, int, float, float], None]] = None
    # callback(generation, max_gens, best_fitness, elapsed_seconds)


# ============================================================
# LRU 解码缓存（替代简单 dict + 大小限制）
# ============================================================

class LruDecodeCache:
    """LRU 解码缓存：缓存 parallel_sgs 结果，避免重复计算

    V6.1: 替代原来的简单 dict + len < 5000 限制，提供 LRU 淘汰
    """

    def __init__(self, max_size: int = GA_DECODE_CACHE_MAX):
        self._cache: OrderedDict[tuple, tuple[float, any]] = OrderedDict()
        self._max_size = max_size
        self._hits = 0
        self._misses = 0

    def get(self, key: tuple) -> tuple[float, any] | None:
        if key in self._cache:
            self._cache.move_to_end(key)
            self._hits += 1
            return self._cache[key]
        self._misses += 1
        return None

    def put(self, key: tuple, value: tuple[float, any]):
        if key in self._cache:
            self._cache.move_to_end(key)
        else:
            if len(self._cache) >= self._max_size:
                # 淘汰最旧的 25%
                evict_count = int(self._max_size * GA_DECODE_CACHE_EVICT)
                for _ in range(evict_count):
                    self._cache.popitem(last=False)
            self._cache[key] = value

    def __contains__(self, key):
        return key in self._cache

    @property
    def hit_rate(self) -> float:
        total = self._hits + self._misses
        return self._hits / total if total > 0 else 0.0

    def clear(self):
        self._cache.clear()
        self._hits = 0
        self._misses = 0


def run_ga(projects, workers, trade_index, mode,
           target_deadline=None, config=None, seeds=None, seed_ratio=GA_SEED_RATIO,
           calendar=None, daily_hour_limits=None):
    """V6.1: 新增 LRU 缓存 + 移民策略"""
    if config is None:
        config = GAConfig()
    if config.seed is not None:
        random.seed(config.seed)

    pop = initialize_population(projects, config.pop_size,
                                seeds=seeds, seed_ratio=seed_ratio)
    history = []
    best_result = None
    best_individual = None
    best_fitness = float('inf')
    no_improve_gens = 0

    deps = build_dependency_map(projects)
    proj_ids = [p.id for p in projects]
    rev_deps: dict[str, list[str]] = {pid: [] for pid in proj_ids}
    for pid, dep_set in deps.items():
        for d in dep_set:
            rev_deps.setdefault(d, []).append(pid)

    # V6.1: LRU 解码缓存（替代简单 dict + 大小限制）
    _decode_cache = LruDecodeCache()

    # 并行评估：Windows 用 spawn，需传配置字典重建 calendar
    _use_parallel = (config.pop_size >= 16 and calendar is not None)
    _cal_config = (calendar.config if calendar else None)
    _base_date = (calendar.base_date.strftime('%Y-%m-%d') if calendar else None)

    t_start = time.time()

    for gen in range(config.max_gens):
        fitnesses = []
        results = []

        if _use_parallel:
            try:
                from concurrent.futures import ProcessPoolExecutor, as_completed
                # 同一代可能包含大量相同染色体。先按方案去重，再查跨代
                # LRU；每个唯一方案只提交一次，结果回填到全部重复位置。
                key_to_indices: dict[tuple, list[int]] = {}
                for i, ind in enumerate(pop):
                    key_to_indices.setdefault(tuple(ind), []).append(i)

                gen_results = [None] * len(pop)
                pending: dict[tuple, tuple] = {}
                for ind_key, indices in key_to_indices.items():
                    cached = _decode_cache.get(ind_key)
                    if cached is not None:
                        for i in indices:
                            gen_results[i] = cached
                    else:
                        pending[ind_key] = (
                            list(ind_key), projects, workers, trade_index,
                            _cal_config, _base_date, mode, target_deadline,
                            best_fitness, daily_hour_limits,
                        )

                with ProcessPoolExecutor(
                    max_workers=min(GA_PARALLEL_MAX_WORKERS, config.pop_size)
                ) as executor:
                    futures = {
                        executor.submit(_eval_individual, args): ind_key
                        for ind_key, args in pending.items()
                    }
                    for future in as_completed(futures):
                        ind_key = futures[future]
                        try:
                            evaluated = future.result(timeout=60)
                            _decode_cache.put(ind_key, evaluated)
                            for i in key_to_indices[ind_key]:
                                gen_results[i] = evaluated
                        except Exception:
                            for i in key_to_indices[ind_key]:
                                gen_results[i] = None
                # 串行回填失败项
                for i in range(len(pop)):
                    if gen_results[i] is None:
                        ind_key = tuple(pop[i])
                        cached = _decode_cache.get(ind_key)
                        if cached is not None:
                            gen_results[i] = cached
                        else:
                            result = parallel_sgs(
                                projects, pop[i], workers, trade_index, calendar,
                                daily_hour_limits=daily_hour_limits,
                            )
                            if mode == "min_people":
                                p = build_resource_profile(result)
                                fit = fitness_min_people(
                                    result, target_deadline or result.makespan, len(workers))
                            else:
                                fit = fitness_min_time(result, len(workers))
                            gen_results[i] = (fit, result)
                            _decode_cache.put(ind_key, gen_results[i])
                for fit, r in gen_results:
                    fitnesses.append(fit)
                    results.append(r)
            except Exception as exc:
                # Windows spawn 子进程崩溃时回退到串行评估。
                import warnings
                warnings.warn(
                    "Parallel GA evaluation failed; falling back to serial "
                    f"({type(exc).__name__}: {exc})",
                    RuntimeWarning,
                    stacklevel=2,
                )
                _use_parallel = False
                fitnesses.clear()
                results.clear()

        # 并行不可用或本代并行评估失败时，完整地串行重算本代。
        # 并行成功时则保留上面收集的结果，并进入共同的进化流程。
        if not fitnesses:
            for ind in pop:
                ind_key = tuple(ind)
                cached = _decode_cache.get(ind_key)
                if cached is not None:
                    fit, result = cached
                else:
                    result = parallel_sgs(
                        projects, ind, workers, trade_index, calendar,
                        daily_hour_limits=daily_hour_limits,
                    )
                    if mode == "min_people":
                        profile = build_resource_profile(result)
                        fit = fitness_min_people(
                            result, target_deadline or result.makespan, len(workers))
                    else:
                        # 适应度必须只由染色体和输入决定，才能安全跨代缓存。
                        # 不能依赖会随代变化的 best_fitness。
                        fit = fitness_min_time(result, len(workers))
                    _decode_cache.put(ind_key, (fit, result))
                fitnesses.append(fit)
                results.append(result)

        min_idx = min(range(len(fitnesses)), key=lambda i: fitnesses[i])
        if fitnesses[min_idx] < best_fitness:
            best_fitness = fitnesses[min_idx]
            best_result = results[min_idx]
            best_individual = copy.deepcopy(pop[min_idx])
            no_improve_gens = 0
        else:
            no_improve_gens += 1
        history.append(best_fitness)

        # V6.1: 早熟检测 + 移民策略
        immigration_trigger = int(config.early_stop_gens * GA_IMMIGRATION_TRIGGER)
        if no_improve_gens >= immigration_trigger and no_improve_gens < config.early_stop_gens - 3:
            n_immigrants = max(1, int(config.pop_size * GA_IMMIGRATION_RATIO))
            if no_improve_gens % 3 == 0:  # 每3代注入一次
                for i in range(n_immigrants):
                    immigrant = _make_random_individual(proj_ids, deps, rev_deps)
                    pop[i] = immigrant

        # 🆕 UX优化: 进度回调
        if config.progress_callback:
            config.progress_callback(gen + 1, config.max_gens, best_fitness,
                                     time.time() - t_start)

        if no_improve_gens >= config.early_stop_gens:
            break

        n_elite = max(1, int(config.pop_size * config.elite_ratio))
        elite_indices = sorted(range(len(fitnesses)),
                                key=lambda i: fitnesses[i])[:n_elite]
        new_pop = [copy.deepcopy(pop[i]) for i in elite_indices]

        max_attempts = config.pop_size * 50
        attempts = 0
        while len(new_pop) < config.pop_size and attempts < max_attempts:
            attempts += 1
            if random.random() < config.crossover_rate:
                parents = tournament_select(pop, fitnesses, k=2)
                child = order_crossover(parents[0], parents[1], deps, rev_deps)
            else:
                child = copy.deepcopy(random.choice(pop))
            child = swap_mutate(child, projects, config.mutation_rate)
            if is_topologically_valid(child, projects):
                new_pop.append(child)

        while len(new_pop) < config.pop_size:
            fallback = _make_random_individual(proj_ids, deps, rev_deps)
            new_pop.append(fallback)
        pop = new_pop[:config.pop_size]

    if best_result is None:
        best_result = parallel_sgs(
            projects, pop[0], workers, trade_index, calendar,
            daily_hour_limits=daily_hour_limits,
        )
        best_individual = pop[0]

    return best_result, history, best_individual


# ---- 并行评估辅助（模块级，可 pickle） ----
def _eval_individual(args):
    """评估单个个体（供 ProcessPoolExecutor 并行调用）"""
    (ind, projects, workers, trade_index, calendar_config, base_date,
     mode, target_deadline, best_fitness, daily_hour_limits) = args
    n_workers = len(workers)
    # 重建日历（WorkingCalendar 含缓存，不可跨进程共享）
    cal = WorkingCalendar(calendar_config, base_date=base_date) if calendar_config else None
    result = parallel_sgs(
        projects, list(ind), workers, trade_index, cal,
        daily_hour_limits=daily_hour_limits,
    )
    if mode == "min_people":
        profile = build_resource_profile(result)
        fit = fitness_min_people(result, target_deadline or result.makespan, n_workers)
    else:
        fit = fitness_min_time(result, n_workers)
    return fit, result
