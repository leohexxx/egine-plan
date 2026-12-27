"""T04 only. Solve the *replacement* DAG; never write back to the frozen engines."""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from copy import deepcopy
import gzip
import json
from math import isfinite
from pathlib import Path
import sys
from time import perf_counter as clock

V82 = Path(__file__).resolve().parent.parent / '调度引擎V8.2'
DATA = V82 / '班表示例' / 'T04'
sys.path.insert(0, str(V82))
import base82  # Loads the frozen V8.1, V8, V7 modules from adjacent folders.
import adaptive
import release82 as release
from ortools.sat.python import cp_model as cp


class Impossible(ValueError):
    """A contradiction in the supplied graph or fixed order set."""


def _key(row):
    return row['order'], row['step']


@lru_cache(maxsize=1)
def _source():
    raw = json.loads((DATA / '原输入.json').read_bytes())
    archive = json.loads(gzip.decompress((DATA / '诊断.json.gz').read_bytes()))
    if raw['plan'] != 'T04' or release.fingerprint(raw) != archive['input']:
        raise ValueError('输入与 V8.2 存档不一致')
    seed = archive['choices']['primary']['release']['retimed']['result']['rows']
    # The legacy validator infers edges from equal node IDs. Give each operation
    # its own independent endpoints in this private copy. Only the supplied DAG
    # can now impose precedence. Keep mutex, grades, calendars and other rules.
    for order in raw['orders']:
        order['requires'] = []
        for i, step in enumerate(order['steps']):
            step.update(start=2*i+1, end=2*i+2)
    return adaptive.context(raw), seed


