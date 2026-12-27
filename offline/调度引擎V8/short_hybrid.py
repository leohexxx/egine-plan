"""One deadline for semantic restart, evolutionary neighbourhood search and exact repair."""
from __future__ import annotations

from collections import defaultdict
from copy import copy
from math import exp
from time import perf_counter as now

import boot
import short_exact
from short_search import Space, choose, loss
from planner.memory_ga import _temporary, clean, digest, validate
from planner.qualification import qualified
from planner.reuse import diversified, retention_sets
from planner.scoring import metrics, penalty, rank
from planner.timeline import _night_until, audit_rows


def _signatures(d):
    """Distinguish the standard and its links, not the issued order or input position."""
    standard = {o["id"]: o["standard"] for o in d["orders"]}
    adjacency = defaultdict(set)
    for a, b in d.get("mutex", []):
        adjacency[a].add(standard[b])
        adjacency[b].add(standard[a])
    result = {}
    for o in d["orders"]:
        fields = {k: v for k, v in o.items() if k not in ("id", "plan", "steps", "requires")}
        links = sorted((standard[l["order"]], l["node"], l["at"]) for l in o.get("requires", []))
        steps = sorted(({k: v for k, v in s.items() if k != "plan"} for s in o["steps"]),
                       key=lambda s: s["id"])
        result[o["standard"]] = digest([fields, links, steps, sorted(adjacency[o["id"]])])
    return result


def _fits(d, workers, step, row):
    a, b = row["begin"], row["finish"]
    if a < d["delivery"] or b > d["window"] - d["restart"] or a % d["tick"]:
        return False
    if row["crew"] and not d.get("allow_night", True):
        origin, night = d.get("start_minute", 0), d["rules"]["night"]
        if _night_until(origin + b, night) > _night_until(origin + a, night):
            return False
    for trade, ids in row["crew"].items():
        level, count = step.get("grades", {}).get(trade, (0, 0))
        for wid in ids:
            w = workers.get(wid)
            if not w or not qualified(w, trade, a, b):
                return False
            if not any(x <= a and b <= y for x, y in w["available"]):
                return False
        if sum(workers[wid]["trades"][trade] >= level for wid in ids) < count:
            return False
    return True


def _restore(d, record, stats):
    old = record["case_data"]
    if (record.get("briefings") or not isinstance(record.get("rows"), list)
            or record["input"] != digest(old)):
        stats["memory_reason"] = "旧记录输入不匹配或含交底"
        return []
    keys = ("plant", "unit", "type", "equipment", "category")
    if (any(d.get(k) != old.get(k) for k in keys) or
            (not all(d.get(k) for k in ("plant", "unit", "type")) and
             not (d.get("plan") and d["plan"] == old.get("plan")))):
        stats["memory_reason"] = "机组、设备或检修类型不匹配"
        return []
    if _temporary(old) or _temporary(d):
        stats["memory_reason"] = "含当次临时例外"
        return []
    if validate(old, record["rows"]):
        stats["memory_reason"] = "旧方案未通过原输入复核"
        return []
    previous, current = _signatures(old), _signatures(d)
    orders = {o["id"]: o for o in d["orders"]}
    by_standard = {o["standard"]: o["id"] for o in d["orders"]}
    mapping = {o["id"]: by_standard[o["standard"]] for o in old["orders"]
               if previous[o["standard"]] == current.get(o["standard"])}
    stats["memory_matched"] = len(mapping)
    workers = {w["id"]: w for w in d["workers"] if not w.get("reserve")}
    steps = {(o["id"], s["id"]): s for o in d["orders"] for s in o["steps"]}
    grouped, invalid = defaultdict(list), set()
    for row in record["rows"]:
        oid = mapping.get(row["order"])
        if oid is None:
            continue
        if not _fits(d, workers, steps[oid, row["step"]], row):
            invalid.add(oid)
        grouped[oid].append(dict(order=oid, step=row["step"], begin=row["begin"],
                                 finish=row["finish"], crew={k: list(v) for k, v in row["crew"].items()}))

    def safe_subset(allowed):
        # Retain an order only when every prerequisite it needs is also retained.
        while True:
            drop = {k for k in allowed if any(l["order"] not in allowed
                                             for l in orders[k].get("requires", []))}
            if not drop:
                break
            allowed -= drop
        if not allowed:
            return []
        rows = [r for oid in sorted(allowed) for r in grouped[oid]]
        partial = dict(d, orders=[o for o in d["orders"] if o["id"] in allowed],
                       mutex=[pair for pair in d.get("mutex", []) if set(pair) <= allowed])
        return rows if not validate(partial, rows, required=allowed) else []

    valid = set(grouped) - invalid
    kept = safe_subset(valid)
    if not kept and valid:
        # A changed shift or old duty may invalidate cumulative hours while the
        # individual interval still fits. Release the affected people and retry.
        old_staff = {w["id"]: w for w in old["workers"]}
        changed = {wid for wid, w in workers.items() if old_staff.get(wid) != w}
        affected = {k for k in valid for row in grouped[k]
                    if any(changed.intersection(ids) for ids in row["crew"].values())}
        if affected:
            kept = safe_subset(valid - affected)
    stats["memory_eligible"] = len({r["order"] for r in kept})
    stats["memory_released"] = len({r["order"] for r in record["rows"]}) - stats["memory_eligible"]
    stats["memory_reason"] = "已按当前输入复核可保留子集" if kept else "无可整单保留的旧安排"
    return kept


