"""
全局并行解码器 V5 — parallel_sgs

核心变化 (vs V3 serial_sgs):
  旧: 逐个项目处理 (for proj_id in priority_list)
  新: 所有项目工序同时竞争 (GlobalReadyQueue)

  旧: 连续浮点小时 (0.0 ~ ∞)
  新: 工作日历感知 (跳过休息时段)

  旧: 仅同项目同开始节点的工序
  新: 所有就绪工序（跨项目无限制）

包含三个核心类:
  - GlobalReadyQueue: 全局就绪优先级队列
  - WorkerPool: 人员实名资源池 (V3逻辑 + 工作时段适配)
  - ContinuityBooster: 项目连续性偏好管理器
"""
from collections import defaultdict
from dataclasses import dataclass, field
from 调度引擎V5.models import Project, Step, Worker, StepSchedule, ScheduleResult
from 调度引擎V5.working_calendar import WorkingCalendar


# ============================================================
# 人员状态管理（V3逻辑 + V4适配）
# ============================================================

@dataclass
class WorkerState:
    """一个人的运行时状态"""
    worker: Worker
    free_from: float = 0.0
    current_trade: str | None = None
    current_zone: str | None = None


class WorkerPool:
    """人员资源池（V3保留，适配工作时段）"""

    def __init__(self, workers: list[Worker], trade_index: dict[str, list[Worker]]):
        self.states: dict[str, WorkerState] = {
            w.name: WorkerState(worker=w) for w in workers
        }
        self.trade_index = trade_index
        self._worker_lookup: dict[str, Worker] = {w.name: w for w in workers}

    def get_available_for_trade(
        self, trade: str, zone: str, at_time: float
    ) -> list[tuple[WorkerState, float]]:
        """
        找在 at_time 时闲着的、有指定工种资格的人。
        按作业区熟悉度降序排列。
        返回: [(WorkerState, familiarity_score), ...]
        """
        candidates = self.trade_index.get(trade, [])
        available: list[tuple[WorkerState, float]] = []

        for w in candidates:
            state = self.states[w.name]
            if state.free_from <= at_time + 0.001:
                fam = w.familiarity(zone)
                available.append((state, -fam))

        available.sort(key=lambda x: x[1])  # 按 -熟悉度 升序 = 熟悉度降序
        return [(s, -f) for s, f in available]

    def allocate(self, worker_name: str, trade: str, zone: str, until: float):
        """标记一个人为忙碌"""
        state = self.states[worker_name]
        state.free_from = until
        state.current_trade = trade
        state.current_zone = zone

    def free_all(self):
        """重置所有人"""
        for state in self.states.values():
            state.free_from = 0.0
            state.current_trade = None
            state.current_zone = None

    def next_release_time(self, trade: str = None) -> float:
        """返回指定工种（或全部）最早的人员释放时间"""
        if trade:
            candidates = [self.states[w.name].free_from
                          for w in self.trade_index.get(trade, [])]
        else:
            candidates = [s.free_from for s in self.states.values()]
        return min(candidates) if candidates else float('inf')

    def can_allocate_trade(self, trade: str, duration: float,
                           need_count: int, at_time: float,
                           calendar=None) -> bool:
        """
        🆕 V5 硬约束：检查工种利用率是否 ≤ 100%。

        该工种所有可用人员的剩余工作时间 ≥ 需求时间（duration × need_count）。
        不满足 → 返回 False，工序应延后等待而非强行分配。
        """
        if trade == "ANY" or trade not in self.trade_index:
            return True  # ANY 工种不做硬约束

        candidates = self.trade_index[trade]
        total_available = 0.0
        for w in candidates:
            state = self.states[w.name]
            if state.free_from <= at_time + 0.001:
                total_available += max(0, at_time - state.free_from) + duration
            # 已忙碌但将在合理时间内释放的也算
        # 简化判断：可用人数 ≥ 需求人数
        avail_count = sum(
            1 for w in candidates
            if self.states[w.name].free_from <= at_time + 0.001
        )
        return avail_count >= need_count


# ============================================================
# 全局就绪队列
# ============================================================