class Network:
    def __init__(self, data, seed, edges):
        self.q = data['tick']
        self.first = data['delivery'] // self.q
        self.last = (data['window'] - data['restart']) // self.q
        self.keys = {_key(r) for r in seed}
        steps = {(o['id'], s['id']): s for o in data['orders'] for s in o['steps']}
        pred = {k: set() for k in steps}
        if not isinstance(edges, list):
            raise ValueError('需要完整的工序依赖清单')
        for edge in edges:
            a = edge['from'], edge['end']
            b = edge['to'], edge['start']
            for k in (a, b):
                if k not in steps:
                    raise ValueError('未找到工序 ' + '/'.join(k))
            if a in pred[b]:
                raise ValueError(f'重复搭接 {"/".join(a)} → {"/".join(b)}')
            if b in self.keys and a not in self.keys:
                raise Impossible(f'{"/".join(b)} 依赖未排入本批次的 {"/".join(a)}，请先确认委托单范围或修正搭接。')
            pred[b].add(a)
        try:
            topo = list(TopologicalSorter({k: sorted(ps) for k, ps in pred.items()}).static_order())
        except CycleError as exc:
            path = ' → '.join('/'.join(k) for k in exc.args[1][:10])
            raise Impossible('循环依赖：' + path) from exc
        self.keys = [k for k in topo if k in self.keys]
        self.pred = {k: sorted(pred[k]) for k in self.keys}
        self.length = {k: steps[k]['minutes'] // self.q for k in self.keys}
        self.roles = {k: list(release.roles(steps[k])) for k in self.keys}
        self.lo, self.hi = {}, {}
        self.neighbors = defaultdict(set)
        children = defaultdict(list)
        orders = defaultdict(list)
        # A longest chain within each order consumes that many distinct slots.
        # Chains of mutually exclusive orders cannot occupy the same slot.
        chain, span = {}, defaultdict(int)
        for k in self.keys:
            orders[k[0]].append(k)
            ps = self.pred[k]
            self.lo[k] = max((self.lo[p] + self.length[p] for p in ps), default=self.first)
            chain[k] = self.length[k] + max((chain[p] for p in ps if p[0] == k[0]), default=0)
            span[k[0]] = max(span[k[0]], chain[k])
            for p in ps:
                children[p].append(k)
                self.neighbors[p].add(k)
                self.neighbors[k].add(p)
        self.bound = max(self.lo[k] + self.length[k] for k in self.keys)
        if self.bound > self.last:
            k = max(self.keys, key=lambda k: self.lo[k] + self.length[k])
            path = []
            while True:
                path.append('/'.join(k))
                if not self.pred[k]:
                    break
                k = max(self.pred[k], key=lambda p: self.lo[p] + self.length[p])
            raise Impossible(' → '.join(reversed(path[:12])) +
                             f' 的依赖链超出检修窗口至少 {(self.bound-self.last)*self.q} 分钟。')
        for k in reversed(self.keys):
            self.hi[k] = min((self.hi[c] for c in children[k]), default=self.last) - self.length[k]
        self.pairs = []
        for a, b in data['mutex']:
            if not orders[a] or not orders[b]:
                continue
            self.bound = max(self.bound, self.first + span[a] + span[b])
            if self.bound > self.last:
                raise Impossible(f'{a}、{b} 的互斥工序链超出窗口至少 {(self.bound-self.last)*self.q} 分钟。')
            for x in orders[a]:
                for y in orders[b]:
                    self.pairs.append((x, y))
                    self.neighbors[x].add(y)
                    self.neighbors[y].add(x)

    def starts(self, rows):
        return {_key(r): r['begin'] // self.q for r in rows}

    def conflicts(self, starts):
        return {i for k in self.keys for p in self.pred[k]
                if starts[p] + self.length[p] > starts[k] for i in (p, k)}

    def affected(self, initial):
        active = set(initial)
        stack = list(active)
        while stack:
            for n in self.neighbors[stack.pop()]:
                if n not in active:
                    active.add(n)
                    stack.append(n)
        return active


def _staffing(model, data, demand):
    """Group identical T04 worker calendars and grades as in release82.fixed.

    Each role keeps its qualification group for its full interval. For these
    workers one common shift covers the full window, so interval colouring
    later realizes the group counts without swapping people inside a step.
    """
    groups = release.profiles(data)
    active = [model.new_int_var(0, len(g), '') for g in groups]
    usage = defaultdict(list)
    for (trade, level, t, length), terms in demand.items():
        choices = []
        for i, group in enumerate(groups):
            if group[0]['trades'].get(trade, -1) >= level:
                x = model.new_int_var(0, len(group), '')
                choices.append(x)
                for v in range(t, t+length):
                    usage[i, v].append(x)
        model.add(sum(choices) == sum(terms))
    for (i, _), terms in usage.items():
        model.add(sum(terms) <= active[i])
    return sum(active)


def _timing(net, data, old, flex, goal, until, *, trial_finish=None):
    """Local CP-SAT with coupled trade capacities, or a provisional time-only trial.

    Trials search a strictly shorter fixed window and still require a complete
    V8.2 crew assignment before they may be accepted. A failed trial proves
    nothing about feasibility for the full window.
    """
    model = cp.CpModel()
    start, demand = {}, defaultdict(list)
    shifted, distance = [], []
    trial = trial_finish is not None
    finish = trial_finish if trial else model.new_int_var(net.bound, net.last, '')
    for k in net.keys:
        if k in flex and trial:
            start[k] = model.new_int_var(net.lo[k], net.hi[k], '')
            delta = model.new_int_var(0, net.last, '')
            model.add_abs_equality(delta, start[k] - old[k])
            distance.append(delta)
        elif k in flex:
            options = range(net.lo[k], net.hi[k]+1)
            starts = {t: model.new_bool_var('') for t in options}
            model.add_exactly_one(starts.values())
            shifted.append(1 - starts.get(old[k], 0))
            distance.extend(abs(t-old[k])*x for t, x in starts.items())
            start[k] = sum(t*x for t, x in starts.items())
        else:
            starts = {old[k]: 1}
            start[k] = old[k]
        if goal == 'time':
            model.add(start[k]+net.length[k] <= finish)
        for p in net.pred[k]:
            if k in flex or p in flex:
                model.add(start[p]+net.length[p] <= start[k])
        if trial:
            continue
        for tr, level in net.roles[k]:
            for t, x in starts.items():
                demand[tr, level, t, net.length[k]].append(x)
    for a, b in net.pairs:
        if a not in flex and b not in flex:
            continue
        left = model.new_bool_var('')
        model.add(start[a]+net.length[a] <= start[b]).only_enforce_if(left)
        model.add(start[b]+net.length[b] <= start[a]).only_enforce_if(~left)
    staff = 0 if trial else _staffing(model, data, demand)
    # Lexicographic within the opened neighborhood. One fewer moved start
    # dominates all its possible distances. Primary goals dominate both.
    weight = 1 + len(flex)*net.last
    cost = weight*sum(shifted) + sum(distance)
    if goal != 'stable':
        cost += (staff if goal == 'people' else finish) * (len(flex)+1)*weight
    model.minimize(cost)
    solver = cp.CpSolver()
    p = solver.parameters
    p.num_search_workers = 1
    p.random_seed = 113
    p.stop_after_first_solution = trial
    if until-clock() < .02:
        return None, 'UNKNOWN'
    p.max_time_in_seconds = until - clock()
    code = solver.solve(model)
    if code in (cp.OPTIMAL, cp.FEASIBLE):
        return {k: solver.value(s) for k, s in start.items()}, solver.status_name(code)
    return None, solver.status_name(code)

def _patch(data, net, rows, moved, until):
    """Preserve unaffected crews. Allow a one-hop shift when a rare skill is busy."""
    intervals = {_key(r): (r['begin'], r['finish']) for r in rows}
    masks = {k: ((1 << net.length[k])-1) << (a // net.q) for k, (a, _) in intervals.items()}
    crew = {_key(r): {tr: ids[:] for tr, ids in r['crew'].items()} for r in rows}
    used = release.people(rows)
    workers = {w['id']: w for w in data['workers'] if not w.get('reserve')}
    standard = {o['id']: o['standard'] for o in data['orders']}
    busy = Counter()
    jobs = defaultdict(list)
    pending = []
    for k, trades in crew.items():
        for tr, names in trades.items():
            grades = [g for role, g in net.roles[k] if role == tr]
            # The qualified participant is not necessarily listed first.
            indices = sorted(range(len(names)), key=lambda i: -workers[names[i]]['trades'][tr])
            for i, grade in zip(indices, grades):
                job = k, tr, i, grade
                if k in moved:
                    pending.append(job)
                else:
                    busy[names[i]] |= masks[k]
                    jobs[names[i]].append(job)

    def place(job, wid):
        k, tr, i, _ = job
        old = crew[k][tr][i]
        if job in jobs[old]:
            jobs[old].remove(job)
            busy[old] ^= masks[k]
        busy[wid] |= masks[k]
        jobs[wid].append(job)
        crew[k][tr][i] = wid

    def options(job):
        k, tr, _, level = job
        a, b = intervals[k]
        def rank(wid):
            w = workers[wid]
            return (wid not in crew[k][tr], wid not in used, w.get('main') != tr,
                    standard[k[0]] not in w.get('history', []), wid)
        return sorted((wid for wid, w in workers.items()
                       if w['trades'].get(tr, -1) >= level and release.availability(w, a, b)
                       and release.qualified(w, tr, a, b)), key=rank)

    def assign(job):
        bits = masks[job[0]]
        pool = options(job)
        for wid in pool:
            if not busy[wid] & bits:
                place(job, wid)
                return True
        # A level-2 fitter may be doing an unrestricted job. Move only those
        # conflicting roles instead of immediately replacing the whole roster.
        for wid in pool:
            if clock() >= until:
                break
            changed = []
            for other in list(jobs[wid]):
                block = masks[other[0]]
                if not bits & block:
                    continue
                if job[1] == other[1] and job[3] <= other[3] and bits & block == bits:
                    break  # Any free substitute would already have fitted job.
                sub = next((w for w in options(other) if not busy[w] & block), None)
                if sub is None:
                    break
                place(other, sub)
                changed.append(other)
            else:
                place(job, wid)
                return True
            for other in changed:
                place(other, wid)
        return False

    for job in sorted(pending, key=lambda j: -j[3]):
        if clock() >= until or not assign(job):
            return None
    return [dict(r, crew=crew[_key(r)]) for r in rows]


def _compute(data, seed, rows, edges, goal, until):
    net = Network(data, seed, edges)
    if len(rows) != len(net.keys) or {_key(r) for r in rows} != set(net.keys):
        raise ValueError('当前班表与 T04 原承接的 359 张委托单、1795 道工序不一致')
    base = release.contract(data, dict(rows=rows))
    # An earlier result is a reference, not a new hard deadline.
    base['resume'] = data['window']
    original = net.starts(rows)
    before = net.conflicts(original)
    latest = max(original[k]+net.length[k] for k in net.keys)
    original_crews = {_key(r): r['crew'] for r in rows}
    candidates = []

    def offer(candidate, source):
        times = net.starts(candidate)
        if net.conflicts(times):
            raise ValueError('候选方案仍有未满足的搭接')
        # Re-audit whole witnesses, including cached seeds, never just the delta.
        z = release.checked(data, base, candidate)
        moved = sum(times[k] != original[k] for k in net.keys)
        changed = sum(r['crew'] != original_crews[_key(r)] for r in candidate)
        primary = {'time': z['resume'], 'people': z['people'], 'stable': moved}[goal]
        rank = (primary, moved, changed, z['people'], z['resume'])
        candidates.append((rank, dict(status='feasible', rows=candidate, method=source,
                                     people=z['people'], resume=z['resume'], moved=moved,
                                     crew_changes=changed, message=source + '。'
                                     + (f'调整 {moved} 道工序的时刻。' if moved else '工序时刻保持不变。')
                                     + '359 张委托单均通过复核。')))

    if not before:
        offer(rows, '原排程符合新搭接')
        if goal == 'stable' or (goal == 'time' and latest == net.bound):
            return candidates[0][1]

    # The historical 318-person schedule is only a warm start. Its old arcs
    # have no authority here. Repair its conflicting component like any other.
    reference = rows
    if goal == 'people' and base['people'] > len(release.people(seed)):
        reference = seed
    old = net.starts(reference)
    bad = net.conflicts(old)
    if reference is seed and not bad:
        offer(seed, '复用经新搭接复核的 V8.2 班表')
    flex = net.affected(bad)
    if goal == 'time' and latest > net.bound:
        flex |= net.affected(k for k in net.keys if old[k]+net.length[k] > net.bound)

    def timed(times):
        adjusted = []
        for row in reference:
            k = _key(row)
            adjusted.append(dict(row, begin=net.q*times[k], finish=net.q*(times[k]+net.length[k])))
        return adjusted

    # Many simultaneous edits can unlock a previously binding critical path.
    # Try each shorter finish from the lower bound up before solving the much
    # larger time-indexed allocation. Never publish this relaxation directly.
    if goal == 'time' and latest > net.bound:
        trial_end = clock() + min(2., max(0., (until-clock())*.3))
        for end in range(net.bound, latest):
            if clock() >= trial_end:
                break
            trial, _ = _timing(net, data, old, flex, goal, trial_end, trial_finish=end)
            if trial is not None:
                result, _ = release.fixed(data, base, timed(trial), until, 113)
                if result:
                    offer(result['rows'], 'CP-SAT 压缩工期与 V8.2 人员重配')
                    return min(candidates, key=lambda item: item[0])[1]
    times = old
    if flex:
        cut = until - min(.65, max(0., (until-clock())*.2))
        times, verdict = _timing(net, data, old, flex, goal, cut)
        # Infeasible with a frozen neighborhood does not prove infeasibility.
        if times is None and verdict == 'INFEASIBLE' and len(flex) < len(net.keys):
            flex = set(net.keys)
            times, verdict = _timing(net, data, old, flex, goal, cut)
        if times is None and verdict == 'INFEASIBLE' and not candidates:
            raise Impossible('按全部工序的新搭接、互斥及工种人数约束，固定窗口无法完成本批委托单。')
    if times is not None:
        moved = {k for k in net.keys if times[k] != old[k]}
        adjusted = timed(times)
        if moved and goal != 'people' and len(moved) <= 100:
            patched = _patch(data, net, adjusted, moved, until)
            if patched:
                offer(patched, 'CP-SAT 局部修复并优先保留原分工')
        if goal == 'people' or not candidates or (
                goal == 'time' and min(rank[0] for rank, _ in candidates)
                > max(r['finish'] for r in adjusted) + data['restart']):
            result, _ = release.fixed(data, base, adjusted, until, 113)
            if result:
                offer(result['rows'], 'CP-SAT 调时与 V8.2 人员重配' if moved else 'V8.2 人员重配')
    if candidates:
        return min(candidates, key=lambda item: item[0])[1]
    return dict(status='unknown', rows=[], message='限时内未取得完整可核验的排程，请增加计算时间后重试。')


def solve(rows, edges, seconds=12, goal='stable'):
    """Return one verified feasible witness, a contradiction, or no conclusion.

    Edges must be the expanded replacement operation DAG, not a list of edits.
    The search budget excludes module import; final validation may overrun it.
    """
    start = clock()
    try:
        if goal not in ('stable', 'time', 'people'):
            raise ValueError('未知排程目标')
        if type(seconds) not in (int, float) or not isfinite(seconds) or seconds <= 0:
            raise ValueError('求解时限应为正数')
        data, seed = _source()
        result = _compute(data, seed, rows, edges, goal, start+seconds)
    except Impossible as exc:
        result = dict(status='infeasible', rows=[], message=str(exc))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        result = dict(status='unknown', rows=[], message='数据校验未通过：' + str(exc)[:220])
    return dict(deepcopy(result), seconds=round(clock()-start, 3), goal=goal)
