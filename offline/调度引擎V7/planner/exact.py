"""T01 reference MILP on a minute grid. No production dispatch or writes."""
from collections import defaultdict
from time import perf_counter

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from .inputs import normalize
from .short_scope import prepare_short
from .qualification import qualified
from .scoring import metrics, penalty
from .verify import check_schedule


class _Model:
    def __init__(self):
        self.lb, self.ub = [], []
        self.ii, self.jj, self.vv = [], [], []
        self.low, self.high = [], []
        self.grade_penalties = {}
        self.grade_bound = 0

    def var(self, low=0, high=1):
        self.lb.append(low)
        self.ub.append(high)
        return len(self.lb) - 1

    def constraint(self, terms, lo=-np.inf, hi=np.inf):
        for i, value in terms:
            self.ii.append(len(self.low))
            self.jj.append(i)
            self.vv.append(value)
        self.low.append(lo)
        self.high.append(hi)

    def run(self, objective, seconds):
        n = len(self.lb)
        a = coo_matrix((self.vv, (self.ii, self.jj)), shape=(len(self.low), n)).tocsc()
        # All business objectives are integer-valued. A lower-grade assignment
        # only breaks ties; the total grade penalty cannot change a single unit.
        objective = objective.copy()
        for y,penalty_points in self.grade_penalties.items():
            objective[y] += penalty_points / (2 * (self.grade_bound + 1))
        result = milp(objective, integrality=np.ones(n), bounds=Bounds(self.lb, self.ub),
                      constraints=LinearConstraint(a, self.low, self.high),
                      options={"time_limit": float(seconds), "mip_rel_gap": 0.0})
        return result