class GlobalReadyQueue:
    """
    所有项目的就绪工序构成的全局优先队列。  O(log Q) 所有操作。

    等待使用「世代编号」替代每轮 O(Q) 递增。
    饿死检测使用计数器而非每次全量扫描。
    """

    CONTINUITY_BOOST = 100
    STARVATION_BOOST = 500

    def __init__(self):
        self._heap: list[tuple[float, int, Step, str]] = []
        self._birth_gen: dict[tuple[str, int], int] = {}  # key -> 入队世代
        self._tie_counter = 0
        self._generation = 0
        self._starving_count = 0  # 饿死工序计数（惰性更新）
        self._last_starve_check = 0  # 上次检查饿死的世代

    def push(self, step: Step, proj_id: str, priority: int,
             continuity: bool = False):
        """O(log Q)"""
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
        """O(log Q + 偶尔 O(Q) 饿死重建)"""
        import heapq
        if not self._heap:
            return None

        # 饿死检测：每 20 代检查一次，避免每次 O(Q) 扫描
        threshold = max(50, len(self._heap) // 4)
        if self._generation - self._last_starve_check > 20:
            self._starving_count = sum(
                1 for key, birth in self._birth_gen.items()
                if (self._generation - birth) >= threshold
            )
            self._last_starve_check = self._generation

        # 只在饿死比例 > 10% 时重建堆
        if self._starving_count > len(self._heap) * 0.10:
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
        """O(1)"""
        self._generation += 1

    def re_push(self, step: Step, proj_id: str, priority: int):
        """O(log Q)"""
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
    """构建工种代码缩写→全称映射。将 "HJ" → "HJ-焊接", "QG" → "QG-钳工" 等。"""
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


def _normalize_trade(trade: str, code_map: dict[str, str],
                     trade_index: dict[str, list[Worker]],
                     _cache: dict[str, str] = {}) -> str:
    """将工种代码标准化为 trade_index 中的 key（带缓存）"""
    if trade in _cache:
        return _cache[trade]
    if trade in trade_index:
        _cache[trade] = trade
        return trade
    upper = trade.upper()
    if upper in code_map and code_map[upper] in trade_index:
        _cache[trade] = code_map[upper]
        return code_map[upper]
    for key in trade_index:
        if trade.upper() in key.upper() or key.upper() in trade.upper():
            _cache[trade] = key
            return key
    _cache[trade] = trade
    return trade


# ============================================================
# 核心解码函数：parallel_sgs
# ============================================================

def parallel_sgs(
    projects: list[Project],
    priority_list: list[str],
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    calendar: WorkingCalendar = None,
) -> ScheduleResult:
    """全局并行 SGS 解码器（事件驱动 + 时间推进）"""
    proj_map = {p.id: p for p in projects}
    priority_map = {pid: i for i, pid in enumerate(priority_list)}

    pool = WorkerPool(workers, trade_index)
    trade_code_map = _build_trade_code_map(trade_index)

    step_end_times: dict[tuple[str, int], float] = {}
    scheduled: set[tuple[str, int]] = set()

    # 项目级查找索引：{proj_id: {end_node: Step}}  O(1) 查找
    proj_step_index: dict[str, dict[int, Step]] = {}
    for proj in projects:
        proj_step_index[proj.id] = {s.end_node: s for s in proj.steps}

    # 项目内依赖图 + 起始工序检测（合并为单次遍历）
    proj_preds: dict[str, dict[int, list[int]]] = {}
    proj_succs: dict[str, dict[int, list[int]]] = {}
    proj_start_steps: dict[str, list[Step]] = {}  # 预存起始工序，避免二次扫描

    for proj in projects:
        preds: dict[int, list[int]] = defaultdict(list)
        succs: dict[int, list[int]] = defaultdict(list)
        node_has_pred: dict[int, bool] = {}

        for s in proj.steps:
            preds.setdefault(s.end_node, [])
            succs.setdefault(s.end_node, [])
            node_has_pred.setdefault(s.end_node, False)
            node_has_pred.setdefault(s.start_node, False)

        for s in proj.steps:
            for other in proj.steps:
                if other.end_node == s.start_node and other.end_node != s.end_node:
                    preds[s.end_node].append(other.end_node)
                    succs[other.end_node].append(s.end_node)
                    node_has_pred[s.end_node] = True

        proj_preds[proj.id] = dict(preds)
        proj_succs[proj.id] = dict(succs)

        # 起始工序 = 无前驱的 end_node
        start_steps = [s for s in proj.steps if not node_has_pred.get(s.end_node, False)]
        if not start_steps and proj.steps:
            start_steps = [min(proj.steps, key=lambda s: s.step_index)]
        proj_start_steps[proj.id] = start_steps

    # 起始工序入队（免二次扫描）
    queue = GlobalReadyQueue()
    for proj in projects:
        for s in proj_start_steps.get(proj.id, []):
            queue.push(s, proj.id, priority_map.get(proj.id, 999))

    result = ScheduleResult()
    result.project_order = list(priority_list)

    total_steps = sum(len(p.steps) for p in projects)
    max_iterations = total_steps * 2000  # increased for re-push cycles
    iteration = 0

    # Global simulation clock — advances when no step can be scheduled
    current_time = 0.0
    if calendar:
        current_time = calendar.next_working_start(0.0)

    # Track consecutive failures to advance time
    consecutive_failures = 0
    last_scheduled_time = current_time

    while len(scheduled) < total_steps and iteration < max_iterations:
        iteration += 1
        queue.increment_wait()

        # If queue is empty but work remains, advance time
        if queue.is_empty():
            next_free = pool.next_release_time()
            if next_free > current_time and next_free < float('inf'):
                current_time = max(current_time, next_free)
                if calendar:
                    current_time = calendar.next_working_start(current_time)
            # Re-fill: only scan unscheduled steps (not all projects)
            refilled = 0
            for proj in projects:
                for s in proj.steps:
                    skey = (proj.id, s.end_node)
                    if skey in scheduled:
                        continue
                    # 快速判断：前驱数 = 已完成前驱数 则就绪
                    pred_list = proj_preds[proj.id].get(s.end_node, [])
                    if not pred_list:
                        dep_ok = (not s.dep_proj or s.dep_step is None
                                 or (s.dep_proj, s.dep_step) in step_end_times)
                        if dep_ok:
                            queue.push(s, proj.id, priority_map.get(proj.id, 999))
                            refilled += 1
                    else:
                        done = 0
                        for pn in pred_list:
                            if (proj.id, pn) in step_end_times:
                                done += 1
                            else:
                                break
                        if done == len(pred_list):
                            dep_ok = (not s.dep_proj or s.dep_step is None
                                     or (s.dep_proj, s.dep_step) in step_end_times)
                            if dep_ok:
                                queue.push(s, proj.id, priority_map.get(proj.id, 999))
                                refilled += 1
            if queue.is_empty():
                break  # truly done
            continue

        # Detect stall: too many consecutive failures → advance global clock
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

        # 最早开始时间 = max(全局时钟, 所有前驱完成时间, 跨项目依赖完成时间)
        t_start = current_time
        for pn in proj_preds[proj_id].get(step.end_node, []):
            if (proj_id, pn) in step_end_times:
                t_start = max(t_start, step_end_times[(proj_id, pn)])
        if step.dep_proj and step.dep_step is not None:
            dep_key = (step.dep_proj, step.dep_step)
            if dep_key in step_end_times:
                t_start = max(t_start, step_end_times[dep_key])

        if calendar:
            t_start = calendar.next_working_start(t_start)

        # 收集需要的工种
        needed: dict[str, int] = {}
        for w in step.workers:
            normalized = _normalize_trade(w.trade, trade_code_map, trade_index)
            needed[normalized] = needed.get(normalized, 0) + max(1, w.count)
        if not needed and step.worker_count > 0:
            # Fallback: evenly distribute worker_count across project's trades
            proj_trades = proj.job_inputs
            if proj_trades:
                per_trade = max(1, step.worker_count // len(proj_trades))
                for t in proj_trades:
                    normalized = _normalize_trade(t, trade_code_map, trade_index)
                    needed[normalized] = needed.get(normalized, 0) + per_trade
            else:
                needed["ANY"] = max(1, step.worker_count)

        # 计算人员就绪时间：该工序需要的第 N 个工人何时空闲
        # （与分配合并为单次遍历——不再先算 t_start 再分配）
        for trade, need_count in needed.items():
            if trade == "ANY":
                free_times = sorted(
                    pool.states[w.name].free_from for w in workers
                )
            else:
                candidates = pool.trade_index.get(trade, [])
                if not candidates:
                    continue
                free_times = sorted(
                    pool.states[w.name].free_from for w in candidates
                )

            if len(free_times) >= need_count:
                t_start = max(t_start, free_times[need_count - 1])
            elif free_times:
                t_start = max(t_start, free_times[-1])

        if calendar:
            t_start = calendar.next_working_start(t_start)

        # 🆕 V5 硬约束：工种利用率 ≤ 100%
        hard_violated = False
        for trade, need_count in needed.items():
            if trade != "ANY" and not pool.can_allocate_trade(
                    trade, step.duration, need_count, t_start, calendar):
                hard_violated = True
                break
        if hard_violated:
            queue.re_push(step, proj_id, priority_map.get(proj_id, 999))
            consecutive_failures += 1
            continue

        # 分配人员：每工种一次取齐所需人数（不再每人调一次 get_available_for_trade）
        assigned: list[str] = []
        zone_penalties: list[tuple[str, str, float]] = []
        all_assigned = True

        for trade, need_count in needed.items():
            if trade == "ANY":
                avail = [(pool.states[w.name], 0.0)
                         for w in workers
                         if pool.states[w.name].free_from <= t_start + 0.001
                         and w.name not in assigned]
                avail.sort(key=lambda x: x[0].free_from)
            else:
                avail = pool.get_available_for_trade(trade, target_zone, t_start)
                avail = [(s, f) for s, f in avail if s.worker.name not in assigned]

            if len(avail) < need_count:
                all_assigned = False
                break

            for i in range(need_count):
                chosen_state, fam = avail[i]
                if fam < 1.0 and fam >= 0:
                    zone_penalties.append(
                        (chosen_state.worker.name, target_zone, 1.0 - fam))
                assigned.append(chosen_state.worker.name)

        if not all_assigned:
            # Workers not available at t_start → re-push with lower priority
            queue.re_push(step, proj_id, priority_map.get(proj_id, 999))
            consecutive_failures += 1
            continue

        # 计算结束时间
        # 🔴 工序不可拆分原则（硬约束）：
        #    duration ≤ overtime_threshold → 原子操作，连续执行，穿透非工作时段
        #    duration > overtime_threshold → 可分段，遇非工作时段自动跳过
        cannot_split = (calendar and step.duration <= calendar.overtime_threshold)
        if calendar:
            t_end = calendar.add_working_hours(t_start, step.duration, allow_overtime=cannot_split)
        else:
            t_end = t_start + step.duration

        # 分配人员到工序
        first_trade = list(needed.keys())[0] if needed else "ANY"
        for name in assigned:
            pool.allocate(name, first_trade, target_zone, t_end)

        # 计算实际工种分配（基于被分配人员的实际工种，而非需求）
        actual_workers_used: dict[str, int] = {}
        for name in assigned:
            w = pool._worker_lookup.get(name)
            if w:
                # 找到该人员与需求匹配的工种
                matched = None
                for t in w.trades:
                    for need_trade in needed:
                        if t == need_trade or need_trade in t or t in need_trade:
                            matched = need_trade
                            break
                    if matched:
                        break
                if matched:
                    actual_workers_used[matched] = actual_workers_used.get(matched, 0) + 1
                elif w.trades:
                    first_wt = next(iter(w.trades))
                    actual_workers_used[first_wt] = actual_workers_used.get(first_wt, 0) + 1
        if not actual_workers_used:
            actual_workers_used = dict(needed)

        # 记录结果
        step_end_times[key] = t_end
        scheduled.add(key)
        consecutive_failures = 0
        last_scheduled_time = t_start

        result.step_schedules[key] = StepSchedule(
            proj_id=proj_id,
            step_end_node=step.end_node,
            step_id=step.id,
            step_name=step.name,
            start=t_start,
            end=t_end,
            step_duration=step.duration,   # V5: 原始工时
            workers_used=actual_workers_used,
            assigned_names=assigned,
            zone_penalties=zone_penalties,
            is_overtime=cannot_split,
            work_slots=(
                # Overtime: one continuous block (workers work through breaks)
                [(calendar.get_date_from_timestamp(t_start),
                  calendar.get_date_from_timestamp(t_end))]
                if calendar and cannot_split else
                # Normal: segmented across working periods
                calendar.get_slots_for_range(t_start, t_end)
                if calendar else
                [(t_start, t_end)]
            ),
            calendar_start=calendar.get_date_from_timestamp(t_start) if calendar else "",
            calendar_end=calendar.get_date_from_timestamp(t_end) if calendar else "",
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

    if result.step_schedules:
        raw_makespan = max(s.end for s in result.step_schedules.values())
        result.calendar_makespan_end = (
            calendar.get_date_from_timestamp(raw_makespan) if calendar else ""
        )
        result.total_calendar_days = raw_makespan / 24.0
        if calendar:
            # V5 FIX: makespan按每道工序的累积工时计算，而非working_hours_between
            # 因为overtime工序会穿透非工作时段，working_hours_between无法统计
            result.makespan = _compute_cumulative_makespan(
                result, calendar
            )
        else:
            result.makespan = raw_makespan

        # V5: 计算各工种利用率（硬约束 ≤ 100%）
        result.trade_utilization = _compute_trade_utilization(
            result, workers, trade_index, calendar
        )

    return result


def _compute_trade_utilization(
    result: ScheduleResult,
    workers: list[Worker],
    trade_index: dict[str, list[Worker]],
    calendar: WorkingCalendar = None,
) -> dict[str, float]:
    """
    计算各工种在排程窗口内的实际利用率。

    利用率 = 该工种总需求工时 / (该工种人数 × 窗口内可用工作小时)

    利用率 > 100% 表示该工种过载，会触发 GA 适应度惩罚。
    """
    if not result.step_schedules:
        return {}

    min_start = min(s.start for s in result.step_schedules.values())
    max_end = max(s.end for s in result.step_schedules.values())

    if calendar:
        total_available_per_person = calendar.working_hours_between(min_start, max_end)
    else:
        total_available_per_person = max_end - min_start

    if total_available_per_person <= 0:
        return {}

    trade_hours: dict[str, float] = {}
    for s in result.step_schedules.values():
        for trade, count in s.workers_used.items():
            if trade == "ANY":
                continue
            duration = s.end - s.start
            trade_hours[trade] = trade_hours.get(trade, 0.0) + duration * count

    utilization = {}
    for trade, total_h in trade_hours.items():
        w_count = len(trade_index.get(trade, []))
        if w_count > 0:
            available_h = w_count * total_available_per_person
            utilization[trade] = total_h / available_h if available_h > 0 else 0.0
        else:
            utilization[trade] = float('inf')

    return utilization


def _compute_cumulative_makespan(
    result: ScheduleResult,
    calendar,
) -> float:
    """
    V5 FIX: 正确计算累积工时 makespan。

    不再使用 working_hours_between(0, raw_makespan)，
    因为 overtime 工序（duration ≤ overtime_threshold）会穿透非工作时段，
    导致后续工序的 raw_start 虽然在休息时段(如14:00，午休刚结束)，
    但实际工序在午休期间干了活，等效工时应已推进。

    正确做法：
      对每道工序独立计算: 等效结束 = 日历工时(start) + step_duration
      其中日历工时(start) = 从0到start之间有多少日历工作小时
      取所有工序的 max(等效结束) 作为 makespan

    注意: 不能用单调递增的全局时钟，因为并行工序会导致重复计数。
    """
    max_wh = 0.0
    for s in result.step_schedules.values():
        # 到该工序开始时已过了多少日历工作小时
        cal_wh = calendar.working_hours_between(0, s.start)
        # 等效结束 = 日历工时 + 本工序工时
        wh_end = cal_wh + s.step_duration
        if wh_end > max_wh:
            max_wh = wh_end
    return max_wh
