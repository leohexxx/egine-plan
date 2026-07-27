"""DAG依赖图 V4：构建、环检测、拓扑分层（保留V3逻辑）"""
from collections import defaultdict, deque
from engine_plan.models import Project, Step


def build_step_dag(steps: list[Step]) -> dict[int, list[int]]:
    """从工序列表构建邻接表: {节点号: [后继节点号]}"""
    adj: dict[int, list[int]] = defaultdict(list)
    all_nodes = set()
    for s in steps:
        all_nodes.add(s.start_node)
        all_nodes.add(s.end_node)
    for node in all_nodes:
        adj.setdefault(node, [])
    for s in steps:
        adj[s.start_node].append(s.end_node)
    return dict(adj)


def _step_key(proj_id: str, step_node: int) -> str:
    return f"{proj_id}::{step_node}"


def build_project_step_map(projects: list[Project]) -> dict[str, dict[int, Step]]:
    """构建 (proj_id → {节点号 → Step}) 映射"""
    result: dict[str, dict[int, Step]] = {}
    for proj in projects:
        node_to_step: dict[int, Step] = {}
        for s in proj.steps:
            node_to_step[s.end_node] = s
        result[proj.id] = node_to_step
    return result


def build_global_dag(projects: list[Project]) -> dict[str, list[str]]:
    """构建全局工序级DAG（合并项目内+跨项目依赖）

    优化: 用 end_node → [Step] 哈希索引替代嵌套循环，O(n²) → O(n)
    """
    proj_steps = build_project_step_map(projects)
    predecessors: dict[str, list[str]] = defaultdict(list)

    for proj in projects:
        # 构建项目内 end_node → [Step] 索引，找前驱（O(n)）
        # 前驱关系: A.end_node == B.start_node → A 是 B 的前驱
        end_node_index: dict[int, list[Step]] = defaultdict(list)
        for s in proj.steps:
            end_node_index[s.end_node].append(s)

        for s in proj.steps:
            my_key = _step_key(proj.id, s.end_node)
            # 项目内依赖: 找 end_node == s.start_node 的前驱
            for pred_step in end_node_index.get(s.start_node, []):
                if pred_step.end_node != s.end_node:
                    predecessors[my_key].append(_step_key(proj.id, pred_step.end_node))
            # 跨项目依赖
            if s.dep_proj and s.dep_step is not None and s.dep_proj != proj.id:
                dep_key = _step_key(s.dep_proj, s.dep_step)
                if s.dep_proj in proj_steps and s.dep_step in proj_steps[s.dep_proj]:
                    predecessors[my_key].append(dep_key)

    return dict(predecessors)


def detect_cycle(adj: dict[int, list[int]]) -> tuple[bool, list[int]]:
    """DFS检测有向图环"""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[int, int] = {v: WHITE for v in adj}
    parent: dict[int, int] = {}

    def dfs(u):
        color[u] = GRAY
        for v in adj.get(u, []):
            if color.get(v) == GRAY:
                path = [v, u]
                cur = u
                while cur != v and cur in parent:
                    cur = parent[cur]
                    path.append(cur)
                return path[::-1]
            if color.get(v) == WHITE:
                parent[v] = u
                result = dfs(v)
                if result:
                    return result
        color[u] = BLACK
        return None

    for v in adj:
        if color.get(v) == WHITE:
            result = dfs(v)
            if result:
                return True, result
    return False, []


def topological_layers(adj: dict[int, list[int]]) -> list[list[int]]:
    """按拓扑层级分组节点"""
    in_degree: dict[int, int] = defaultdict(int)
    for u in adj:
        in_degree.setdefault(u, 0)
        for v in adj[u]:
            in_degree[v] = in_degree.get(v, 0) + 1

    queue = deque([v for v, d in in_degree.items() if d == 0])
    layers = []
    while queue:
        layer = list(queue)
        layers.append(layer)
        next_queue = deque()
        for u in layer:
            for v in adj.get(u, []):
                in_degree[v] -= 1
                if in_degree[v] == 0:
                    next_queue.append(v)
        queue = next_queue
    return layers


def topological_order(adj: dict[int, list[int]]) -> list[int]:
    """节点拓扑排序"""
    order = []
    for layer in topological_layers(adj):
        order.extend(layer)
    return order


def get_predecessors(adj: dict[int, list[int]]) -> dict[int, list[int]]:
    """反向邻接表"""
    preds: dict[int, list[int]] = defaultdict(list)
    for u in adj:
        for v in adj[u]:
            preds[v].append(u)
    for v in adj:
        preds.setdefault(v, [])
    return dict(preds)


def critical_path_hours(project) -> float:
    """
    计算项目的关键路径长度（小时）。

    项目时间 = DAG 中最长串行链的 duration 之和。
    并行分支只取最长的那条，不重复计算。

    算法：拓扑排序 + DP 最长路径
      longest[node] = max( longest[predecessor] + step_duration )
    """
    # 构建邻接表 + 入度
    adj: dict[int, list[tuple[int, float]]] = defaultdict(list)  # u -> [(v, d)]
    incoming: dict[int, list[tuple[int, float]]] = defaultdict(list)
    in_degree: dict[int, int] = defaultdict(int)
    all_nodes: set[int] = set()

    for s in project.steps:
        u, v, d = s.start_node, s.end_node, s.duration
        adj[u].append((v, d))
        incoming[v].append((u, d))
        all_nodes.add(u)
        all_nodes.add(v)
        in_degree.setdefault(u, 0)
        in_degree[v] = in_degree.get(v, 0) + 1

    # BFS 拓扑排序
    from collections import deque
    queue = deque([n for n in all_nodes if in_degree.get(n, 0) == 0])
    topo = []
    while queue:
        u = queue.popleft()
        topo.append(u)
        for v, _ in adj.get(u, []):
            in_degree[v] -= 1
            if in_degree[v] == 0:
                queue.append(v)

    # DP 最长路径
    longest: dict[int, float] = {n: 0.0 for n in all_nodes}
    for v in topo:
        for u, d in incoming.get(v, []):
            cand = longest[u] + d
            if cand > longest[v]:
                longest[v] = cand

    return max(longest.values()) if longest else 0.0
