"""Short-shift exact models and fixed-complement neighbourhoods.

The public input is a V7 memory_ga.clean() result. All minutes are relative
to the outage, except for the monotonic wall-clock deadline.
"""
from __future__ import annotations

from collections import defaultdict
from heapq import heapify, heappop, heappush
from math import isfinite
from time import perf_counter
import warnings

import boot  # sets the V7 path and single-thread environment before native imports
import numpy as np
from ortools.sat.python import cp_model
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix
from planner.memory_ga import validate
from planner.scoring import metrics, penalty, rank
from planner.timeline import _night_until


# Conservative allocation guards, not timeouts or infeasibility conclusions.
CP_LIMIT = 85_000
MIP_LIMIT = 120_000
NONZEROS = 1_800_000


class _Limit(Exception):
    pass


def _finite(x):
    return float(x) if x is not None and isfinite(x) else None


def _mask(a, b):
    return ((1 << (b - a)) - 1) << a if b > a else 0


def _domain(intervals, tick, end):
    result = 0
    for a, b in intervals:
        result |= _mask(max(0, (a + tick - 1) // tick), min(end, b // tick))
    return result


def _ceil(a, b):
    return (a + b - 1) // b


class _Problem:
    def __init__(self, plan, method, seed, deadline, emit, incumbent, free):
        self.plan, self.method, self.seed = plan, method, seed
        self.deadline, self.emit = deadline, emit
        all_ids = {o["id"] for o in plan["orders"]}
        self.free = set(free) if free is not None else all_ids
        if not self.free <= all_ids or (self.free != all_ids and incumbent is None):
            raise ValueError("局部重排须指定有效单号和完整在用方案")
        self.global_model = self.free == all_ids
        self.report = dict(method=method, status="unknown", raw_status=None,
                           scope="global" if self.global_model else "neighborhood",
                           free_orders=len(self.free), variables=0, constraints=0,
                           bound=None, objective=None, gap=None, optimality_proven=False,
                           neighborhood_optimal=False, emitted=0, rejected=0)
        self.incumbent = incumbent
        self.pooled = False
        self.report.update(mode="exact", seed_source=None, fallback_only=False,
                           first_three_proven=False, solver_verified=False)
        self.best_rank = None

    def poll(self):
        if perf_counter() >= self.deadline:
            raise TimeoutError

    def budget(self):
        self.poll()
        left = self.deadline - perf_counter()
        # Leave room to reconstruct the roster and run independent V7 checks.
        return max(0.00001, left - min(0.9 if self.pooled else 0.2, 0.08 * left))

    def prepare(self):
        self.poll()
        d, baseline = self.plan, self.incumbent
        if baseline is not None:
            errors = validate(d, baseline)
            if errors:
                self.report.update(status="invalid_incumbent", reason=str(errors[:2]))
                return False
            self.best_rank = rank(metrics(d, baseline))
        self.q = d["tick"]
        self.first = _ceil(d["delivery"], self.q)
        self.last = (d["window"] - d["restart"]) // self.q
        self.orders = {o["id"]: o for o in d["orders"] if o["id"] in self.free}
        self.steps = {(oid, s["id"]): s for oid, o in self.orders.items() for s in o["steps"]}
        self.duration = {k: s["minutes"] // self.q for k, s in self.steps.items()}
        self.fixed = [r for r in baseline or [] if r["order"] not in self.free]
        self.fixed_keys = {(r["order"], r["step"]): r for r in self.fixed}
        self.fixed_orders = {r["order"] for r in self.fixed}
        self.fixed_score = metrics(d, self.fixed)
        self.fixed_busy, self.fixed_sites = defaultdict(int), defaultdict(int)
        for r in self.fixed:
            span = _mask(r["begin"] // self.q, r["finish"] // self.q)
            self.fixed_sites[r["order"]] |= span
            for ids in r["crew"].values():
                for wid in ids:
                    self.fixed_busy[wid] |= span

        # One integer objective for both backends and both scopes.
        weights = d.get("weights", {})
        cap = sum(weights.get(k, v) for k, v in (("secondary", 1), ("unfamiliar", 2), ("team", 1)))
        if "experience_weights" in d:
            cap = weights.get("secondary", 1) + sum(d["experience_weights"].values())
        seats = sum(sum(s["crew"].values()) for o in d["orders"] for s in o["steps"])
        self.time_scale = 1 + cap * seats
        count = sum(o["priority"] == "P2" for o in d["orders"])
        radix = self.time_scale * (d["window"] + 1)
        self.award = dict(P0=0, P1=(1 + count) * radix, P2=radix)
        self.offset = (self.fixed_score["cost"] - self.award["P1"] * self.fixed_score["p1"]
                       - self.award["P2"] * self.fixed_score["p2"])
        self.report.update(radix=[self.award["P1"], radix, self.time_scale, 1],
                           fixed_orders=len(self.fixed_orders))
        if self.award["P1"] * (len(d["orders"]) + 1) >= 2**51:
            raise _Limit("objective_range")
        if self.best_rank is not None:
            self.report["objective"] = self.scalar(self.best_rank)
        self.windows()
        self.classes()
        self.candidates()
        self.poll()
        return True

    def scalar(self, key):
        return sum(x * y for x, y in zip(key, self.report["radix"]))

    def pool(self, reason):
        """Drop only the final matching-cost objective. Keep all hard resource masks."""
        self.poll()
        self.pooled = True
        self.time_scale = 1
        base = self.plan["window"] + 1
        p2 = sum(o["priority"] == "P2" for o in self.orders.values())
        self.award = dict(P0=0, P1=base * (p2 + 1), P2=base)
        self.report.update(mode="pooled", reduced_because=reason,
                           radix=[self.award["P1"], base, 1, 0],
                           variables=0, constraints=0, bound=None, gap=None,
                           cost_proven=False)
        self.classes()
        self.poll()
        if self.incumbent is None:
            from planner.rapid import MaskNetwork
            then = perf_counter()
            net = MaskNetwork(self.plan)
            self.poll()
            rows = net.decode([0.] * net.length)
            self.report.update(seed_source="SGS_current_input")
            if rows is not None and not validate(self.plan, rows):
                self.poll()
                self.incumbent = rows
                self.best_rank = rank(metrics(self.plan, rows))
                self.report.update(fallback_only=True, emitted=1, status="feasible")
                self.emit(rows, [], dict(method=self.method, mode="pooled", scope="global",
                                         seed_source="SGS_current_input", fallback_only=True,
                                         rank=list(self.best_rank), verified=True))
            self.report["seed_seconds"] = perf_counter() - then
        else:
            self.report["seed_source"] = "provided_incumbent"
        if self.best_rank is not None:
            self.report.update(objective=self.scalar(self.best_rank),
                               seed_use="hint" if self.method == "CP" else "objective_cutoff")
        if self.method == "CP":
            self.candidates()
        self.poll()

    def windows(self):
        """Translate all four combinations of fixed/free precedence endpoints."""
        free = self.free
        self.edges, self.links = set(), set()
        self.forced = {oid for oid, o in self.orders.items() if o["priority"] == "P0"}
        self.omit = set()
        incoming, outgoing = defaultdict(list), defaultdict(list)
        for o in self.plan["orders"]:
            for s in o["steps"]:
                k = o["id"], s["id"]
                incoming[o["id"], s["end"]].append(k)
                outgoing[o["id"], s["start"]].append(k)
        lo = {k: self.first for k in self.steps}
        hi = {k: self.last - self.duration[k] for k in self.steps}
        for k, step in self.steps.items():
            for prev in incoming[k[0], step["start"]]:
                self.edges.add((prev, k))
        for o in self.plan["orders"]:
            dest = o["id"]
            if dest not in free and dest not in self.fixed_orders:
                continue
            for dep in o.get("requires", []):
                src = dep["order"]
                if src in free and dest in free:
                    self.links.add((src, dest))
                elif src in free:
                    self.forced.add(src)
                elif dest in free and src not in self.fixed_orders:
                    self.omit.add(dest)
                    continue
                elif dest not in free:
                    continue
                for prev in incoming[src, dep["node"]]:
                    for child in outgoing[dest, dep["at"]]:
                        if src in free and dest in free:
                            self.edges.add((prev, child))
                        elif src in free:
                            hi[prev] = min(hi[prev], self.fixed_keys[child]["begin"] // self.q
                                           - self.duration[prev])
                        else:
                            lo[child] = max(lo[child], self.fixed_keys[prev]["finish"] // self.q)
        # Earliest starts propagate forward. Latest bounds propagate only within an
        # order: an optional downstream order may never be selected.
        successors, degree = defaultdict(list), dict.fromkeys(self.steps, 0)
        for a, b in self.edges:
            successors[a].append(b)
            degree[b] += 1
        queue = [k for k, n in degree.items() if not n]
        for k in queue:
            for dest in successors[k]:
                lo[dest] = max(lo[dest], lo[k] + self.duration[k])
                degree[dest] -= 1
                if not degree[dest]:
                    queue.append(dest)
        if len(queue) != len(self.steps):
            raise ValueError("未预检的循环前置")
        for k in reversed(queue):
            for dest in successors[k]:
                if dest[0] == k[0]:
                    hi[k] = min(hi[k], hi[dest] - self.duration[k])

        self.mutex = []
        forbidden = defaultdict(int)
        for a, b in self.plan.get("mutex", []):
            if a in free and b in free:
                self.mutex.append((a, b))
            elif a in free:
                forbidden[a] |= self.fixed_sites[b]
            elif b in free:
                forbidden[b] |= self.fixed_sites[a]
        self.domains = {}
        for k in self.steps:
            blocked = forbidden[k[0]]
            self.domains[k] = [t for t in range(lo[k], hi[k] + 1)
                               if not blocked & _mask(t, t + self.duration[k])]
            if not self.domains[k]:
                self.omit.add(k[0])

    def classes(self):
        """Merge only identical role levels, time masks and free-job cost profiles."""
        d = self.plan
        needs = {t for s in self.steps.values() for t in s["crew"]}
        standards = {o["standard"] for o in self.orders.values()}
        rules = d.get("rules", {})
        self.max_person = self.last
        allowed = _mask(self.first, self.last)
        if rules:
            if d["window"] <= 1440:
                self.max_person = min(self.max_person, rules["rolling"] // self.q)
            if d["window"] < rules["rest"] + 2 * self.q:
                self.max_person = min(self.max_person, rules["max_work"] // self.q)
            if not d.get("allow_night", True):
                for t in range(self.first, self.last):
                    a = d.get("start_minute", 0) + t * self.q
                    if _night_until(a + self.q, rules["night"]) > _night_until(a, rules["night"]):
                        allowed &= ~(1 << t)
        self.use_cap = self.max_person < self.last - self.first
        classes = defaultdict(list)
        self.workers = {}
        for w in d["workers"]:
            if w.get("reserve"):
                continue
            wid = w["id"]
            available = _domain(w["available"], self.q, self.last) & allowed & ~self.fixed_busy[wid]
            levels = []
            for tr in sorted(needs.intersection(w["trades"])):
                valid = available
                if tr in w.get("validity", {}):
                    valid &= _domain(w["validity"][tr], self.q, self.last)
                if valid:
                    levels.append((tr, w["trades"][tr], valid))
            if not levels:
                continue
            prefs = () if self.pooled else (
                "main" in w, w.get("main"), frozenset(standards.intersection(w.get("history", []))),
                None if w.get("team_history") is None else
                frozenset(standards.intersection(w["team_history"])))
            # Count and team-dependent costs can differ despite equal experience flags.
            unique = self.use_cap or ("experience_weights" in d and not self.pooled)
            key = (tuple(levels), prefs, wid if unique else None)
            classes[key].append(wid)
            self.workers[wid] = w
        self.pools = []
        self.by_trade = defaultdict(list)
        for sig, ids in classes.items():
            g = len(self.pools)
            self.pools.append(sorted(ids))
            for trade, level, mask in sig[0]:
                self.by_trade[trade].append((g, level, mask))
        self.report.update(classes=len(self.pools), eligible_workers=len(self.workers))
        self.poll()

    def capacity(self, g):
        return max(0, self.max_person - self.fixed_busy[self.pools[g][0]].bit_count())

    def candidates(self):
        # A variable represents a count of equally qualified, interchangeable people.
        self.roles = {}
        nvar = efforts = 0
        limit = CP_LIMIT if self.method == "CP" else MIP_LIMIT
        possible = sum(len(self.by_trade[tr]) for s in self.steps.values() for tr in s["crew"])
        if possible > 350_000:
            raise _Limit("candidate_pairs")
        for k, step in self.steps.items():
            self.poll()
            self.roles[k] = []
            if k[0] in self.omit:
                continue
            domain = self.domains[k]
            for tr, count in step["crew"].items():
                cutoff, minimum = step.get("grades", {}).get(tr, (0, 0))
                for g, level, mask in self.by_trade[tr]:
                    if minimum == count and level < cutoff:
                        continue
                    efforts += len(domain)
                    if efforts > 4_000_000:
                        raise _Limit("calendar_scan")
                    duration = self.duration[k]
                    bits = (1 << duration) - 1
                    times = [t for t in domain if ((mask >> t) & bits) == bits]
                    if not times:
                        continue
                    price = (0 if self.pooled else
                             penalty(self.plan, self.orders[k[0]], self.workers[self.pools[g][0]], tr))
                    self.roles[k].append((tr, g, min(count, len(self.pools[g])), level, price, times))
                    nvar += 1 + int(len(times) != len(domain)) if self.method == "CP" else len(times)
                    if nvar > limit:
                        raise _Limit(f"{self.method}_assignments>{limit}")
        self.report["assignment_estimate"] = nvar

    def rows(self, assignments):
        # Earliest available member first is exact interval colouring in each class.
        rosters = [[(0, wid) for wid in pool] for pool in self.pools]
        idle = [set() for _ in rosters]
        for pool in rosters:
            heapify(pool)
        rows = self.fixed.copy()
        for t, key, allocations in sorted(assignments):
            end = t + self.duration[key]
            crew = defaultdict(list)
            for tr, g, count in allocations:
                for _ in range(count):
                    if self.pooled:
                        while rosters[g] and rosters[g][0][0] <= t:
                            idle[g].add(heappop(rosters[g])[1])
                        wid = min(idle[g], key=lambda w: (
                            penalty(self.plan, self.orders[key[0]], self.workers[w], tr), w))
                        idle[g].remove(wid)
                    else:
                        when, wid = heappop(rosters[g])
                        if when > t:
                            raise ValueError("组内容量复核失败")
                    heappush(rosters[g], (end, wid))
                    crew[tr].append(wid)
            rows.append(dict(order=key[0], step=key[1], begin=t * self.q,
                             finish=end * self.q, crew=dict(crew)))
        return sorted(rows, key=lambda r: (r["begin"], r["order"], r["step"]))

    def accept(self, assignments):
        self.poll()
        rows = self.rows(assignments)
        key = rank(metrics(self.plan, rows))
        if self.best_rank is not None and key >= self.best_rank and not self.report["fallback_only"]:
            return
        errors = validate(self.plan, rows)
        if errors:
            self.report["rejected"] += 1
            self.report["last_rejection"] = str(errors[0])[:150]
            return
        self.poll()
        self.report["solver_verified"] = True
        if self.best_rank is not None and key >= self.best_rank:
            if key == self.best_rank:
                self.report["fallback_only"] = False
            return
        self.best_rank = key
        self.report.update(objective=self.scalar(key), emitted=self.report["emitted"] + 1,
                           fallback_only=False)
        self.emit(rows, [], dict(method=self.method, scope=self.report["scope"], mode=self.report["mode"],
                                 rank=list(key), verified=True))

    def finish(self, raw, status, lower):
        r = self.report
        r.update(raw_status=raw, bound=lower)
        in_time = perf_counter() <= self.deadline
        best = r["objective"]
        if lower is not None and best is not None:
            if lower > best + 1e-3:
                raise AssertionError("求解器下界超过已知合法解")
            r["gap"] = max(0, best - lower) / max(1, abs(best))
        proven = (in_time and status == "optimal" and best is not None
                  and lower is not None and abs(best - lower) < 1e-3)
        if status == "infeasible" and best is not None:
            raise AssertionError("求解器拒绝了本邻域中的可行基准")
        r.update(optimality_proven=proven and self.global_model and not self.pooled,
                 first_three_proven=proven and self.global_model,
                 neighborhood_optimal=proven and not self.global_model,
                 status=("optimal" if proven and not self.pooled else "feasible" if best is not None else
                         "infeasible" if status == "infeasible" and in_time else
                         "review" if r["rejected"] else "unknown"))

def _cp(p):
    m = cp_model.CpModel()
    x = {oid: m.new_bool_var("") for oid in p.orders}
    for oid in p.forced:
        m.add(x[oid] == 1)
    for oid in p.omit:
        m.add(x[oid] == 0)
    for a, b in p.links:
        m.add(x[b] <= x[a])
    finish = m.new_int_var(p.fixed_score["resume"], p.plan["window"], "")
    objective = [p.time_scale * finish]
    objective.extend(-p.award[p.orders[oid]["priority"]] * v for oid, v in x.items())
    starts, spans, use = {}, {}, defaultdict(list)
    loads = defaultdict(list)
    assignments = defaultdict(list)
    prior = {(r["order"], r["step"]): r for r in p.incumbent or []}
    selected = {k[0] for k in prior}
    if p.incumbent is not None:
        for o, v in x.items():
            m.add_hint(v, int(o in selected))
        m.add_hint(finish, p.best_rank[2])
    for k, step in p.steps.items():
        p.poll()
        choose = x[k[0]]
        times = p.domains[k]
        start = starts[k] = m.new_int_var_from_domain(cp_model.Domain.from_values(times or [0]), "")
        length = p.duration[k]
        spans[k] = m.new_optional_fixed_size_interval_var(start, length, choose, "")
        m.add(finish >= (start + length) * p.q + p.plan["restart"]).only_enforce_if(choose)
        all_roles, senior = defaultdict(list), defaultdict(list)
        hint = prior.get(k)
        if hint is not None:
            m.add_hint(start, hint["begin"] // p.q)
        elif p.pooled and p.incumbent is not None:
            m.add_hint(start, times[0] if times else 0)
        for tr, g, cap, grade, price, valid in p.roles[k]:
            y = m.new_bool_var("") if cap == 1 else m.new_int_var(0, cap, "")
            if hint is not None:
                m.add_hint(y, sum(wid in hint["crew"][tr] for wid in p.pools[g]))
            elif p.pooled and p.incumbent is not None:
                m.add_hint(y, 0)
            assignments[k].append((tr, g, y))
            if price:
                objective.append(price * y)
            all_roles[tr].append(y)
            if grade >= step.get("grades", {}).get(tr, (0, 0))[0]:
                senior[tr].append(y)
            if len(valid) < len(times):
                on = y
                if cap > 1:
                    on = m.new_bool_var("")
                    m.add(y <= cap * on)
                    m.add(y >= on)
                m.add_linear_expression_in_domain(start, cp_model.Domain.from_values(valid)).only_enforce_if(on)
            if len(p.pools[g]) == 1:
                use[g].append(m.new_optional_fixed_size_interval_var(start, length, y, ""))
            else:
                use[g].append(spans[k])
            loads[g].append((length, y))
        for tr, count in step["crew"].items():
            m.add(sum(all_roles[tr]) == count * choose)
            if tr in step.get("grades", {}):
                m.add(sum(senior[tr]) >= step["grades"][tr][1] * choose)
    for g, intervals in use.items():
        if len(p.pools[g]) == 1:
            m.add_no_overlap(intervals)
        else:
            m.add_cumulative(intervals, [v for _, v in loads[g]], len(p.pools[g]))
        if p.use_cap:
            m.add(sum(n * v for n, v in loads[g]) <= p.capacity(g))
    for a, b in p.edges:
        m.add(starts[a] + p.duration[a] <= starts[b]).only_enforce_if(x[b[0]])
    for a, b in p.mutex:
        for s in p.orders[a]["steps"]:
            for t in p.orders[b]["steps"]:
                m.add_no_overlap([spans[a, s["id"]], spans[b, t["id"]]])
    m.minimize(cp_model.LinearExpr.sum(objective))
    p.report.update(variables=len(m.proto.variables), constraints=len(m.proto.constraints))

    class Monitor(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            try:
                p.poll()
                chosen = {o for o, v in x.items() if self.value(v)}
                rows = [(self.value(start), k,
                         [(tr, g, n) for tr, g, v in assignments[k] if (n := self.value(v))])
                        for k, start in starts.items() if k[0] in chosen]
                p.accept(rows)
            except TimeoutError:
                self.stop_search()

    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = p.seed
    solver.parameters.relative_gap_limit = 0
    solver.parameters.absolute_gap_limit = 0
    if p.pooled and p.incumbent is not None:
        solver.parameters.cp_model_presolve = False
        solver.parameters.linearization_level = 0
    solver.parameters.max_time_in_seconds = p.budget()
    begin = perf_counter()
    rc = solver.solve(m, Monitor())
    p.report["solver_seconds"] = perf_counter() - begin
    if rc == cp_model.MODEL_INVALID:
        raise ValueError(m.validate() or solver.solution_info())
    raw = solver.status_name(rc)
    bound = None
    if rc in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        bound = _finite(solver.best_objective_bound + p.offset)
    p.finish(raw, raw.lower(), bound)


class _Sparse:
    """Store only the active entries of the HiGHS matrix."""
    def __init__(self):
        self.lower, self.upper, self.cost = [], [], []
        self.row, self.col, self.val = [], [], []
        self.lo, self.hi = [], []

    def variable(self, price=0, lo=0, hi=1):
        self.lower.append(lo)
        self.upper.append(hi)
        self.cost.append(price)
        return len(self.cost) - 1

    def add(self, terms, lo=-np.inf, hi=np.inf):
        for j, coef in terms:
            self.row.append(len(self.lo))
            self.col.append(j)
            self.val.append(coef)
        self.lo.append(lo)
        self.hi.append(hi)
        if len(self.val) > NONZEROS or len(self.lo) > 300_000:
            raise _Limit("MIP_matrix")


def _mip(p):
    m = _Sparse()
    x = {oid: m.variable(-p.award[o["priority"]], int(oid in p.forced))
         for oid, o in p.orders.items()}
    for oid in p.omit:
        m.add([(x[oid], 1)], hi=0)
    for a, b in p.links:
        m.add([(x[a], 1), (x[b], -1)], lo=0)
    finish = m.variable(p.time_scale, p.fixed_score["resume"], p.plan["window"])
    jobs = {oid for pair in p.mutex for oid in pair}
    starts, active = {}, {}
    demands, supply, requests = defaultdict(list), defaultdict(list), defaultdict(list)
    assignments, loads, work = defaultdict(list), defaultdict(list), defaultdict(list)
    for k, step in p.steps.items():
        p.poll()
        slots = starts[k] = {t: m.variable() for t in p.domains[k]}
        m.add([(col, 1) for col in slots.values()] + [(x[k[0]], -1)], 0, 0)
        length = p.duration[k]
        m.add([(col, p.q * (t + length) + p.plan["restart"]) for t, col in slots.items()]
              + [(finish, -1)], hi=0)
        if k[0] in jobs:
            covers = defaultdict(list)
            for t, col in slots.items():
                for j in range(t, t + length):
                    covers[j].append((col, 1))
            for j, terms in covers.items():
                if (k[0], j) not in active:
                    active[k[0], j] = m.variable()
                m.add(terms + [(active[k[0], j], -1)], hi=0)
        if p.pooled:
            # Equal trade/skill requirements at the same start and duration
            # are exchangeable. Pool demand before linking to eligible classes.
            for t, col in slots.items():
                for tr, n in step["crew"].items():
                    level, senior_count = step.get("grades", {}).get(tr, (0, 0))
                    for cutoff, count in ((level, senior_count), (0, n - senior_count)):
                        if count:
                            request = t, length, tr, cutoff
                            demands[request].append((col, -count))
                            requests[col].append((request, count))
            continue
        all_roles, senior = defaultdict(list), defaultdict(list)
        for tr, g, cap, grade, price, valid in p.roles[k]:
            for t in valid:
                y = m.variable(price, hi=cap)
                assignments[slots[t]].append((tr, g, y))
                all_roles[t, tr].append((y, 1))
                if grade >= step.get("grades", {}).get(tr, (0, 0))[0]:
                    senior[t, tr].append((y, 1))
                if p.use_cap:
                    work[g].append((y, length))
                for j in range(t, t + length):
                    loads[g, j].append((y, 1))
        for t, v in slots.items():
            for tr, n in step["crew"].items():
                m.add(all_roles[t, tr] + [(v, -n)], 0, 0)
                if tr in step.get("grades", {}):
                    m.add(senior[t, tr] + [(v, -step["grades"][tr][1])], lo=0)
    for request, terms in demands.items():
        t, length, tr, required = request
        span = _mask(t, t + length)
        for g, grade, mask in p.by_trade[tr]:
            if grade < required or mask & span != span:
                continue
            v = m.variable(hi=len(p.pools[g]))
            terms.append((v, 1))
            supply[request].append((g, v))
            for j in range(t, t + length):
                loads[g, j].append((v, 1))
            if p.use_cap:
                work[g].append((v, length))
        m.add(terms, 0, 0)
        if len(m.cost) > MIP_LIMIT:
            raise _Limit("MIP_pooled_variables")
    if p.pooled and p.best_rank is not None:
        m.add([(i, c) for i, c in enumerate(m.cost) if c], hi=p.scalar(p.best_rank))
    for (g, _), terms in loads.items():
        m.add(terms, hi=len(p.pools[g]))
    for g, terms in work.items():
        m.add(terms, hi=p.capacity(g))
    for a, b in p.mutex:
        for j in range(p.first, p.last):
            if (a, j) in active and (b, j) in active:
                m.add([(active[a, j], 1), (active[b, j], 1)], hi=1)
    # By any cutoff, a started successor implies every predecessor has finished.
    for a, b in p.edges:
        prefix = []
        for t, y in starts[b].items():
            prefix.append((y, 1))
            m.add(prefix + [(col, -1) for u, col in starts[a].items() if u + p.duration[a] <= t], hi=0)
    p.poll()
    n = len(m.cost)
    p.report.update(variables=n, constraints=len(m.lo), nonzeros=len(m.val))
    matrix = coo_matrix((m.val, (m.row, m.col)), shape=(len(m.lo), n)).tocsc()
    constraints = LinearConstraint(matrix, m.lo, m.hi)
    bounds = Bounds(m.lower, m.upper)
    # scipy passes these two backend-specific options directly to HiGHS.
    options = dict(threads=1, random_seed=p.seed, mip_rel_gap=0., time_limit=p.budget())
    begin = perf_counter()
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Unrecognized options detected.*", category=RuntimeWarning)
        res = milp(m.cost, integrality=np.ones(n), bounds=bounds,
                   constraints=constraints, options=options)
    p.report["solver_seconds"] = perf_counter() - begin
    bound = _finite(getattr(res, "mip_dual_bound", None))
    if res.status in (0, 1) and res.x is not None and perf_counter() < p.deadline:
        if p.pooled:
            # Each counted role consumes one unit from the matching supply bucket.
            buckets = {req: [g for g, col in group for _ in range(round(res.x[col]))]
                       for req, group in supply.items()}
            pooled = defaultdict(list)
            for col, needed in requests.items():
                if res.x[col] > 0.5:
                    for request, count in needed:
                        for _ in range(count):
                            pooled[col].append((request[2], buckets[request].pop(), 1))
            p.accept([(t, k, pooled[col]) for k, slots in starts.items()
                      for t, col in slots.items() if res.x[col] > 0.5])
        else:
            rows = [(t, k, [(tr, g, qty) for tr, g, i in assignments[col]
                            if (qty := round(res.x[i])) > 0])
                    for k, slots in starts.items() for t, col in slots.items() if res.x[col] > 0.5]
            p.accept(rows)
    p.finish(int(res.status), {0: "optimal", 1: "limit", 2: "infeasible"}.get(res.status, "unknown"),
             bound + p.offset if bound is not None else None)
    if res.status not in (0, 1, 2):
        p.report["reason"] = str(res.message)[:180]


def run(plan, method, seed, deadline, emit, *, incumbent=None, free=None):
    """Emit only strictly improving verified rows, before the absolute deadline."""
    if method not in ("CP", "MIP"):
        raise ValueError("method 应为 CP 或 MIP")
    start = perf_counter()
    p = _Problem(plan, method, int(seed) % 2147483647, deadline, emit, incumbent, free)
    try:
        try:
            if not p.prepare():
                p.report["seconds"] = perf_counter() - start
                return p.report
            (_cp if method == "CP" else _mip)(p)
        except _Limit as exc:
            if not p.global_model or str(exc) == "objective_range":
                raise
            p.pool(str(exc))
            (_cp if method == "CP" else _mip)(p)
    except _Limit as exc:
        p.report.update(status="size_limit", reason=str(exc))
    except TimeoutError:
        p.report.update(status="feasible" if p.best_rank is not None else "unknown",
                        reason="deadline")
    p.report["seconds"] = perf_counter() - start
    return p.report