def _build(data, assignments=None):
    m = _Model()
    tick, end = data["tick"], data["window"] - data["restart"]
    first = ((data["delivery"] + tick - 1) // tick) * tick
    finish = m.var(data["delivery"], end)
    choose = {o["id"]: m.var(int(o["priority"] == "P0")) for o in data["orders"]}
    workers = [w for w in data["workers"] if not w.get("reserve")]
    grades = defaultdict(set)
    for w in workers:
        for trade,grade in w["trades"].items():
            grades[trade].add(grade)
    ranks = {t:{g:i for i,g in enumerate(sorted(values,reverse=True))} for t,values in grades.items()}
    incoming, dependencies = defaultdict(list), defaultdict(list)
    slots, starts, active, crew, costs = defaultdict(list), {}, {}, {}, {}
    mutex = data.get("mutex", [])
    mutex_orders = {oid for pair in mutex for oid in pair}
    for order in data["orders"]:
        oid = order["id"]
        for rel in order.get("requires", []):
            source = rel["order"]
            m.constraint([(choose[oid], 1), (choose[source], -1)], hi=0)
            dependencies[oid, rel["at"]].append((source, rel["node"]))
        for step in order["steps"]:
            key = (oid, step["id"])
            duration = step["minutes"]
            m.grade_bound += sum(n*max(0,len(grades[t])-1) for t,n in step["crew"].items())
            incoming[oid, step["end"]].append(key)
            starts[key] = {}
            for t in range(first, end - duration + 1, tick):
                stop = t + duration
                x = starts[key][t] = m.var()
                m.constraint([(finish, 1), (x, -stop)], lo=0)
                crew[x] = []
                for trade, n in step["crew"].items():
                    eligible, senior = [], []
                    level, count = step.get("grades", {}).get(trade, (0, 0))
                    for w in workers:
                        if not qualified(w, trade, t, stop) or not any(
                                a <= t and stop <= b for a, b in w["available"]):
                            continue
                        y = m.var()
                        eligible.append((y, 1))
                        if count and w["trades"][trade] >= level:
                            senior.append((y, 1))
                        costs[y] = penalty(data, order, w, trade)
                        if not count and not w.get("simulated"):
                            points = ranks[trade][w["trades"][trade]]
                            if points:
                                m.grade_penalties[y] = points
                        if assignments is not None:
                            assignments[y] = (w["id"], trade, t, stop)
                        crew[x].append((y, trade, w["id"]))
                        for at in range(t, stop, tick):
                            slots[w["id"], at].append((y, 1))
                    m.constraint(eligible + [(x, -n)], 0, 0)
                    if count:
                        m.constraint(senior + [(x, -count)], lo=0)
                if oid in mutex_orders:
                    for at in range(t, stop, tick):
                        if (oid, at) not in active:
                            active[oid, at] = m.var()
                        m.constraint([(x, 1), (active[oid, at], -1)], hi=0)
            m.constraint([(x, 1) for x in starts[key].values()] + [(choose[oid], -1)], 0, 0)
    for busy in slots.values():
        m.constraint(busy, hi=1)
    for a, b in mutex:
        for at in range(first, end, tick):
            if (a, at) in active and (b, at) in active:
                m.constraint([(active[a, at], 1), (active[b, at], 1)], hi=1)

    # Each successor needs a completed start choice from EVERY incoming edge.
    # Distinct incoming and outgoing events allow A1 -> B1 -> A2.
    durations = {(o["id"], s["id"]): s["minutes"] for o in data["orders"] for s in o["steps"]}
    for o in data["orders"]:
        for s in o["steps"]:
            node = o["id"], s["start"]
            for source in [node] + dependencies[node]:
                for pred in incoming[source]:
                    for t, x in starts[o["id"], s["id"]].items():
                        possible = [(p, 1) for a, p in starts[pred].items()
                                    if a + durations[pred] <= t]
                        m.constraint(possible + [(x, -1)], lo=0)

    def read_solution(values):
        rows = []
        for key, options in starts.items():
            for start, x in options.items():
                if values[x] <= .5:
                    continue
                roster = defaultdict(list)
                for y, trade, wid in crew[x]:
                    if values[y] > .5:
                        roster[trade].append(wid)
                rows.append(dict(order=key[0], step=key[1], begin=start,
                                 finish=start + durations[key], crew=dict(roster)))
        rows.sort(key=lambda r: (r["begin"], r["order"], r["step"]))
        issues = check_schedule(data, rows)
        if issues:
            raise RuntimeError("整数解复核失败 " + str(issues))
        return rows

    return m, choose, finish, costs, read_solution


def optimize(data, *, seconds=10, compare=True):
    """Solve one complete short-shift subproblem. Per solve time cap, in seconds.

    A dominant radix is computed from each finite lower-tier range; no business
    preference weight can trade a P1 for any number of P2s.
    """
    then = perf_counter()
    pre, _ = prepare_short(data)
    if pre["errors"]:
        return dict(status="invalid", errors=pre["errors"], blocked=pre["blocked"],
                    missing_required=pre["missing_required"])
    data = normalize(pre["data"])
    m, choose, finish, costs, read = _build(data)
    for oid in pre["required"]:
        m.lb[choose[oid]] = 1
    first = np.zeros(len(m.lb))
    levels = {p: [choose[o["id"]] for o in data["orders"] if o["priority"] == p]
              for p in ("P1", "P2")}
    seats = sum(sum(s["crew"].values()) for o in data["orders"] for s in o["steps"])
    time_scale = 1 + seats * max(costs.values(), default=0)
    order_scale = (data["window"] + 1) * time_scale
    first[finish] = time_scale
    for y, cost in costs.items():
        first[y] = cost
    first[levels["P2"]] = -order_scale
    first[levels["P1"]] = -order_scale * (len(levels["P2"]) + 1)
    main = m.run(first, seconds)
    out = dict(variables=len(m.lb), constraints=len(m.low),
               primary_seconds=perf_counter() - then, solver_message=str(main.message))
    if main.status == 2:
        return dict(out, status="infeasible")
    if main.status not in (0, 1) or main.x is None:
        return dict(out, status="unknown")
    primary = read(main.x)
    score = metrics(data, primary)
    expected = (score["resume"] - data["restart"]) * time_scale + score["cost"]
    expected -= (score["p1"] * (len(levels["P2"]) + 1) + score["p2"]) * order_scale
    if abs(first @ main.x - expected) > .01 and main.status == 0:
        raise RuntimeError("主目标独立复算不一致")
    out.update(primary=primary, status="optimal" if main.status == 0 else "feasible",
               primary_gap=getattr(main, "mip_gap", None))
    if not compare:
        return out

    then = perf_counter()
    for p, variables in levels.items():
        count = score[p.lower()]
        m.constraint([(v, 1) for v in variables], count, count)
    m.ub[finish] = min(m.ub[finish], score["resume"] - data["restart"] + data["tolerance"])
    second = np.zeros(len(m.lb))
    second[finish] = 1
    for y, cost in costs.items():
        second[y] = cost * (data["window"] + 1)
    other = m.run(second, seconds)
    if other.status == 2:
        raise RuntimeError("综合模型拒绝主方案，请检查容差和分层约束")
    candidate = read(other.x) if other.status in (0, 1) and other.x is not None else primary
    adjusted = metrics(data, candidate)
    if ((adjusted["p1"], adjusted["p2"]) != (score["p1"], score["p2"])
            or adjusted["resume"] > score["resume"] + data["tolerance"]):
        raise RuntimeError("综合方案改变层级或超出主目标容差")
    if other.status == 0:
        expected = adjusted["cost"] * (data["window"] + 1) + adjusted["resume"] - data["restart"]
        if abs(second @ other.x - expected) > .01:
            raise RuntimeError("综合目标独立复算不一致")
    if (adjusted["cost"], adjusted["resume"]) >= (score["cost"], score["resume"]):
        candidate = primary
    out.update(balanced=candidate, balanced_seconds=perf_counter() - then,
               balanced_source="primary_fallback" if other.x is None or other.status not in (0, 1) else "solver",
               balanced_message=str(other.message),
               balanced_status="optimal" if other.status == 0 and main.status == 0 else "feasible")
    return out
