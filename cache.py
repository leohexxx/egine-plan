"""
缓存模块 V4 — 复用历史计算结果（保留V3逻辑）
"""
import json
import os
from pathlib import Path
from collections import defaultdict


class InspectorCache:
    """点检级缓存管理器"""

    def __init__(self, cache_dir: str = ".调度缓存"):
        self.cache_dir = Path(cache_dir)
        self.inspector_dir = self.cache_dir / "inspector"
        self.history_dir = self.cache_dir / "history"
        self.inspector_dir.mkdir(parents=True, exist_ok=True)
        self.history_dir.mkdir(parents=True, exist_ok=True)

    def save_inspector_dag(self, inspector: str, data: dict):
        path = self.inspector_dir / f"{inspector}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_inspector_dag(self, inspector: str) -> dict | None:
        path = self.inspector_dir / f"{inspector}.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def build_and_cache_inspector_topology(self, inspector: str, projects: list):
        from 调度引擎V5.ga import build_dependency_map
        from 调度引擎V5.dag import build_global_dag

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
                                makespan: float, mode: str, resource_info: dict):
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
        path = self.history_dir / f"{event_id}.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def find_similar_events(self, current_project_ids: list[str],
                             min_overlap_ratio: float = 0.5) -> list[dict]:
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
        current_set = set(current_project_ids)
        seeds = []

        for arrangement in history.get("arrangements", []):
            filtered = [pid for pid in arrangement if pid in current_set]
            if len(filtered) >= 2:
                seeds.append(filtered)

        return seeds