def _metric_keys(m, objective):
    time = rank(m)
    secondary = "people" if objective == "time" else objective
    other = (*time[:2], m[secondary], m["cost"])
    return (time, other) if objective == "time" else (other, time)


def _night_filter(net):
    """Tighten the fresh network's shared start masks. Unstaffed waits consume no slot."""
    d = net.data
    if d.get("allow_night", True):
        return
    origin = d.get("start_minute", 0)
    night = d["rules"]["night"]
    cumulative = [_night_until(origin + t * net.tick, night) for t in range(net.end + 1)]
    seen = set()
    for key, slots in net.roles.items():
        for _, _, fit, _ in slots:
            if id(fit) in seen:
                continue
            seen.add(id(fit))
            for t in range(net.first, net.end - net.duration[key] + 1):
                if cumulative[t + net.duration[key]] > cumulative[t]:
                    fit[t] = 0


def _level_neutral(net):
    """Coalesce only equal-cost strata, retaining every V7 grade/time eligibility mask."""
    out = copy(net)
    out.roles = {}
    tiers = {}
    for k, slots in net.roles.items():
        result = []
        for count, trade, fit, pref in slots:
            stamp = (k[0], trade)
            if stamp not in tiers:
                # Every V7 preference stratum is homogeneous on grade and penalty.
                grouped = defaultdict(int)
                for mask in pref:
                    name = net.names[(mask & -mask).bit_length() - 1]
                    cost = penalty(net.data, net.orders[k[0]], net.workers[name], trade)
                    grouped[cost] |= mask
                tiers[stamp] = tuple(grouped[c] for c in sorted(grouped))
            result.append((count, trade, fit, tiers[stamp]))
        out.roles[k] = result
    return out


