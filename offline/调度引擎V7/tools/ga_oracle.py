"""Exhaustive audit of small single-site GA transfers. No solver is called on replay."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
from itertools import combinations, product
import json
from pathlib import Path
from random import Random

OUT = Path(__file__).resolve().parents[1] / "results" / "ga" / "oracle"
BUDGET = 48
SEEDS = (71, 122, 183)
SCENARIOS = (
    "离开人员库", "请假覆盖旧班段", "资格提前失效", "技能等级下降", "转为专门保驾",
    "工序换版并延长", "新增双分支汇合", "增加跨单搭接与互斥", "混合工种同场",
    "无人等待后续接", "必做无人合格", "窗口短于必要路径", "多能工占岗反例",
)
STAFF = SCENARIOS[:5]
STEPS = SCENARIOS[5:7] + SCENARIOS[8:10]


def _require(test, detail):
    if not test:
        raise AssertionError(detail)


def _fingerprint(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _row_key(r):
    crew = tuple(sorted((k, tuple(sorted(v))) for k, v in r["crew"].items()))
    return r["order"], r["step"], r["begin"], r["finish"], crew


def placement(rows):
    return tuple(sorted(_row_key(row) for row in rows))


def _export(key):
    return [dict(order=o, step=s, begin=a, finish=b, crew={t: list(ids) for t, ids in team})
            for o, s, a, b, team in key]


def _covers(intervals, start, stop):
    # Minute-by-minute, deliberately independent of the solvers' interval merging.
    return all(any(a <= t < b for a, b in intervals) for t in range(start, stop))


def _eligible(worker, trade, start, stop, window):
    if worker.get("reserve") or trade not in worker["trades"]:
        return False
    if any(a < stop and start < b for k in ("busy", "unavailable") for a, b in worker.get(k, [])):
        return False
    valid = worker.get("validity", {}).get(trade, [[0, window]])
    return (_covers(valid, start, stop)
            and _covers(worker.get("available", [[0, window]]), start, stop))


def _seat_cost(d, order, w, trade):
    weights = d.get("weights", {})
    result = 0
    if trade != w.get("main", trade):
        result += weights.get("secondary", 1)
    if order["standard"] not in w.get("history", []):
        result += weights.get("unfamiliar", 2)
        if w.get("team_history") is not None and order["standard"] not in w["team_history"]:
            result += weights.get("team", 1)
    return result


def _step_options(d, order, step):
    """Generate every feasible start and team combination, irrespective of preference."""
    window = d["window"]
    for a in range(0, window, d["tick"]):
        b = a + step["minutes"]
        if a < d["delivery"] or b > window - d["restart"]:
            continue
        slots = []
        for trade, n in step["crew"].items():
            level, minimum = step.get("grades", {}).get(trade, (0, 0))
            pool = [w for w in d["workers"] if _eligible(w, trade, a, b, window)]
            choices = []
            for workers in combinations(pool, n):
                if sum(w["trades"][trade] >= level for w in workers) < minimum:
                    continue
                ids = tuple(sorted(w["id"] for w in workers))
                cost = sum(_seat_cost(d, order, w, trade) for w in workers)
                choices.append((trade, ids, cost))
            slots.append(choices)
        for team in product(*slots):
            names = [wid for _, ids, _ in team for wid in ids]
            if len(set(names)) != len(names):
                continue
            crew = tuple(sorted((trade, ids) for trade, ids, _ in team))
            key = order["id"], step["id"], a, b, crew
            yield key, set(names), sum(cost for _, _, cost in team)


def _conflict(a, b, mutex):
    r, people, _ = a
    s, others, _ = b
    return (r[2] < s[3] and s[2] < r[3]
            and (bool(people & others) or frozenset((r[0], s[0])) in mutex))


def enumerate_legal(d, rows=None):
    """Exact schedule -> independent rank. Limited to the documented tiny benchmark family."""
    _scope(d)
    orders = {o["id"]: o for o in d["orders"]}
    steps = {(o["id"], s["id"]): s for o in d["orders"] for s in o["steps"]}
    mutex = {frozenset(pair) for pair in d.get("mutex", [])}
    required_rows = set(placement(rows)) if rows is not None else None
    options = []
    for order in orders.values():
        choices = [] if order["priority"] == "P0" else [()]
        pieces = [_step_options(d, order, step) for step in order["steps"]]
        if required_rows is not None:
            pieces = [[option for option in seq if option[0] in required_rows] for seq in pieces]
        for parts in product(*pieces):
            if any(_conflict(a, b, mutex) for a, b in combinations(parts, 2)):
                continue
            # Every incoming edge to a start node has to finish.
            if any(s["end"] == t["start"] and left[0][3] > right[0][2]
                   for s, left in zip(order["steps"], parts)
                   for t, right in zip(order["steps"], parts)):
                continue
            choices.append(parts)
        options.append(choices)

    legal = {}
    for chosen in product(*options):
        active = {oid for oid, parts in zip(orders, chosen) if parts}
        pieces = [item for group in chosen for item in group]
        if any(_conflict(a, b, mutex) for a, b in combinations(pieces, 2)):
            continue
        keys = tuple(sorted(row for row, _, _ in pieces))
        if required_rows is not None and set(keys) != required_rows:
            continue
        passed = True
        for dest, sid, start, _, _ in keys:
            for link in orders[dest].get("requires", []):
                if steps[dest, sid]["start"] != link["at"]:
                    continue
                prior = [end for orig, st, _, end, _ in keys if orig == link["order"]
                         and (link["node"] == "final" or steps[orig, st]["end"] == link["node"])]
                if not prior or max(prior) > start:
                    passed = False
        if not passed:
            continue
        count = Counter(orders[oid]["priority"] for oid in active)
        resume = max((r[3] for r in keys), default=d["delivery"]) + d["restart"]
        legal[keys] = (-count["P1"], -count["P2"], resume, sum(part[2] for part in pieces))
    return legal


def _scope(d):
    # Hours and travel are nonbinding by construction; reject other inputs rather than
    # pretending this enumeration models long shifts, overtime or staff substitutions.
    rules = d["rules"]
    _require(0 < d["window"] <= min(rules["max_work"], rules["rolling"], 240)
             and d["tick"] == 30 and len(d["workers"]) <= 4 and len(d["orders"]) <= 4
             and sum(len(o["steps"]) for o in d["orders"]) <= 6
             and not rules.get("night") and not d.get("events"),
             "outside exhaustive benchmark scope")
    for o in d["orders"]:
        _require(o.get("equipment", d["equipment"]) == d["equipment"]
                 and not o.get("briefing") and o["priority"] in ("P0", "P1", "P2"),
                 "unsupported location, briefing or priority")
    for w in d["workers"]:
        _require(not any(w.get(k) for k in ("busy", "shifts", "normal", "overtime")),
                 "outside short single-shift benchmark")


def _step(name, crew, start=1, end=2, minutes=30, **extra):
    return dict(id=name, crew=crew, start=start, end=end, minutes=minutes, **extra)


def _order(oid, priority, step):
    return dict(id=oid, standard="S" + oid, version="v1", priority=priority, steps=[step])


def _worker(name, trades, main, history):
    return dict(id=name, trades=trades, main=main, history=history,
                team_history=["SB", "SC"] if name == "Y" else [])


def case_pair(scenario, seed):
    """Create a released reference plan and a changed future plan. No future-data fitting."""
    rng = Random(seed)
    if scenario not in SCENARIOS:
        raise ValueError(scenario)
    margin = 30 if seed % 2 else 0
    orders = [_order("A", "P0", _step("a", {"钳": 1}, grades={"钳": [2, 1]})),
              _order("B", "P1", _step("b", {"焊": 1}, minutes=rng.choice((30, 60)))),
              _order("C", "P2", _step("c", {"钳": 1})),
              _order("D", "P2", _step("d", {rng.choice(("钳", "焊")): 1}))]
    workers = [_worker("X", {"钳": 3, "焊": 2}, "钳", ["SA"]),
               _worker("Y", {"钳": 2, "焊": 2}, "焊", ["SB"]),
               _worker("Z", {"钳": 1}, "钳", ["SC", "SD"])]
    if scenario == "多能工占岗反例":
        workers[1]["trades"] = {"钳": 2}
        workers[1]["main"] = "钳"
        orders[1]["steps"][0]["minutes"] = 30
    else:
        orders[1]["requires"] = [dict(order="A", at=1, node=2)]
    if seed == 183:
        workers[2]["available"] = [[30, 90], [90, 150]]
    old = dict(plan=f"PREV-{seed}", type="短班", plant="合成厂", unit="U", equipment="E",
               tick=30, delivery=margin, restart=margin, window=120 + margin * 2,
               orders=orders, workers=workers, mutex=[["C", "D"]],
               start_minute=480, rules=dict(max_work=240, rest=480, rolling=300,
                                          night=[], transfer=[10, 20, 30]),
               weights=dict(secondary=2, unfamiliar=3, team=1))
    d = deepcopy(old)
    d["plan"] = f"NEXT-{seed}"
    a, b, c, e = d["orders"]
    x = d["workers"][0]
    if scenario == STAFF[0]:
        d["workers"].pop(0)
    elif scenario == STAFF[1]:
        x["unavailable"] = [[margin, margin + 60]]
    elif scenario == STAFF[2]:
        x["validity"] = {"钳": [[0, margin + 15]]}
    elif scenario == STAFF[3]:
        x["trades"]["钳"] = 1
    elif scenario == STAFF[4]:
        x["reserve"] = True
    elif scenario == "工序换版并延长":
        a.update(version="v2", steps=[_step("a-new", {"钳": 1}, minutes=60)])
    elif scenario == "新增双分支汇合":
        a.update(version="v2", steps=[_step("a1", {"钳": 1}, 1, 3),
                                      _step("a2", {"焊": 1}, 1, 3, 60),
                                      _step("a3", {"钳": 1}, 3, 2)])
    elif scenario == "增加跨单搭接与互斥":
        a["requires"] = [dict(order="C", at=1, node="final")]
        b["requires"].append(dict(order="D", at=1, node=2))
        d["mutex"].append(["D", "A"])
    elif scenario == "混合工种同场":
        a.update(version="v2", steps=[_step("a-mixed", {"钳": 2, "焊": 1},
                                          grades={"钳": [2, 1]})])
    elif scenario == "无人等待后续接":
        a.update(version="v2", steps=[_step("a-pre", {"钳": 1}, 1, 3),
                                      _step("a-wait", {}, 3, 4, kind="wait"),
                                      _step("a-post", {"焊": 1}, 4, 2)])
    elif scenario == "必做无人合格":
        for w in d["workers"]:
            w["trades"]["钳"] = 1
    elif scenario == "窗口短于必要路径":
        d["window"] = 30 + margin * 2
        a["requires"] = [dict(order="C", at=1, node=2)]
    elif scenario == "多能工占岗反例":
        d["window"] = 30 + margin * 2
    for o in d["orders"]:
        o["id"] = "N" + o["id"]
        for dep in o.get("requires", []):
            dep["order"] = "N" + dep["order"]
    d["mutex"] = [["N" + u, "N" + v] for u, v in d["mutex"]]
    rng.shuffle(d["workers"])
    rng.shuffle(d["orders"])
    return old, d


def _truth(legal):
    if not legal:
        return dict(count=0, optimum=None, ties=0, witness=[])
    best = min(legal.values())
    winners = [key for key, score in legal.items() if score == best]
    return dict(count=len(legal), optimum=list(best), ties=len(winners), witness=_export(min(winners)))


def _run(scenario, seed):
    # Only this function may call either solver. The enumeration and replay are independent.
    from planner.exact import optimize
    from planner.memory_ga import _restore, clean, compare, solve, stamps
    from planner.rapid import MaskNetwork

    old, d = case_pair(scenario, seed)
    before = _fingerprint([old, d])
    truth = _truth(enumerate_legal(d))
    history = solve(old, seed=7531, evaluations=BUDGET)
    record = history["record"]
    _require(record and history["verified"], "missing verified parent")
    ref = optimize(d, compare=False, seconds=5)
    # Reconstruct the initial pinned subset separately, without patching the decoder.
    normalized = clean(d)
    _, _, pins = _restore(MaskNetwork(normalized), record, stamps(normalized))
    out = compare(d, record=record, seed=seed, evaluations=BUDGET)
    _require(before == _fingerprint([old, d]), "source mutation")
    comparison = out["comparison"]
    return dict(scenario=scenario, seed=seed, old=old, plan=d, truth=truth,
                history=record, pinned=pins, exact=ref, comparison=comparison,
                selected=dict(rows=out.get("rows"), score=out.get("score"), status=out["status"]))


def _ranked(d, rows, legal=None):
    if legal is None:
        legal = enumerate_legal(d, rows)
    key = placement(rows)
    _require(key in legal, "not a legal enumerated assignment: " + str(key))
    return list(legal[key])


def _score(d, rows, score, legal=None):
    rank = _ranked(d, rows, legal)
    selected = sorted({r["order"] for r in rows})
    expected = [-score["p1"], -score["p2"], score["resume"], score["cost"]]
    _require(score["selected"] == selected and rank == expected, "objective inconsistent with rows")
    people = {w for r in rows for ids in r["crew"].values() for w in ids}
    occupancy = Counter()
    for row in rows:
        seats = sum(len(ids) for ids in row["crew"].values())
        for minute in range(row["begin"], row["finish"]):
            occupancy[minute] += seats
    deferred = sorted(o["id"] for o in d["orders"] if o["id"] not in selected)
    _require(score["deferred"] == deferred and score["people"] == len(people)
             and score["person_minutes"] == sum(occupancy.values())
             and score["peak"] == max(occupancy.values(), default=0),
             "staffing or deferral inconsistent with rows")
    return rank


def audit(pair, *, reenumerate=False):
    """Rebuild the census if requested. Always recheck the named rows independently."""
    case, seed, d, old = (pair[k] for k in ("scenario", "seed", "plan", "old"))
    _require((old, d) == case_pair(case, seed), "scenario, seed or input drift")
    parent = pair["history"]
    _require(_fingerprint({k: v for k, v in parent.items() if k != "checksum"}) == parent["checksum"],
             "corrupt parent")
    _score(old, parent["rows"], parent["score"])
    saved = pair["truth"]
    legal = enumerate_legal(d) if reenumerate else None
    if reenumerate:
        _require(_truth(legal) == saved, "enumeration disagrees with archived optimum or counts")
    objective = saved["optimum"]
    exact = pair["exact"]
    if objective is None:
        _require(exact["status"] == "infeasible" and not saved["count"] and not saved["witness"],
                 "reference must prove infeasible when no lawful schedule exists")
    else:
        _require(0 < saved["ties"] <= saved["count"] and exact["status"] == "optimal",
                 "missing optimal reference or invalid counts")
        _require(_ranked(d, saved["witness"], legal) == objective, "invalid exhaustive witness")
        _require(_ranked(d, exact["primary"], legal) == objective, "MILP differs from exhaustive optimum")

    cmp = pair["comparison"]
    cold, warm = (cmp["runs"][mode] for mode in ("cold", "warm"))
    _require(cold["origin"] == warm["origin"] and cold["population"] == warm["population"]
             and cmp["total_attempts"] == 2 * BUDGET, "asymmetric comparison")
    memory = warm["memory"]
    _require(not cold["memory"]["used_for_search"] and memory["used_for_search"]
             and not memory["exact_reuse"] and cmp["history_applied"], "restart branch not exercised")
    pins = pair["pinned"]
    pinned_orders = {r["order"] for r in pins}
    _require(memory["pinned"] == len(pinned_orders) and memory["restored_steps"] == len(pins),
             "restart diagnostics do not match reconstructed seed")
    # A pin must be an old row with only its order id changed. Every retained order
    # must remain legal on the new plan, including its own necessary predecessors.
    old_keys = set(placement([dict(r, order="N" + r["order"]) for r in parent["rows"]]))
    _require(set(placement(pins)) <= old_keys, "seed did not come from archived rows")
    subset = dict(d, orders=[o for o in d["orders"] if o["id"] in pinned_orders],
                  mutex=[p for p in d["mutex"] if set(p) <= pinned_orders])
    _ranked(subset, pins)
    if case in STAFF or case in STEPS:
        old_row = next(r for r in parent["rows"] if r["order"] == "A")
        _require(old_row["crew"]["钳"] == ["X"] and old_row["step"] == "a",
                 "expected reference assignment is missing")
        _require(not {"NA", "NB"} & pinned_orders, "stale work or its dependent was pinned")
    ranks = {}
    for mode, result in cmp["runs"].items():
        _require(result["budget"] == result["attempts"] == BUDGET and result["seed"] == seed,
                 "mismatched run seed or budget")
        _require(not result["optimality_proven"], "a heuristic should not assert optimality")
        if not result["verified"]:
            _require(result["status"] == "unknown" and "rows" not in result and "score" not in result,
                     "unverified result has executable rows or claims infeasibility")
            continue
        _require(result["status"] == "feasible" and objective is not None,
                 "heuristic output for a proven infeasible instance")
        value = _score(d, result["rows"], result["score"], legal)
        _require(value >= objective, "result beats exhaustive optimum")
        ranks[mode] = value
    winner = min(ranks, key=lambda k: (ranks[k], k), default=None)
    _require(winner == cmp["winner"] and cmp["tie"] == (len(ranks) == 2 and
             ranks["cold"] == ranks["warm"]), "selection policy differs from independent ranking")
    selected = pair["selected"]
    if winner:
        _require(selected["rows"] == cmp["runs"][winner]["rows"]
                 and selected["score"] == cmp["runs"][winner]["score"]
                 and selected["status"] == "feasible", "wrong winner exported")
    else:
        _require(selected == dict(rows=None, score=None, status="unknown"), "unknown exported a plan")
    return dict(case=case, seed=seed, legal=saved["count"], optimum=objective,
                cold=ranks.get("cold"), warm=ranks.get("warm"), best=ranks.get(winner),
                winner=winner, pinned=len(pinned_orders))


def _summary(rows):
    feasible = [r for r in rows if r["optimum"] is not None]
    outcome = {}
    for mode in ("cold", "warm", "best"):
        verified = [r for r in feasible if r[mode] is not None]
        hits = sum(r[mode] == r["optimum"] for r in verified)
        outcome[mode] = dict(verified=len(verified), optimal_hits=hits,
                             priority_hits=sum(r[mode][:2] == r["optimum"][:2] for r in verified),
                             unknown=len(feasible) - len(verified),
                             nonoptimal=len(verified) - hits)
    return dict(pairs=len(rows), feasible=len(feasible), infeasible=len(rows) - len(feasible),
                legal_schedules=sum(r["legal"] for r in rows), exact_agreement=len(rows),
                rejected_old_worker=sum(r["case"] in STAFF for r in rows),
                rejected_old_step=sum(r["case"] in STEPS for r in rows),
                with_retained_seed_rows=sum(r["pinned"] > 0 for r in rows),
                hard_violations=0, better_than_enumeration=0, runs=outcome,
                budget_per_branch=BUDGET, seeds=list(SEEDS), cases=rows)


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8")


def _name(i, seed):
    return f"case-{i:02d}-{seed}.json"


def generate(root=OUT):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    rows, hashes = [], {}
    for i, case in enumerate(SCENARIOS, 1):
        for seed in SEEDS:
            obj = _run(case, seed)
            rows.append(audit(obj))
            name = _name(i, seed)
            hashes[name] = _fingerprint(obj)
            _write(root / name, obj)
    report = dict(_summary(rows), hashes=hashes)
    _write(root / "summary.json", report)
    return report


def replay(root=OUT, *, reenumerate=False):
    """No optimizer calls. Returns a compact checked summary for the acceptance runner."""
    root = Path(root)
    saved = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    rows, hashes = [], {}
    for i, case in enumerate(SCENARIOS, 1):
        for seed in SEEDS:
            name = _name(i, seed)
            obj = json.loads((root / name).read_text(encoding="utf-8"))
            hashes[name] = _fingerprint(obj)
            _require(obj["scenario"] == case and obj["seed"] == seed, "case file replaced")
            _require(hashes[name] == saved["hashes"][name], f"changed evidence {name}")
            rows.append(audit(obj, reenumerate=reenumerate))
    result = dict(_summary(rows), hashes=hashes)
    _require(result == saved, "summary differs from verified cases")
    return {k: v for k, v in result.items() if k not in ("cases", "hashes")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="小样本独立穷举与记忆搜索对照")
    parser.add_argument("--out", type=Path, default=OUT, help="写入或复验的归档目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true", help="仅校验归档明细及摘要，不调用求解器")
    mode.add_argument("--enumerate", action="store_true", help="重建合法解全集并复验归档，不调用求解器")
    args = parser.parse_args()
    if not (args.verify or args.enumerate):
        generate(args.out)
    print(json.dumps(replay(args.out, reenumerate=args.enumerate), ensure_ascii=False, indent=2))
