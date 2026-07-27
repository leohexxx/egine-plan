"""
GA 模块单元测试

验证:
  - build_dependency_map: 跨项目依赖图
  - is_topologically_valid: 拓扑合法性检查
  - initialize_population: 种群初始化
  - order_crossover: 交叉算子
  - swap_mutate: 变异算子
  - GAConfig: 配置默认值
"""
import pytest
import concurrent.futures
import warnings
from engine_plan.models import Project, Step, Worker
from engine_plan.ga import (
    build_dependency_map, is_topologically_valid,
    _make_random_individual, initialize_population,
    order_crossover, swap_mutate, GAConfig, run_ga,
    generate_heuristic_seeds,
)
from engine_plan.working_calendar import WorkingCalendar


def make_project(pid, deps=None):
    proj = Project(id=pid, name=f"proj_{pid}")
    if deps:
        proj.steps.append(
            Step(id=1, step_index=1, name="s1", duration=2.0,
                 start_node=1, end_node=2,
                 dep_proj=deps, dep_step=2)
        )
    else:
        proj.steps.append(
            Step(id=1, step_index=1, name="s1", duration=2.0,
                 start_node=1, end_node=2)
        )
    return proj


class TestBuildDependencyMap:
    def test_no_deps(self):
        projects = [make_project("P1"), make_project("P2")]
        deps = build_dependency_map(projects)
        assert deps["P1"] == set()
        assert deps["P2"] == set()

    def test_with_deps(self):
        projects = [make_project("P1"), make_project("P2", deps="P1")]
        deps = build_dependency_map(projects)
        assert deps["P2"] == {"P1"}
        assert deps["P1"] == set()


class TestIsTopologicallyValid:
    def test_valid_order(self):
        projects = [make_project("P1"), make_project("P2", deps="P1")]
        assert is_topologically_valid(["P1", "P2"], projects) is True

    def test_invalid_order(self):
        projects = [make_project("P1"), make_project("P2", deps="P1")]
        assert is_topologically_valid(["P2", "P1"], projects) is False

    def test_no_deps_any_order(self):
        projects = [make_project("P1"), make_project("P2")]
        assert is_topologically_valid(["P2", "P1"], projects) is True


class TestInitializePopulation:
    def test_population_size(self):
        projects = [make_project("P1"), make_project("P2"), make_project("P3")]
        pop = initialize_population(projects, pop_size=20)
        assert len(pop) == 20

    def test_all_valid(self):
        projects = [make_project("P1"), make_project("P2", deps="P1")]
        pop = initialize_population(projects, pop_size=10)
        for ind in pop:
            assert is_topologically_valid(ind, projects) is True

    def test_with_seeds(self):
        projects = [make_project("P1"), make_project("P2"), make_project("P3")]
        seeds = [["P1", "P2", "P3"]]
        pop = initialize_population(projects, pop_size=10, seeds=seeds, seed_ratio=0.3)
        assert len(pop) == 10


class TestCrossoverAndMutation:
    def test_crossover_preserves_elements(self):
        parent1 = ["P1", "P2", "P3", "P4"]
        parent2 = ["P3", "P1", "P4", "P2"]
        child = order_crossover(parent1, parent2)
        assert sorted(child) == sorted(parent1)
        assert len(child) == len(parent1)

    def test_mutation_preserves_elements(self):
        projects = [make_project("P1"), make_project("P2"), make_project("P3")]
        individual = ["P1", "P2", "P3"]
        mutated = swap_mutate(individual, projects, mutation_rate=1.0)
        assert sorted(mutated) == sorted(individual)


class TestGAConfig:
    def test_defaults(self):
        config = GAConfig()
        assert config.pop_size == 80
        assert config.max_gens == 100
        assert config.crossover_rate == 0.8
        assert config.mutation_rate == 0.1
        assert config.elite_ratio == 0.1
        assert config.early_stop_gens == 40

    def test_custom(self):
        config = GAConfig(pop_size=50, max_gens=50, seed=42)
        assert config.pop_size == 50
        assert config.max_gens == 50
        assert config.seed == 42


class TestHeuristicSeeds:
    def test_generates_seeds(self):
        projects = [make_project("P1"), make_project("P2"), make_project("P3")]
        workers = [Worker(name="W1", trades={"QG-钳工"}, total_jobs=10)]
        trade_index = {"QG-钳工": [workers[0]]}
        seeds = generate_heuristic_seeds(projects, trade_index, n_seeds=2)
        assert len(seeds) >= 1
        for seed in seeds:
            assert len(seed) == 3
            assert is_topologically_valid(seed, projects)

    def test_no_trade_index(self):
        projects = [make_project("P1"), make_project("P2")]
        seeds = generate_heuristic_seeds(projects, trade_index=None)
        assert len(seeds) >= 1


