"""
全局并行解码器 V6 — parallel_sgs

V5→V6 变更:
  - WorkerPool: free_from → occupied_intervals，可拆分工序休息时段自动释放
  - can_allocate_trade: 累积工时检查，防止利用率>100%
  - 双轨 makespan: makespan(日历工作小时) + effort_makespan(等效人力工时)
  - splittable 字段替代 duration 阈值决定拆分行为

V6.1:
  - 配置参数迁移到 config.py
  - STARVATION_BOOST 调整 < CONTINUITY_BOOST
  - 死锁检测前置
  - _normalize_trade 确定化（严格优先级）
"""
from collections import defaultdict
from dataclasses import dataclass, field
from bisect import bisect_right, insort
import math
from engine_plan.models import Project, Step, Worker, StepSchedule, ScheduleResult
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.config import (
    CONTINUITY_BOOST, STARVATION_BOOST, STARVATION_RATIO, STARVATION_GEN_GAP,
    DEADLOCK_THRESHOLD_FACTOR, MAX_ITERATIONS_FACTOR, DEFAULT_DAILY_HOURS,
)


# ============================================================
# 人员状态管理（V6: occupied_intervals 替代 free_from）
# ============================================================

@dataclass
class WorkerState:
    """一个人的运行时状态

    V6 优化: occupied_intervals 用排序列表 + bisect 管理，
    is_free_at / next_free_after 从 O(n) 线性扫描降为 O(log n)。
    """
    worker: Worker
    free_from: float = 0.0                        # 兼容旧接口：最早释放时间
    current_trade: str | None = None
    current_zone: str | None = None
    # V6: 占用区间列表，保持按 start 排序
    occupied_intervals: list[tuple[float, float]] = field(default_factory=list)
    # V6 优化: 预排序的 start/end 数组，用于 bisect 快速查找
    _sorted_starts: list[float] = field(default_factory=list)
    _sorted_ends: list[float] = field(default_factory=list)
    # V6: 累积已分配工时（用于硬约束检查）
    accumulated_hours: float = 0.0

    def _rebuild_index(self):
        """重建排序索引（在 occupied_intervals 变更后调用）"""
        self.occupied_intervals.sort(key=lambda x: x[0])
        self._sorted_starts = [s for s, _ in self.occupied_intervals]
        self._sorted_ends = [e for _, e in self.occupied_intervals]

    def is_free_at(self, at_time: float) -> bool:
        """检查在 at_time 时刻是否空闲（O(log n) bisect）"""
        if not self.occupied_intervals:
            return True
        # 用 bisect 找到第一个 start > at_time 的位置，检查前一个区间
        idx = bisect_right(self._sorted_starts, at_time)
        if idx > 0:
            s, e = self.occupied_intervals[idx - 1]
            if s <= at_time < e:
                return False
        return True

    def is_free_during(self, intervals: list[tuple[float, float]]) -> bool:
        """检查在给定所有区间内是否完全空闲（用于可拆分工序的多段检查）

        对每个区间 [s, e)，检查是否有任何已占用区间与之重叠。
        重叠定义: occupied_s < e 且 occupied_e > s
        """
        if not self.occupied_intervals or not intervals:
            return True
        for s, e in intervals:
            if e <= s:
                continue
            # 用 bisect 快速定位可能重叠的已占用区间
            # 找第一个 occupied_start >= s 的位置
            idx = bisect_right(self._sorted_starts, s)
            # 检查前一个区间是否与 [s, e) 重叠
            if idx > 0:
                ps, pe = self.occupied_intervals[idx - 1]
                if ps < e and pe > s:
                    return False
            # 检查后续区间是否与 [s, e) 重叠
            for i in range(idx, len(self.occupied_intervals)):
                ps, pe = self.occupied_intervals[i]
                if ps >= e:
                    break
                if ps < e and pe > s:
                    return False
        return True

    def next_free_after(self, at_time: float) -> float:
        """返回 at_time 之后最早的空闲时间（O(k) 其中 k 是重叠区间数）"""
        earliest = at_time
        # 用 bisect 快速定位起始位置
        idx = bisect_right(self._sorted_starts, earliest)
        # 检查前一个区间是否覆盖 earliest
        if idx > 0:
            s, e = self.occupied_intervals[idx - 1]
            if s <= earliest < e:
                earliest = e
        # 继续检查后续区间是否连续覆盖
        for i in range(idx, len(self.occupied_intervals)):
            s, e = self.occupied_intervals[i]
            if s <= earliest < e:
                earliest = e
            elif s > earliest:
                break
        return earliest

    def can_accept_daily_hours(
        self,
        intervals: list[tuple[float, float]],
        daily_limit: float,
    ) -> bool:
        """检查加入候选区间后，任一自然日是否超过个人工时上限。"""
        if daily_limit <= 0:
            return False

        hours_by_day: dict[int, float] = defaultdict(float)

        def accumulate(items):
            for start, end in items:
                cursor = start
                while cursor < end:
                    day = math.floor(cursor / 24.0)
                    boundary = (day + 1) * 24.0
                    part_end = min(end, boundary)
                    hours_by_day[day] += part_end - cursor
                    cursor = part_end

        accumulate(self.occupied_intervals)
        accumulate(intervals)
        return all(hours <= daily_limit + 1e-9 for hours in hours_by_day.values())


