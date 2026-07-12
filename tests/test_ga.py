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
from 调度引擎V6.models import Project, Step, Worker
from 调度引擎V6.ga import (
    build_dependency_map, is_topologically_valid,
    _make_random_individual, initialize_population,
    order_crossover, swap_mutate, GAConfig,
    generate_heuristic_seeds,
)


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
