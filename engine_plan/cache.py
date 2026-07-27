"""
缓存模块 V4 — 复用历史计算结果（保留V3逻辑）

V6 优化: 补充类型注解和文档字符串。
"""
import json
import os
from pathlib import Path
from collections import defaultdict
from typing import Any


class InspectorCache:
    """点检级缓存管理器

    管理两类缓存:
      1. inspector/ — 点检员拓扑缓存（项目间依赖关系）
      2. history/  — 历史最优排列缓存（GA 种子来源）

    Attributes:
        cache_dir: 缓存根目录
        inspector_dir: 点检拓扑缓存目录
        history_dir: 历史排列缓存目录
    """

    def __init__(self, cache_dir: str = ".调度缓存"):
        self.cache_dir = Path(cache_dir)
        self.inspector_dir = self.cache_dir / "inspector"
        self.history_dir = self.cache_dir / "history"
        self.inspector_dir.mkdir(parents=True, exist_ok=True)
        self.history_dir.mkdir(parents=True, exist_ok=True)

    def save_inspector_dag(self, inspector: str, data: dict) -> None:
        """保存点检员 DAG 拓扑到 JSON 文件"""
        path = self.inspector_dir / f"{inspector}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_inspector_dag(self, inspector: str) -> dict | None:
        """加载点检员 DAG 拓扑，不存在返回 None"""
        path = self.inspector_dir / f"{inspector}.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def build_and_cache_inspector_topology(self, inspector: str, projects: list) -> dict:
        from engine_plan.ga import build_dependency_map
        from engine_plan.dag import build_global_dag

        proj_ids = sorted(p.id for p in projects)
        dep_map = build_dependency_map(projects)
        dep_map_serializable = {k: list(v) for k, v in dep_map.items()}

        data = {
            "inspector": inspector,
            "project_ids": proj_ids,
            "project_count": len(projects),
            "dep_map": dep_map_serializable,
            "total_steps": sum(len(p.steps) for p in projects),
        }
        self.save_inspector_dag(inspector, data)
        return data

    def save_best_arrangements(self, event_id: str, arrangements: list[list[str]],
                                makespan: float, mode: str, resource_info: dict) -> None:
        """保存历史最优排列到 JSON 文件"""
        path = self.history_dir / f"{event_id}.json"
        data = {
            "event_id": event_id,
            "mode": mode,
            "resource_limits": resource_info,
            "makespan": makespan,
            "arrangements": arrangements[:10],
            "project_ids": arrangements[0] if arrangements else [],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_best_arrangements(self, event_id: str) -> dict | None:
        """加载历史最优排列，不存在返回 None"""
        path = self.history_dir / f"{event_id}.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def find_similar_events(self, current_project_ids: list[str],
                             min_overlap_ratio: float = 0.5) -> list[dict]:
        """查找与当前项目集相似的历史事件（按重叠率降序排列）"""
        current_set = set(current_project_ids)
        if not current_set:
            return []

        matches = []
        for hist_file in self.history_dir.glob("*.json"):
            with open(hist_file, "r", encoding="utf-8") as f:
                hist = json.load(f)
            hist_set = set(hist.get("project_ids", []))
            overlap = len(current_set & hist_set)
            ratio = overlap / len(current_set) if current_set else 0
            if ratio >= min_overlap_ratio:
                matches.append({
                    "event_id": hist["event_id"],
                    "overlap_ratio": ratio,
                    "overlap_count": overlap,
                    "arrangements": hist.get("arrangements", []),
                    "makespan": hist.get("makespan"),
                    "mode": hist.get("mode"),
                })

        matches.sort(key=lambda x: x["overlap_ratio"], reverse=True)
        return matches

    def extract_seeds_from_history(self, current_project_ids: list[str],
                                    history: dict) -> list[list[str]]:
        """从历史排列中提取可作为 GA 种子的子排列"""
        current_set = set(current_project_ids)
        seeds = []

        for arrangement in history.get("arrangements", []):
            filtered = [pid for pid in arrangement if pid in current_set]
            if len(filtered) >= 2:
                seeds.append(filtered)

        return seeds