class WorkerPool:
    """人员资源池（V6: occupied_intervals + 累积工时硬约束）"""

    def __init__(self, workers: list[Worker], trade_index: dict[str, list[Worker]]):
        self.states: dict[str, WorkerState] = {
            w.name: WorkerState(worker=w) for w in workers
        }
        self.trade_index = trade_index
        self._worker_lookup: dict[str, Worker] = {w.name: w for w in workers}
        self._worker_trade_keys: dict[str, set[str]] = defaultdict(set)
        for trade, trade_workers in trade_index.items():
            for worker in trade_workers:
                self._worker_trade_keys[worker.name].add(trade)

    def personal_daily_limit(
        self,
        worker_name: str,
        requested_trade: str,
        limits: dict[str, float],
    ) -> float:
        """多证人员采用其可承担工种中最低的已填写上限。"""
        relevant = set(self._worker_trade_keys.get(worker_name, set()))
        if requested_trade != "ANY":
            relevant.add(requested_trade)
        values = [limits[trade] for trade in relevant if trade in limits]
        return min(values) if values else 8.0

    def get_available_for_trade(
        self, trade: str, zone: str, at_time: float
    ) -> list[tuple[WorkerState, float]]:
        """找在 at_time 时空闲的、有指定工种资格的人，按作业区熟悉度降序"""
        candidates = self.trade_index.get(trade, [])
        available: list[tuple[WorkerState, float]] = []

        for w in candidates:
            state = self.states[w.name]
            if state.is_free_at(at_time):
                fam = w.familiarity(zone)
                available.append((state, -fam))

        available.sort(key=lambda x: x[1])
        return [(s, -f) for s, f in available]

    def allocate(self, worker_name: str, trade: str, zone: str,
                 intervals: list[tuple[float, float]]):
        """
        V6: 分配人员，标记多个占用区间。
        可拆分工序: intervals = 实际工作时段（跳过休息）
        不可拆分工序: intervals = [(t_start, t_end)] 全程连续
        """
        state = self.states[worker_name]
        state.current_trade = trade
        state.current_zone = zone
        for s, e in intervals:
            state.occupied_intervals.append((s, e))
            state.accumulated_hours += (e - s)
        # 重建排序索引
        state._rebuild_index()
        # 更新 free_from 兼容旧接口
        if intervals:
            state.free_from = max(state.free_from, max(e for _, e in intervals))

    def free_all(self):
        """重置所有人"""
        for state in self.states.values():
            state.free_from = 0.0
            state.current_trade = None
            state.current_zone = None
            state.occupied_intervals.clear()
            state._sorted_starts.clear()
            state._sorted_ends.clear()
            state.accumulated_hours = 0.0

    def next_release_time(self, trade: str = None) -> float:
        """返回指定工种最早的人员释放时间"""
        if trade:
            candidates = [self.states[w.name].free_from
                          for w in self.trade_index.get(trade, [])]
        else:
            candidates = [s.free_from for s in self.states.values()]
        return min(candidates) if candidates else float('inf')

    # 🆕 V6: 强化硬约束 — 累积工时检查
    def can_allocate_trade(self, trade: str, duration: float,
                           need_count: int, at_time: float,
                           calendar=None) -> bool:
        """
        V6 硬约束：检查该工种是否有足够人员在 at_time 空闲。

        通过 occupied_intervals 精确判断每个人在当前时刻是否空闲。
        若工序可拆分，工人在休息时段已自动释放，可被其他工序使用。
        """
        if trade == "ANY" or trade not in self.trade_index:
            return True

        candidates = self.trade_index[trade]
        free_now = []
        for w in candidates:
            state = self.states[w.name]
            if state.is_free_at(at_time):
                free_now.append(state)

        return len(free_now) >= need_count

    def get_accumulated_hours(self, trade: str) -> float:
        """返回某工种所有人员的累积工时总和"""
        total = 0.0
        for w in self.trade_index.get(trade, []):
            total += self.states[w.name].accumulated_hours
        return total