def _normal_only(net):
    """Try a restricted, zero-overtime seed. The unrestricted network remains available."""
    out = copy(net)
    out.roles = {}
    eligible = {}
    for k, slots in net.roles.items():
        result = []
        for count, trade, fit, pref in slots:
            if id(fit) not in eligible:
                normal = [0] * net.end
                for wid, w in net.workers.items():
                    spans = w.get("normal", w["available"])
                    if w.get("shifts"):
                        spans = [p for shift, periods in w["shifts"].items()
                                 if not w.get("shift") or w["shift"] == shift for p in periods]
                    for a, b in spans:
                        for t in range(max(net.first, -(-a // net.tick)),
                                       min(net.end, b // net.tick) - net.duration[k] + 1):
                            normal[t] |= net.bit[wid]
                eligible[id(fit)] = [mask & ref for mask, ref in zip(fit, normal)]
            result.append((count, trade, eligible[id(fit)], pref))
        out.roles[k] = result
    return out


def _paired(space):
    """Favour mutex partners that can fit together. Order later work by descending span."""
    n = space.net
    ready = [k for k, before in n.pred.items() if not before]
    remaining = {k: len(before) for k, before in n.pred.items()}
    finish, span = {}, defaultdict(int)
    for k in ready:
        t = n.duration[k] + max((finish[p] for p in n.pred[k] if k[0] == p[0]), default=0)
        finish[k] = t
        span[k[0]] = max(span[k[0]], t)
        for after in n.succ[k]:
            remaining[after] -= 1
            if remaining[after] == 0:
                ready.append(after)
    width = max(1, n.end - n.first)
    genes = space.start(1)
    for k in space.orders:
        size = min(1., span[k] / width)
        if any(span[k] + span[other] <= width for other in n.mutex[k]):
            priority = .1
        elif n.mutex[k]:
            priority = .7 + .25 * size
        else:
            priority = .6 - .35 * size
        genes[n.oid[k]] = priority + space.rng.random() * .1 / width
    # A longest internal path occupies that many distinct slots. Two mutex
    # paths with a larger total cannot both fit. Charge at most one missing P1
    # per disjoint pair of P0/P1 jobs, ignoring all other restrictions.
    counted = set()
    exclusions = 0
    for a, b in n.data.get("mutex", []):
        levels = {n.orders[a]["priority"], n.orders[b]["priority"]}
        if ("P1" in levels and "P2" not in levels and span[a] + span[b] > width
                and a not in counted and b not in counted):
            exclusions += 1
            counted.update((a, b))
    possible = sum(o["priority"] == "P1" for o in n.orders.values())
    return genes, possible - exclusions


def _focus(space, rows, size, p1_met=False):
    """Bring back a deferred priority order and explicitly make room for it."""
    active = {r["order"] for r in rows}
    net = space.net
    missing = [k for k in space.orders if k not in active
               and (not p1_met or net.orders[k]["priority"] == "P2")]
    if not missing:
        return space.subproblem(rows, choose(space.rng, space.destroy), size)
    level = min(net.orders[k]["priority"] for k in missing)
    eligible = [k for k in missing if net.orders[k]["priority"] == level]
    eligible.sort(key=lambda k: (space.work[k], space.rng.random()))
    target = space.rng.choice(eligible[:max(1, len(eligible) // 2)])
    free = {target}
    todo = [target]
    while todo:
        more = net.ancestors[todo.pop()] - active - free
        todo.extend(sorted(more))
        free.update(more)
    trades = {t for k in free for t in space.deduct[k]}
    related = {other for k in free for other in space.adj[k]}
    blockers = sorted(active, key=lambda k: (k not in related, not trades.intersection(space.deduct[k]),
                                             net.orders[k]["priority"] != "P2", space.rng.random()))
    free.update(blockers[:max(1, size - len(free))])
    return free


def _hint(space, pins):
    n = space.net
    genes = [0.0] * n.length
    boundary = max(1, n.data["window"] + 1)
    by_order = defaultdict(list)
    for row in pins:
        oid = row["order"]
        genes[n.sid[oid, row["step"]]] = row["begin"] / boundary
        by_order[oid].append(row["begin"])
    for oid in space.orders:
        genes[n.oid[oid]] = min(by_order[oid]) / boundary if oid in by_order else 0.99
    return genes


class _Session:
    def __init__(self, d, seed, deadline, emit, objective):
        self.d, self.seed, self.deadline = d, seed, deadline
        self.emit, self.objective = emit, objective
        self.stats = dict(memory_reused=0, memory_matched=0, memory_eligible=0, memory_released=0,
                          memory_reason="未提供历史方案", phase_seconds={}, attempts=0, checks=0,
                          rejected=0, crossovers=0, repairs=0, exact_calls=0, exact_improved=0,
                          exact_log=[], emitted=0, alternatives=0, first_seconds=None,
                          objective=objective, optimality_proven=False)
        self.best = self.alternative = None
        self.front = set()
        self.pins = []

    def offer(self, rows, phase, *, pinned=0, extra=None):
        """No unverified, late or noncompetitive rows are passed to the controller."""
        if rows is None or now() >= self.deadline:
            return None
        m = metrics(self.d, rows)
        if self.objective == "overtime":
            audit = audit_rows(self.d, rows)
            if not audit["ok"] or audit["warnings"]:
                self.stats["rejected"] += 1
                self.stats["last_rejection"] = str((audit["errors"] + audit["warnings"])[0])[:150]
                return None
            m["overtime"] = audit["totals"]["overtime"]
        key, other = _metric_keys(m, self.objective)
        first = self.best is None or key < self.best[0]
        secondary = self.alternative is None or other < self.alternative
        shape = (m["people"], m["resume"], m["cost"], m.get("overtime", 0))
        extra_option = (not first and key[:2] == self.best[0][:2] and
                        self.stats["alternatives"] < 5 and
                        not any(all(x <= y for x, y in zip(s, shape)) for s in self.front))
        if not (first or secondary or extra_option or pinned):
            return key
        errors = validate(self.d, rows)
        self.stats["checks"] += 1
        if errors:
            self.stats["rejected"] += 1
            self.stats["last_rejection"] = str(errors[0])[:150]
            return None
        if now() >= self.deadline:
            return None
        if pinned:
            self.stats["memory_reused"] = max(self.stats["memory_reused"], pinned)
        if first and (self.best is None or key[:2] < self.best[0][:2]):
            self.front.clear()
        if first:
            self.best = key, rows
        if secondary:
            self.alternative = other
        if first or secondary or extra_option:
            self.front.add(shape)
            self.stats["emitted"] += 1
            if not first:
                self.stats["alternatives"] += 1
            if self.stats["first_seconds"] is None:
                self.stats["first_seconds"] = now() - self.start
            meta = dict(phase=phase, rank=list(key), people=m["people"], verified=True,
                        business_verified=bool(self.d.get("rules")), alternative=not first,
                        memory_reused=pinned)
            if extra:
                meta.update(extra)
            self.emit(rows, [], meta)
        return key

    def decode(self, net, genes, phase, pins=(), inherited=0):
        if now() >= self.deadline:
            return None
        self.stats["attempts"] += 1
        rows = net.decode(genes, pins)
        key = self.offer(rows, phase, pinned=inherited)
        # Noncompetitive decodes can guide mutation only. The accepted incumbent
        # always comes from the fully checked path in offer().
        return None if key is None else (key, genes, rows)

    def initial(self):
        space = self.space
        n = space.net
        self.specialist = diversified(n, "specialist")
        self.neutral = _level_neutral(n)
        self.normal = _normal_only(n) if self.objective == "overtime" else None
        self.pool = []
        if self.pins:
            genes = _hint(space, self.pins)
            layers = retention_sets(n, self.pins)
            for subset, pins in layers[:3]:
                if now() >= self.search_end:
                    break
                result = self.decode(self.neutral, genes, "memory_repair", pins, len(subset))
                if result:
                    self.pool.append(result)
                    break
        seeds = []
        if self.normal:
            seeds.append(("normal_seed", self.normal, space.start(0)))
        paired, upper = _paired(space)
        self.stats["p1_upper_bound"] = upper
        seeds.extend([("paired_neutral", self.neutral, paired), ("paired_grade", n, paired),
                      ("cold_sgs", n, space.start(0)), ("specialist", self.specialist, space.start(1)),
                      ("random_seed", self.neutral, space.start(2))])
        choices = []
        for mode, net, genes in seeds:
            if now() >= self.search_end and self.best:
                break
            result = self.decode(net, genes, mode)
            if result:
                self.pool.append(result)
                choices.append((result[0], mode, net))
        self.preferred = self.neutral
        if choices:
            _, label, self.preferred = min(choices, key=lambda v: v[0])
            self.stats["preferred_seed"] = label
            self.stats["seed_ranks"] = {k: list(v) for v, k, _ in choices}
        self.explore = [n, self.neutral, self.specialist]
        if self.normal:
            self.explore.append(self.normal)
        self.pool.sort(key=lambda row: row[0])

    def evolve(self):
        space, pool = self.space, self.pool
        current = pool[0] if pool else None
        iteration = 0
        while now() < self.search_end:
            iteration += 1
            prior = self.best[0] if self.best else None
            net = space.rng.choice(self.explore) if iteration % 5 == 0 else self.preferred
            op = how = None
            if len(pool) < 2 or iteration % 17 == 0:
                genes = space.start(iteration + 2)
                candidate = self.decode(net, genes, "diversify")
            else:
                genes = space.cross(pool)
                self.stats["crossovers"] += 1
                if iteration % 4 == 0:
                    candidate = self.decode(net, genes, "ga_cross")
                else:
                    op, how = choose(space.rng, space.destroy), choose(space.rng, space.repair)
                    adjusted, locked = space.destroy_repair(current[2], genes, op, how)
                    self.stats["repairs"] += 1
                    candidate = self.decode(net, adjusted, "ga_alns", locked)
            take = False
            if candidate:
                pool.append(candidate)
                pool.sort(key=lambda entry: entry[0])
                del pool[18:]
                take = current is None or candidate[0] <= current[0]
                if not take and self.objective == "time":
                    temperature = max(0.01, (self.search_end - now()) / self.budget)
                    take = space.rng.random() < exp(-loss(candidate[0], current[0], space.net) / temperature)
                if take:
                    current = candidate
            if op:
                improved = self.best and (prior is None or self.best[0] < prior)
                space.reward(op, how, 10 if improved else 2 if take else 0.4)
            if iteration % 31 == 0 and pool:
                current = pool[0]
        self.stats["operators"] = dict(space.stats)

    def refine(self):
        """Global when small, otherwise alternate exact free subsets and keep the rest."""
        space = self.space
        total = len(space.orders)
        minimum = max(.035, min(.42, total * .0004))
        turn = 0
        while self.deadline - now() > minimum and turn < 16:
            baseline = self.best
            rows = baseline[1] if baseline else None
            free = None
            if total > 40 and baseline:
                size = min(10, max(4, 1400 // total + turn % 3))
                if turn % 2 == 0:
                    free = _focus(space, rows, size, -baseline[0][0] == self.stats["p1_upper_bound"])
                else:
                    free = space.subproblem(rows, choose(space.rng, space.destroy), size)
            elif turn >= 2:
                break
            method = ("MIP", "CP")[turn % 2] if 10 < total <= 40 else ("CP", "MIP")[turn % 2]
            start = now()
            left = self.deadline - start
            if free is None:
                seconds = .62 * left if turn == 0 else left
            else:
                seconds = max(minimum * 2.5, min(2.4, .11 * self.budget))
                if 0 < left - seconds < minimum * 1.4:
                    seconds = left
            if left <= minimum:
                break
            end = min(self.deadline, start + seconds)

            def receive(candidate, briefs, information):
                if not briefs and now() < end:
                    self.offer(candidate, "exact_" + method.lower(),
                               extra={k: information[k] for k in ("mode", "scope", "seed_source",
                                      "fallback_only") if k in information})

            self.stats["exact_calls"] += 1
            result = short_exact.run(self.d, method, self.seed + turn, end, receive,
                                     incumbent=rows, free=free)
            improved = bool(self.best and (not baseline or self.best[0] < baseline[0]))
            self.stats["exact_improved"] += int(improved)
            log = {k: result[k] for k in ("method", "mode", "scope", "free_orders", "status",
                   "raw_status", "reason", "variables", "seconds", "solver_seconds", "rejected",
                   "neighborhood_optimal", "optimality_proven", "seed_source", "fallback_only")
                   if k in result}
            log["improved"] = improved
            self.stats["exact_log"].append(log)
            turn += 1
            if result["optimality_proven"] and self.best:
                if self.objective == "time":
                    value = sum(x * y for x, y in zip(self.best[0], result["radix"]))
                    self.stats["optimality_proven"] = value == result["objective"]
                break
            if result["status"] == "infeasible" and result["scope"] == "global":
                self.stats["infeasibility_proven"] = True
                break


def _unchanged(pins, rows):
    def by_order(items):
        mapped = defaultdict(dict)
        for r in items:
            mapped[r["order"]][r["step"]] = (r["begin"], r["finish"],
                                              {k: sorted(v) for k, v in r["crew"].items()})
        return mapped
    actual = by_order(rows)
    return sum(actual.get(k) == v for k, v in by_order(pins).items())


def run(data, seed, deadline, emit, record=None, objective="time"):
    """Search one short shift. deadline is an absolute perf_counter timestamp."""
    start = now()
    if objective not in ("time", "people", "overtime"):
        raise ValueError("短班目标仅支持 time、people 和 overtime")
    if objective == "overtime" and not data.get("rules"):
        raise ValueError("加班目标必须提供工时规则")
    session = _Session(data, seed, deadline, emit, objective)
    session.start = start
    session.budget = max(0., deadline - start)
    stats = session.stats
    stats.update(budget=session.budget, status="unknown", memory_final=0)
    last = start

    def finish(name):
        nonlocal last
        t = now()
        stats["phase_seconds"][name] = t - last
        last = t

    if now() < deadline:
        # Apply the V7 entry guard even if a caller accidentally supplied raw input.
        session.d = clean(data)
    finish("prepare")
    if record and now() < deadline:
        try:
            session.pins = _restore(session.d, record, stats)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
            stats["memory_reason"] = "旧输入无法复核 " + str(exc)[:100]
        if session.pins:
            retained = {r["order"] for r in session.pins}
            if all(o["priority"] != "P0" or o["id"] in retained for o in session.d["orders"]):
                session.offer(session.pins, "memory_seed", pinned=len(retained))
    finish("history")
    if now() < deadline:
        session.space = Space(session.d, seed)
        _night_filter(session.space.net)
        n = len(session.space.orders)
        share = min(.30 * session.budget, .18 if n <= 10 else 1.) if n <= 40 else .72 * session.budget
        if objective != "time":
            share = .82 * session.budget
        session.search_end = min(deadline, max(start + share, now() + .1 * (deadline - now())))
        session.initial()
    finish("initial")
    if now() < deadline:
        session.evolve()
    finish("ga_alns")
    if now() < deadline:
        session.refine()
    finish("exact")
    if session.best:
        stats.update(status="optimal" if stats["optimality_proven"] else "feasible",
                     final_rank=list(session.best[0]), business_verified=bool(session.d.get("rules")))
        stats["p1_upper_met"] = -session.best[0][0] == stats.get("p1_upper_bound")
        if session.pins:
            stats["memory_final"] = _unchanged(session.pins, session.best[1])
    elif stats.get("infeasibility_proven"):
        stats["status"] = "infeasible"
    stats["elapsed"] = now() - start
    return stats
