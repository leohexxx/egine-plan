"""遗传算法引擎 V4 — 适配 parallel_sgs 解码器"""
import random
import copy
from dataclasses import dataclass
from 调度引擎V5.models import Project, Worker
from 调度引擎V5.decoder import parallel_sgs, ScheduleResult
from 调度引擎V5.fitness import (
    fitness_min_time, fitness_min_people, build_resource_profile,
)
from 调度引擎V5.working_calendar import WorkingCalendar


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
    pop_size: int = 80       # V4: 降低以补偿 parallel_sgs 计算量
    max_gens: int = 100      # V4: 降低代数
    crossover_rate: float = 0.8
    mutation_rate: float = 0.1
    elite_ratio: float = 0.1
    early_stop_gens: int = 40
    seed: int | None = None


def run_ga(projects, workers, trade_index, mode,
           target_deadline=None, config=None, seeds=None, seed_ratio=0.3,
           calendar=None):
    """V4: 新增 calendar 参数传递给 parallel_sgs"""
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

    # Decoder result cache: individual tuple -> (fitness, result)
    _decode_cache: dict[tuple, tuple[float, any]] = {}

    # 并行评估：Windows 用 spawn，需传配置字典重建 calendar
    _use_parallel = (config.pop_size >= 16 and calendar is not None)
    _cal_config = (calendar.config if calendar else None)
    _base_date = (calendar.base_date.strftime('%Y-%m-%d') if calendar else None)

    for gen in range(config.max_gens):
        fitnesses = []
        results = []

        if _use_parallel:
            from concurrent.futures import ProcessPoolExecutor, as_completed
            # 打包参数（模块级函数 + 可序列化参数）
            mp_args = [
                (ind, projects, workers, trade_index, _cal_config, _base_date,
                 mode, target_deadline, best_fitness)
                for ind in pop
            ]
            with ProcessPoolExecutor(max_workers=min(8, config.pop_size)) as executor:
                futures = {executor.submit(_eval_individual, a): i
                          for i, a in enumerate(mp_args)}
                gen_results = [None] * len(pop)
                for future in as_completed(futures):
                    i = futures[future]
                    try:
                        gen_results[i] = future.result(timeout=60)
                    except Exception:
                        gen_results[i] = None
            # 串行回填失败项
            for i in range(len(pop)):
                if gen_results[i] is None:
                    ind_key = tuple(pop[i])
                    if ind_key in _decode_cache:
                        gen_results[i] = _decode_cache[ind_key]
                    else:
                        result = parallel_sgs(projects, pop[i], workers, trade_index, calendar)
                        if mode == "min_people":
                            p = build_resource_profile(result)
                            fit = fitness_min_people(
                                result, target_deadline or result.makespan)
                        else:
                            fit = fitness_min_time(result)
                        gen_results[i] = (fit, result)
            for fit, r in gen_results:
                fitnesses.append(fit)
                results.append(r)
        else:
            for ind in pop:
                ind_key = tuple(ind)
                if ind_key in _decode_cache:
                    fit, result = _decode_cache[ind_key]
                else:
                    result = parallel_sgs(projects, ind, workers, trade_index, calendar)
                    if mode == "min_people":
                        profile = build_resource_profile(result)
                        fit = fitness_min_people(
                            result, target_deadline or result.makespan)
                    else:
                        if (result.makespan > best_fitness * 1.5
                                and best_fitness < float('inf')):
                            fit = result.makespan * 100
                        else:
                            fit = fitness_min_time(result)
                    if len(_decode_cache) < 5000:
                        _decode_cache[ind_key] = (fit, result)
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
        best_result = parallel_sgs(projects, pop[0], workers, trade_index, calendar)
        best_individual = pop[0]

    return best_result, history, best_individual


# ---- 并行评估辅助（模块级，可 pickle） ----
def _eval_individual(args):
    """评估单个个体（供 ProcessPoolExecutor 并行调用）"""
    (ind, projects, workers, trade_index, calendar_config, base_date,
     mode, target_deadline, best_fitness) = args
    # 重建日历（WorkingCalendar 含缓存，不可跨进程共享）
    cal = WorkingCalendar(calendar_config, base_date=base_date) if calendar_config else None
    result = parallel_sgs(projects, list(ind), workers, trade_index, cal)
    if mode == "min_people":
        profile = build_resource_profile(result)
        fit = fitness_min_people(result, target_deadline or result.makespan)
    else:
        if result.makespan > best_fitness * 1.5 and best_fitness < float('inf'):
            fit = result.makespan * 100
        else:
            fit = fitness_min_time(result)
    return fit, result