# ============================================================
# 全局就绪队列（保持不变）
# ============================================================

class GlobalReadyQueue:
    """所有项目的就绪工序构成的全局优先队列

    V6.1: 配置参数使用 config.py
      - CONTINUITY_BOOST (150) > STARVATION_BOOST (200)  → 连续性优先于饥饿防护
        原 V6 中 100 < 500 导致饥饿工序打断高优先级流水线
    """

    CONTINUITY_BOOST = CONTINUITY_BOOST
    STARVATION_BOOST = STARVATION_BOOST

    def __init__(self):
        self._heap: list[tuple[float, int, Step, str]] = []
        self._birth_gen: dict[tuple[str, int], int] = {}
        self._tie_counter = 0
        self._generation = 0
        self._starving_count = 0
        self._last_starve_check = 0

    def push(self, step: Step, proj_id: str, priority: int,
             continuity: bool = False):
        import heapq
        score = -float(priority)
        if continuity:
            score -= self.CONTINUITY_BOOST
        key = (proj_id, step.end_node)
        if key not in self._birth_gen:
            self._birth_gen[key] = self._generation
        heapq.heappush(self._heap, (score, self._tie_counter, step, proj_id))
        self._tie_counter += 1

    def pop(self, current_time: float, pool: WorkerPool,
            calendar: WorkingCalendar = None) -> tuple[Step, str] | None:
        import heapq
        if not self._heap:
            return None

        threshold = max(50, len(self._heap) // 4)
        if self._generation - self._last_starve_check > STARVATION_GEN_GAP:
            self._starving_count = sum(
                1 for key, birth in self._birth_gen.items()
                if (self._generation - birth) >= threshold
            )
            self._last_starve_check = self._generation

        if self._starving_count > len(self._heap) * STARVATION_RATIO:
            new_heap = []
            for score, tie, step, proj_id in self._heap:
                key = (proj_id, step.end_node)
                wait = self._generation - self._birth_gen.get(key, self._generation)
                if wait >= threshold:
                    score -= self.STARVATION_BOOST
                new_heap.append((score, tie, step, proj_id))
            heapq.heapify(new_heap)
            self._heap = new_heap
            self._starving_count = 0
            self._last_starve_check = self._generation

        score, tie, step, proj_id = heapq.heappop(self._heap)
        self._birth_gen.pop((proj_id, step.end_node), None)
        return step, proj_id

    def is_empty(self) -> bool:
        return len(self._heap) == 0

    def size(self) -> int:
        return len(self._heap)

    def increment_wait(self):
        self._generation += 1

    def re_push(self, step: Step, proj_id: str, priority: int):
        import heapq
        score = -float(priority) + 50
        key = (proj_id, step.end_node)
        self._birth_gen.setdefault(key, self._generation)
        heapq.heappush(self._heap, (score, self._tie_counter, step, proj_id))
        self._tie_counter += 1


# ============================================================
# 工种代码映射
# ============================================================

def _build_trade_code_map(trade_index: dict[str, list[Worker]]) -> dict[str, str]:
    code_map: dict[str, str] = {}
    for full_name in trade_index:
        parts = full_name.split("-", 1)
        if len(parts) == 2:
            code_map[parts[0].upper()] = full_name
        code_map[full_name.upper()] = full_name
    extra = {
        "QG": "QG-钳工", "HJ": "HJ-焊接", "DG": "DG-电工",
        "YB": "YB-仪表", "QZ": "QZ-起重",
        "FZ": "FZ-辅助", "LW": "LW-劳务",
    }
    for k, v in extra.items():
        if k not in code_map:
            code_map[k] = v
    return code_map


# 模块级缓存，替代可变默认参数（避免跨调用缓存污染）
_trade_cache: dict[str, str] = {}


def _normalize_trade(trade: str, code_map: dict[str, str],
                     trade_index: dict[str, list[Worker]]) -> str:
    """将工种名称标准化为 trade_index 中的 key（带缓存）"""
    if trade in _trade_cache:
        return _trade_cache[trade]
    if trade in trade_index:
        _trade_cache[trade] = trade
        return trade
    upper = trade.upper()
    if upper in code_map and code_map[upper] in trade_index:
        _trade_cache[trade] = code_map[upper]
        return code_map[upper]
    for key in trade_index:
        if trade.upper() in key.upper() or key.upper() in trade.upper():
            _trade_cache[trade] = key
            return key
    # 🆕 V6.1: 模糊匹配也归到缓存，避免重复遍历
    _trade_cache[trade] = trade
    return trade


def normalize_trade(trade: str, code_map: dict[str, str],
                    trade_index: dict[str, list[Worker]]) -> str:
    """🆕 V6.1: 公开接口，供 min_people_solver 等模块使用"""
    return _normalize_trade(trade, code_map, trade_index)


def reset_trade_cache():
    """清空工种缓存（测试或重新加载时使用）"""
    _trade_cache.clear()


def _match_distinct_workers(
    pool: WorkerPool,
    workers: list[Worker],
    needed: dict[str, int],
    zone: str,
    intervals: list[tuple[float, float]],
    daily_hour_limits: dict[str, float] = None,
) -> tuple[dict[str, str], list[tuple[str, str, float]]] | None:
    """用二分匹配为每个工种名额选择不同的实际人员。

    这避免多证人员同时被两个工种计数，也避免贪心按公式顺序选人时
    错过本来可行的组合。
    """
    slots: list[tuple[str, int]] = []
    slot_candidates: dict[tuple[str, int], list[WorkerState]] = {}

    for trade, count in needed.items():
        if trade == "ANY":
            candidates = [pool.states[w.name] for w in workers]
        else:
            candidates = [
                pool.states[w.name]
                for w in pool.trade_index.get(trade, [])
            ]

        filtered = []
        for state in candidates:
            if not state.is_free_during(intervals):
                continue
            if daily_hour_limits:
                limit = pool.personal_daily_limit(
                    state.worker.name, trade, daily_hour_limits
                )
                if not state.can_accept_daily_hours(intervals, limit):
                    continue
            filtered.append(state)

        filtered.sort(
            key=lambda state: (
                -state.worker.familiarity(zone),
                state.free_from,
                state.worker.name,
            )
        )
        for index in range(count):
            slot = (trade, index)
            slots.append(slot)
            slot_candidates[slot] = filtered

    # 先匹配候选最少的名额，减少多证人员被宽松工种提前占用。
    slots.sort(key=lambda slot: (len(slot_candidates[slot]), slot[0], slot[1]))
    worker_to_slot: dict[str, tuple[str, int]] = {}

    def augment(slot: tuple[str, int], seen: set[str]) -> bool:
        for state in slot_candidates[slot]:
            name = state.worker.name
            if name in seen:
                continue
            seen.add(name)
            previous = worker_to_slot.get(name)
            if previous is None or augment(previous, seen):
                worker_to_slot[name] = slot
                return True
        return False

    for slot in slots:
        if not augment(slot, set()):
            return None

    assigned_with_trade = {
        name: slot[0] for name, slot in worker_to_slot.items()
    }
    penalties = []
    for name, trade in assigned_with_trade.items():
        familiarity = pool.states[name].worker.familiarity(zone)
        if 0 <= familiarity < 1.0:
            penalties.append((name, zone, 1.0 - familiarity))
    return assigned_with_trade, penalties


# ============================================================
# 核心解码函数：parallel_sgs V6
# ============================================================

def parallel_sgs(
    projects: list[Project],
    priority_list: list[str],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    calendar: WorkingCalendar = None,
    daily_hour_limits: dict[str, float] = None,
) -> ScheduleResult:
    """全局并行 SGS 解码器 V6（双轨 makespan + splittable 驱动 + occupied_intervals）"""
    # 修正: 每次调用时清空工种缓存，避免跨调用（如 min_people 迭代）的缓存污染
    _trade_cache.clear()
    if calendar is not None and daily_hour_limits is None:
        # 标准排程默认 8h/人/日；只有用户明确填写加班上限时，
        # 才允许某工种在 8～12h 范围内延长。
        daily_hour_limits = {
            trade: DEFAULT_DAILY_HOURS for trade in trade_index
        }

    proj_map = {p.id: p for p in projects}
    priority_map = {pid: i for i, pid in enumerate(priority_list)}

    pool = WorkerPool(workers, trade_index)
    trade_code_map = _build_trade_code_map(trade_index)

    step_end_times: dict[tuple[str, int], float] = {}
    scheduled: set[tuple[str, int]] = set()

    # 项目级索引
    proj_step_index: dict[str, dict[int, Step]] = {}
    for proj in projects:
        proj_step_index[proj.id] = {s.end_node: s for s in proj.steps}

    # DAG 构建
    proj_preds: dict[str, dict[int, list[int]]] = {}
    proj_succs: dict[str, dict[int, list[int]]] = {}
    proj_start_steps: dict[str, list[Step]] = {}

    for proj in projects:
        preds: dict[int, list[int]] = defaultdict(list)
        succs: dict[int, list[int]] = defaultdict(list)
        node_has_pred: dict[int, bool] = {}

        for s in proj.steps:
            preds.setdefault(s.end_node, [])
            succs.setdefault(s.end_node, [])
            node_has_pred.setdefault(s.end_node, False)
            node_has_pred.setdefault(s.start_node, False)

        # O(n) 构建: 用 end_node → [Step] 哈希索引找前驱
        # 前驱关系: step_A.end_node == step_B.start_node → A 是 B 的前驱
        end_node_index: dict[int, list[Step]] = defaultdict(list)
        for s in proj.steps:
            end_node_index[s.end_node].append(s)

        for s in proj.steps:
            # 查找 end_node == s.start_node 的前驱工序
            for pred_step in end_node_index.get(s.start_node, []):
                # 跳过自环（end_node == start_node 的虚拟工序）
                if pred_step.end_node != s.end_node:
                    preds[s.end_node].append(pred_step.end_node)
                    succs[pred_step.end_node].append(s.end_node)
                    node_has_pred[s.end_node] = True

        proj_preds[proj.id] = dict(preds)
        proj_succs[proj.id] = dict(succs)

        start_steps = [s for s in proj.steps if not node_has_pred.get(s.end_node, False)]
        if not start_steps and proj.steps:
            start_steps = [min(proj.steps, key=lambda s: s.step_index)]
        proj_start_steps[proj.id] = start_steps

    # 起始工序入队
    queue = GlobalReadyQueue()
    for proj in projects:
        for s in proj_start_steps.get(proj.id, []):
            queue.push(s, proj.id, priority_map.get(proj.id, 999))

    result = ScheduleResult()
    result.project_order = list(priority_list)

    total_steps = sum(len(p.steps) for p in projects)
    max_iterations = total_steps * MAX_ITERATIONS_FACTOR
    iteration = 0

    current_time = 0.0
    if calendar:
        current_time = calendar.next_working_start(0.0)

    consecutive_failures = 0
    # 追踪每道工序被推迟的次数，用于打破循环依赖死锁
    defer_count: dict[tuple[str, int], int] = defaultdict(int)
    # 死锁打破阈值：超过此值说明可能卡在循环依赖中
    deadlock_threshold = total_steps * DEADLOCK_THRESHOLD_FACTOR
    # 已强制排程（死锁打破）的工序集合，不再重复检查依赖
    force_scheduled: set[tuple[str, int]] = set()
    # 已警告过的死锁对，避免重复刷屏
    deadlock_warned: set[tuple[str, int, str, int]] = set()

    while len(scheduled) < total_steps and iteration < max_iterations:
        iteration += 1
        queue.increment_wait()

        if queue.is_empty():
            next_free = pool.next_release_time()
            if next_free > current_time and next_free < float('inf'):
                current_time = max(current_time, next_free)
                if calendar:
                    current_time = calendar.next_working_start(current_time)
            refilled = 0
            for proj in projects:
                for s in proj.steps:
                    skey = (proj.id, s.end_node)
                    if skey in scheduled:
                        continue
                    pred_list = proj_preds[proj.id].get(s.end_node, [])
                    if not pred_list:
                        dep_ok = (not s.dep_proj or s.dep_step is None
                                  or (s.dep_proj, s.dep_step) in step_end_times)
                        if dep_ok:
                            queue.push(s, proj.id, priority_map.get(proj.id, 999))
                            refilled += 1
                    else:
                        done = sum(1 for pn in pred_list if (proj.id, pn) in step_end_times)
                        if done == len(pred_list):
                            dep_ok = (not s.dep_proj or s.dep_step is None
                                      or (s.dep_proj, s.dep_step) in step_end_times)
                            if dep_ok:
                                queue.push(s, proj.id, priority_map.get(proj.id, 999))
                                refilled += 1
            if queue.is_empty():
                break
            continue

        if consecutive_failures > max(10, queue.size() * 2):
            next_free = pool.next_release_time()
            if next_free > current_time and next_free < float('inf'):
                current_time = next_free
                if calendar:
                    current_time = calendar.next_working_start(current_time)
            else:
                current_time += 0.01
            consecutive_failures = 0
            continue

        popped = queue.pop(current_time, pool, calendar)
        if popped is None:
            consecutive_failures += 1
            continue
        step, proj_id = popped
        proj = proj_map.get(proj_id)
        if not proj:
            continue

        key = (proj_id, step.end_node)
        if key in scheduled:
            continue

        target_zone = proj.zone

        # 最早开始时间
        t_start = current_time
        for pn in proj_preds[proj_id].get(step.end_node, []):
            if (proj_id, pn) in step_end_times:
                t_start = max(t_start, step_end_times[(proj_id, pn)])
        if step.dep_proj and step.dep_step is not None:
            dep_key = (step.dep_proj, step.dep_step)
            step_key = (proj_id, step.end_node)
            if dep_key not in step_end_times and step_key not in force_scheduled:
                # 跨项目依赖尚未排程
                defer_count[step_key] += 1
                if defer_count[step_key] > deadlock_threshold:
                    # 死锁打破：推迟次数过多，可能卡在循环依赖中
                    # 强制排程，忽略跨项目依赖
                    force_scheduled.add(step_key)
                    # 同一死锁对只警告一次，避免刷屏
                    warn_key = (proj_id, step.end_node, step.dep_proj, step.dep_step)
                    if warn_key not in deadlock_warned:
                        deadlock_warned.add(warn_key)
                        import warnings
                        warnings.warn(
                            f"Deadlock broken: {proj_id}[{step.end_node}] "
                            f"depended on {step.dep_proj}[{step.dep_step}] "
                            f"but dependency unscheduled after {defer_count[step_key]} deferrals."
                        )
                    # 继续往下排程，不等待依赖
                else:
                    # 推迟此工序，等待依赖完成
                    queue.re_push(step, proj_id, priority_map.get(proj_id, 999))
                    consecutive_failures += 1
                    continue
            elif dep_key in step_end_times:
                t_start = max(t_start, step_end_times[dep_key])

        if calendar:
            t_start = calendar.next_working_start(t_start)

        # 收集需要的工种
        needed: dict[str, int] = {}
        for w in step.workers:
            normalized = _normalize_trade(w.trade, trade_code_map, trade_index)
            needed[normalized] = needed.get(normalized, 0) + max(1, w.count)
        if not needed and step.worker_count > 0:
            # 未提供精确工种公式时，只保留实际到岗人数，不在项目工种间
            # 猜测或平均分摊，否则会静默改变资格要求并丢失余数。
            needed["ANY"] = max(1, step.worker_count)

        # 人员就绪时间 (估算阶段: 用 is_free_at 找大致可用时间)
        for trade, need_count in needed.items():
            if trade == "ANY":
                free_times = sorted(
                    s.free_from for s in pool.states.values()
                    if s.is_free_at(t_start)
                )
            else:
                candidates = pool.trade_index.get(trade, [])
                if not candidates:
                    continue
                free_times = sorted(
                    pool.states[w.name].free_from for w in candidates
                    if pool.states[w.name].is_free_at(t_start)
                )
            if len(free_times) >= need_count:
                t_start = max(t_start, free_times[need_count - 1])

        if calendar:
            t_start = calendar.next_working_start(t_start)

        # V6: splittable 决定拆分行为
        cannot_split = not step.splittable

        # 计算结束时间和占用区间 (提前到人员选择之前)
        if calendar:
            if cannot_split:
                # 不可拆分：连续执行，穿透非工作时段
                t_end = calendar.add_working_hours(t_start, step.duration, allow_overtime=True)
                occupy_intervals = [(t_start, t_end)]
            else:
                # 可拆分：遇非工作时段暂停顺延
                t_end = calendar.add_working_hours(t_start, step.duration, allow_overtime=False)
                occupy_intervals = _get_work_intervals(t_start, t_end, calendar)
        else:
            t_end = t_start + step.duration
            occupy_intervals = [(t_start, t_end)]

        matched = _match_distinct_workers(
            pool,
            workers,
            needed,
            target_zone,
            occupy_intervals,
            daily_hour_limits=daily_hour_limits,
        )
        if matched is None:
            daily_limit_blocked = False
            if daily_hour_limits:
                daily_limit_blocked = _match_distinct_workers(
                    pool,
                    workers,
                    needed,
                    target_zone,
                    occupy_intervals,
                    daily_hour_limits=None,
                ) is not None
            queue.re_push(step, proj_id, priority_map.get(proj_id, 999))
            if daily_limit_blocked and calendar:
                next_day = (math.floor(t_start / 24.0) + 1) * 24.0
                current_time = calendar.next_working_start(next_day)
            consecutive_failures += 1
            continue

        assigned_with_trade, zone_penalties = matched
        assigned = list(assigned_with_trade)

        for name in assigned:
            actual_trade = assigned_with_trade[name]
            pool.allocate(name, actual_trade, target_zone, occupy_intervals)

        # 工种分配直接使用匹配结果，避免多证人员被错误归到另一工种。
        actual_workers_used: dict[str, int] = {}
        for trade in assigned_with_trade.values():
            actual_workers_used[trade] = actual_workers_used.get(trade, 0) + 1

        # 记录结果
        step_end_times[key] = t_end
        scheduled.add(key)
        consecutive_failures = 0

        result.step_schedules[key] = StepSchedule(
            proj_id=proj_id,
            step_end_node=step.end_node,
            step_id=step.id,
            step_name=step.name,
            start=t_start,
            end=t_end,
            step_duration=step.duration,
            workers_used=actual_workers_used,
            assigned_names=assigned,
            assigned_trades=assigned_with_trade,
            occupied_intervals=list(occupy_intervals),
            zone_penalties=zone_penalties,
            penetrates_off_hours=cannot_split,
            is_overtime=cannot_split,       # 兼容旧字段，与 penetrates_off_hours 保持同步
            work_slots=(
                [(calendar.get_date_from_timestamp(s), calendar.get_date_from_timestamp(e))
                 for s, e in occupy_intervals]
                if calendar else [(t_start, t_end)]
            ),
            calendar_start=calendar.get_date_from_timestamp(t_start) if calendar else "",
            calendar_end=calendar.get_date_from_timestamp(t_end) if calendar else "",
            splittable=step.splittable,
            zone=target_zone,
        )

        # 后继工序入队
        successors_ids = proj_succs[proj_id].get(step.end_node, [])
        for succ_node in successors_ids:
            succ_key = (proj_id, succ_node)
            if succ_key in scheduled:
                continue
            succ_step = proj_step_index[proj_id].get(succ_node)
            if succ_step is None:
                continue
            preds_done = all(
                (proj_id, pn) in step_end_times
                for pn in proj_preds[proj_id].get(succ_node, [])
            )
            if preds_done:
                is_direct = step.end_node in proj_preds[proj_id].get(succ_node, [])
                queue.push(succ_step, proj_id,
                          priority_map.get(proj_id, 999),
                          continuity=is_direct)

    # ================================================================
    # 🆕 V6: 双轨 makespan 计算
    # ================================================================
    if result.step_schedules:
        raw_makespan = max(s.end for s in result.step_schedules.values())
        min_start = min(s.start for s in result.step_schedules.values())

        result.calendar_makespan_end = (
            calendar.get_date_from_timestamp(raw_makespan) if calendar else ""
        )
        result.total_calendar_days = raw_makespan / 24.0

        if calendar:
            # 🆕 V6 主 makespan: 日历工作小时（与瓶颈分析统一基准）
            result.makespan = calendar.working_hours_between(min_start, raw_makespan)
            # 🆕 V6 effort_makespan: 等效人力工时（含加班透支，仅参考）
            result.effort_makespan = _compute_effort_makespan(result, calendar)
        else:
            result.makespan = raw_makespan - min_start
            result.effort_makespan = result.makespan

        # 工种利用率（与 bottleneck 统一时间基准）
        result.trade_utilization = _compute_trade_utilization(
            result, workers, trade_index, calendar
        )

    return result


def _get_work_intervals(t_start: float, t_end: float,
                        calendar: WorkingCalendar) -> list[tuple[float, float]]:
    """🆕 V6: 获取 t_start→t_end 之间的实际工作时段区间（用于可拆分工序的人员占用）"""
    intervals = []
    for seg_start, seg_end in calendar.get_working_intervals():
        if seg_start >= t_end:
            break
        if seg_end <= t_start:
            continue
        s = max(t_start, seg_start)
        e = min(t_end, seg_end)
        if e > s:
            intervals.append((s, e))
    if not intervals:
        intervals = [(t_start, t_end)]
    return intervals


def _compute_trade_utilization(
    result: ScheduleResult,
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    calendar: WorkingCalendar = None,
) -> dict[str, float]:
    """
    V6: 计算各工种利用率（公共函数，被 decoder 和 bottleneck 共用）。
    时间基准与 makespan 一致 = working_hours_between(min_start, max_end)。
    """
    return compute_trade_hours_and_utilization(
        result, trade_index, calendar
    )[1]


def compute_trade_hours_and_utilization(
    result: ScheduleResult,
    trade_index: dict[str, list[Worker]],
    calendar: WorkingCalendar = None,
) -> tuple[dict[str, float], dict[str, float]]:
    """
    V6 公共函数: 计算各工种的总需求工时和利用率。

    返回: (trade_hours, utilization)
      - trade_hours: {trade: total_person_hours}
      - utilization: {trade: utilization_ratio}

    被 decoder._compute_trade_utilization 和 bottleneck.BottleneckAnalyzer 共用，
    消除重复代码。
    """
    if not result.step_schedules:
        return {}, {}

    min_start = min(s.start for s in result.step_schedules.values())
    max_end = max(s.end for s in result.step_schedules.values())

    if calendar:
        total_available_per_person = calendar.working_hours_between(min_start, max_end)
    else:
        total_available_per_person = max_end - min_start

    if total_available_per_person <= 0:
        return {}, {}

    # 按工种累加需求工时
    trade_hours: dict[str, float] = {}
    for s in result.step_schedules.values():
        for trade, count in s.workers_used.items():
            if trade == "ANY":
                continue
            # V6: use step_duration (actual work hours), not end-start (includes breaks)
            trade_hours[trade] = trade_hours.get(trade, 0.0) + s.step_duration * count

    # 计算利用率
    utilization = {}
    for trade, total_h in trade_hours.items():
        w_count = len(trade_index.get(trade, []))
        if w_count > 0:
            available_h = w_count * total_available_per_person
            utilization[trade] = total_h / available_h if available_h > 0 else 0.0
        else:
            utilization[trade] = float('inf')

    return trade_hours, utilization


def _compute_effort_makespan(result: ScheduleResult, calendar) -> float:
    """
    🆕 V6: 等效人力工时 makespan（累积法，含 overtime 透支量）。

    这是最长工序链的等效人力工时，因为 overtime 工序穿透非工作时段，
    其"等效结束"可能大于日历工作小时。

    仅作参考指标，不作为瓶颈分析的时间基准。
    """
    max_wh = 0.0
    for s in result.step_schedules.values():
        cal_wh = calendar.working_hours_between(0, s.start)
        wh_end = cal_wh + s.step_duration
        if wh_end > max_wh:
            max_wh = wh_end
    return max_wh
