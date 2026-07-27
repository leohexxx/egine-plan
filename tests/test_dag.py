"""
DAG 模块单元测试

验证:
  - build_step_dag: 邻接表构建
  - build_global_dag: 全局 DAG（含跨项目依赖）
  - detect_cycle: 环检测
  - topological_layers / topological_order: 拓扑排序
  - critical_path_hours: 关键路径计算
"""
import pytest
from engine_plan.models import Project, Step
from engine_plan.dag import (
    build_step_dag, build_global_dag, detect_cycle,
    topological_layers, topological_order, critical_path_hours,
)


def make_step(step_id, start, end, duration=1.0, name="step"):
    return Step(id=step_id, step_index=step_id, name=name,
                duration=duration, start_node=start, end_node=end)


class TestBuildStepDag:
    def test_linear_chain(self):
        """线性链: 1→2→3"""
        steps = [make_step(1, 1, 2), make_step(2, 2, 3), make_step(3, 3, 4)]
        adj = build_step_dag(steps)
        assert adj[1] == [2]
        assert adj[2] == [3]
        assert adj[3] == [4]
        assert adj[4] == []

    def test_parallel_branches(self):
        """并行分支: 1→2, 1→3, 2→4, 3→4"""
        steps = [
            make_step(1, 1, 2), make_step(2, 1, 3),
            make_step(3, 2, 4), make_step(4, 3, 4),
        ]
        adj = build_step_dag(steps)
        assert set(adj[1]) == {2, 3}
        assert adj[2] == [4]
        assert adj[3] == [4]
        assert adj[4] == []

    def test_empty(self):
        """空工序列表"""
        adj = build_step_dag([])
        assert adj == {}


class TestDetectCycle:
    def test_no_cycle(self):
        """无环"""
        adj = {1: [2], 2: [3], 3: []}
        has_cycle, path = detect_cycle(adj)
        assert has_cycle is False
        assert path == []

    def test_has_cycle(self):
        """有环: 1→2→3→1"""
        adj = {1: [2], 2: [3], 3: [1]}
        has_cycle, path = detect_cycle(adj)
        assert has_cycle is True
        assert len(path) >= 3


class TestTopologicalOrder:
    def test_linear(self):
        """线性 DAG 拓扑排序"""
        adj = {1: [2], 2: [3], 3: []}
        order = topological_order(adj)
        assert order.index(1) < order.index(2) < order.index(3)

    def test_parallel(self):
        """并行分支拓扑排序"""
        adj = {1: [2, 3], 2: [4], 3: [4], 4: []}
        order = topological_order(adj)
        assert order.index(1) < order.index(2)
        assert order.index(1) < order.index(3)
        assert order.index(2) < order.index(4)
        assert order.index(3) < order.index(4)


class TestCriticalPath:
    def test_linear(self):
        """线性链关键路径 = sum(durations)"""
        proj = Project(id="P1", name="test")
        proj.steps = [
            make_step(1, 1, 2, duration=3.0),
            make_step(2, 2, 3, duration=5.0),
            make_step(3, 3, 4, duration=2.0),
        ]
        assert critical_path_hours(proj) == 10.0

    def test_parallel(self):
        """并行分支取最长"""
        proj = Project(id="P1", name="test")
        proj.steps = [
            make_step(1, 1, 2, duration=3.0),   # 分支A: 1→2→4
            make_step(2, 2, 4, duration=2.0),   #   A总长 = 5
            make_step(3, 1, 3, duration=4.0),   # 分支B: 1→3→4
            make_step(4, 3, 4, duration=3.0),   #   B总长 = 7
        ]
        assert critical_path_hours(proj) == 7.0

    def test_single_step(self):
        """单工序"""
        proj = Project(id="P1", name="test")
        proj.steps = [make_step(1, 1, 2, duration=6.0)]
        assert critical_path_hours(proj) == 6.0

    def test_empty(self):
        """空项目"""
        proj = Project(id="P1", name="test")
        proj.steps = []
        assert critical_path_hours(proj) == 0.0


class TestBuildGlobalDag:
    def test_cross_project_dependency(self):
        """跨项目依赖"""
        proj1 = Project(id="P1", name="proj1")
        proj1.steps = [make_step(1, 1, 2, duration=3.0)]

        proj2 = Project(id="P2", name="proj2")
        proj2.steps = [
            Step(id=2, step_index=1, name="s2", duration=2.0,
                 start_node=1, end_node=2,
                 dep_proj="P1", dep_step=2),  # 依赖 P1 的节点 2
        ]

        dag = build_global_dag([proj1, proj2])
        p2_key = "P2::2"
        p1_key = "P1::2"
        assert p1_key in dag.get(p2_key, [])