class _InlineFuture:
    def __init__(self, fn, arg):
        self._result = fn(arg)

    def result(self, timeout=None):
        return self._result


class _InlineExecutor:
    """在当前进程执行任务，稳定覆盖并行分支的控制流。"""

    def __init__(self, max_workers=None):
        self.max_workers = max_workers

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def submit(self, fn, arg):
        return _InlineFuture(fn, arg)


def test_parallel_evaluation_still_runs_ga_evolution(monkeypatch):
    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", _InlineExecutor)
    monkeypatch.setattr(concurrent.futures, "as_completed", lambda futures: list(futures))

    projects = [make_project("P1"), make_project("P2")]
    calendar = WorkingCalendar(
        {
            "default": {
                day: [["08:00", "12:00"], ["14:00", "18:00"]]
                for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
            },
            "overtime_threshold": 4,
            "overrides": {},
        },
        base_date="2026-06-19",
    )
    progress = []
    config = GAConfig(
        pop_size=16,
        max_gens=2,
        seed=42,
        progress_callback=lambda gen, total, best, elapsed: progress.append(gen),
    )

    result, history, best = run_ga(
        projects,
        workers=[],
        trade_index={},
        mode="min_time",
        config=config,
        calendar=calendar,
    )

    assert result is not None
    assert best is not None
    assert len(history) == 2
    assert progress == [1, 2]


def test_parallel_generation_decodes_each_unique_solution_once(monkeypatch):
    """同一代16个重复方案只应提交一次解码，并把结果回填给全部个体。"""
    import engine_plan.ga as ga_module

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", _InlineExecutor)
    monkeypatch.setattr(
        concurrent.futures, "as_completed", lambda futures: list(futures)
    )
    original_eval = ga_module._eval_individual
    calls = {"count": 0}

    def counting_eval(args):
        calls["count"] += 1
        return original_eval(args)

    monkeypatch.setattr(ga_module, "_eval_individual", counting_eval)
    calendar = WorkingCalendar(
        {
            "default": {
                day: [["08:00", "12:00"], ["14:00", "18:00"]]
                for day in (
                    "Monday", "Tuesday", "Wednesday",
                    "Thursday", "Friday",
                )
            },
            "overtime_threshold": 4,
            "overrides": {},
        },
        base_date="2026-06-19",
    )

    run_ga(
        [make_project("P1")],
        workers=[],
        trade_index={},
        mode="min_time",
        config=GAConfig(pop_size=16, max_gens=2, seed=42),
        calendar=calendar,
    )

    # 第1代的16个重复方案只算1次；第2代相同方案直接命中跨代LRU。
    assert calls["count"] == 1


def test_real_process_pool_completes_generation():
    """Windows spawn 和 Linux fork 都应完成一次真实并行评估。"""
    projects = [make_project("P1"), make_project("P2")]
    calendar = WorkingCalendar(
        {
            "default": {
                day: [["08:00", "12:00"], ["14:00", "18:00"]]
                for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
            },
            "overtime_threshold": 4,
            "overrides": {},
        },
        base_date="2026-06-19",
    )
    config = GAConfig(pop_size=16, max_gens=1, seed=42)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result, history, best = run_ga(
            projects,
            workers=[],
            trade_index={},
            mode="min_time",
            config=config,
            calendar=calendar,
        )

    fallback_warnings = [
        item for item in caught
        if "Parallel GA evaluation failed" in str(item.message)
    ]
    assert fallback_warnings == []
    assert result is not None
    assert best is not None
    assert len(history) == 1


def test_parallel_executor_failure_falls_back_to_serial(monkeypatch):
    class BrokenExecutor:
        def __init__(self, max_workers=None):
            pass

        def __enter__(self):
            raise RuntimeError("worker startup failed")

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", BrokenExecutor)

    projects = [make_project("P1"), make_project("P2")]
    calendar = WorkingCalendar(
        {
            "default": {
                day: [["08:00", "12:00"], ["14:00", "18:00"]]
                for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
            },
            "overtime_threshold": 4,
            "overrides": {},
        },
        base_date="2026-06-19",
    )
    config = GAConfig(pop_size=16, max_gens=2, seed=42)

    with pytest.warns(RuntimeWarning, match="worker startup failed"):
        result, history, best = run_ga(
            projects,
            workers=[],
            trade_index={},
            mode="min_time",
            config=config,
            calendar=calendar,
        )

    assert result is not None
    assert best is not None
    assert len(history) == 2
