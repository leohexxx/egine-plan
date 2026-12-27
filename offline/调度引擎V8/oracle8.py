"""Exhaustively audit both V8 starts on the frozen, tiny V7 change cases.

The reference search below does not import a scheduler, verifier or scoring function.
Only _run_sample invokes the hybrid scheduler. Replay reads no live solver state.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from graphlib import TopologicalSorter
from hashlib import sha256
from itertools import combinations, product
import json

from boot import ROOT, V7

SAMPLES = V7 / "results" / "ga" / "oracle"
BASELINE = ROOT.parent / "baseline" / V7.name / "results" / "ga" / "oracle"
OUTPUT = ROOT / "evidence" / "oracle.json"
SECONDS = .30
CORE = 4
MODES = ("cold", "warm")


def _check(test, message):
    if not test:
        raise AssertionError(message)


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def _load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _key(rows):
    return tuple(sorted((r["order"], r["step"], r["begin"], r["finish"],
                         tuple(sorted((t, tuple(sorted(names))) for t, names in r["crew"].items())))
                        for r in rows))


def _minutes(spans):
    return {t for a, b in spans for t in range(a, b)}


def _options(d, order, step):
    """Enumerate starts then inject distinct people into the trade slots."""
    rates = d["weights"]
    entire = [[0, d["window"]]]
    workers = d["workers"]
    for a in range(0, d["window"], d["tick"]):
        b = a + step["minutes"]
        if a < d["delivery"] or b > d["window"] - d["restart"]:
            continue
        minutes = set(range(a, b))
        groups = []
        for trade, size in sorted(step["crew"].items()):
            candidates = []
            for w in workers:
                if w.get("reserve") or trade not in w["trades"]:
                    continue
                free = _minutes(w.get("available", entire)) - _minutes(w.get("unavailable", []))
                free &= _minutes(w.get("validity", {}).get(trade, entire))
                if minutes <= free:
                    candidates.append(w)
            grade, minimum = step.get("grades", {}).get(trade, [0, 0])
            eligible = []
            for group in combinations(candidates, size):
                if sum(w["trades"][trade] >= grade for w in group) >= minimum:
                    eligible.append((trade, group))
            groups.append(eligible)
        for crew in product(*groups):
            people = [w["id"] for _, group in crew for w in group]
            if len(set(people)) != len(people):
                continue
            cost = 0
            for trade, group in crew:
                for w in group:
                    if w["main"] != trade:
                        cost += rates["secondary"]
                    if order["standard"] not in w["history"]:
                        cost += rates["unfamiliar"]
                        if order["standard"] not in w["team_history"]:
                            cost += rates["team"]
            team = tuple((trade, tuple(sorted(w["id"] for w in group))) for trade, group in crew)
            yield a, b, team, set(people), cost


def census(d):
    """All feasible named schedules, indexed by canonical order/step/crew placement."""
    _check(d["tick"] == 30 and len(d["orders"]) <= 4 and len(d["workers"]) <= 4
           and 0 < d["window"] <= min(240, d["rules"]["max_work"], d["rules"]["rolling"])
           and not d["rules"]["night"] and not d.get("experience_weights")
           and not any(w.get(k) for w in d["workers"] for k in ("busy", "normal", "shifts", "overtime"))
           and all(o.get("equipment", d["equipment"]) == d["equipment"] and not o.get("briefing")
                   for o in d["orders"]), "输入超出小样穷举范围")
    orders = {o["id"]: o for o in d["orders"]}
    steps = {(oid, s["id"]): s for oid, o in orders.items() for s in o["steps"]}
    _check(len(steps) <= 6, "超出工序上限")
    incoming = defaultdict(set)
    for k, s in steps.items():
        incoming[k[0], s["end"]].add(k)
        incoming[k[0], "final"].add(k)
    pred = {}
    domain = {}
    for k, s in steps.items():
        o = orders[k[0]]
        earlier = set(incoming[k[0], s["start"]])
        for dep in o.get("requires", []):
            if s["start"] == dep["at"]:
                earlier.update(incoming[dep["order"], dep["node"]])
        pred[k] = earlier
        domain[k] = list(_options(d, o, s))
    sequence = list(TopologicalSorter(pred).static_order())
    exclude = {(a, b) for pair in d["mutex"] for a, b in (pair, pair[::-1])}
    required = {oid for oid, o in orders.items() if o["priority"] == "P0"}
    optional = sorted(orders.keys() - required)
    census_rows = {}
    assigned = {}

    def visit(i, cost):
        if i == len(queue):
            chosen = tuple(sorted((o, s, a, b, crew) for (o, s), (a, b, crew, _) in assigned.items()))
            resume = max((v[1] for v in assigned.values()), default=d["delivery"]) + d["restart"]
            census_rows[chosen] = (p1, p2, resume, cost)
            return
        key = queue[i]
        earliest = max((assigned[p][1] for p in pred[key]), default=d["delivery"])
        for a, b, crew, names, fee in domain[key]:
            if a < earliest:
                continue
            if any(a < last and first < b and (names & used or (key[0], prior[0]) in exclude)
                   for prior, (first, last, _, used) in assigned.items()):
                continue
            assigned[key] = a, b, crew, names
            visit(i + 1, cost + fee)
            del assigned[key]

    # Enumerate only complete orders. Within a subset, visit operations in a
    # topological order and prune as soon as a conflict is visible.
    for n in range(len(optional) + 1):
        for chosen in combinations(optional, n):
            scope = required.union(chosen)
            if any(dep["order"] not in scope for oid in scope for dep in orders[oid].get("requires", [])):
                continue
            queue = [k for k in sequence if k[0] in scope]
            p1, p2 = (-sum(orders[o]["priority"] == tag for o in scope) for tag in ("P1", "P2"))
            visit(0, 0)
    return census_rows


def _samples():
    hashes = _load(SAMPLES / "summary.json")["hashes"]
    expected = [f"case-{i:02d}-{seed}.json" for i in range(1, 14) for seed in (71, 122, 183)]
    _check(set(expected) == set(hashes), "历史样本清单变化")
    for name in expected:
        item = _load(SAMPLES / name)
        _check(_hash(item) == hashes[name], name + " V7 样本校验失败")
        if BASELINE.is_dir():
            _check(item == _load(BASELINE / name), name + " 与基线内容不同")
        yield name, item


def _run_sample(obj, warm):
    from hybrid import solve

    events = []

    def progress(event, rows, briefings):
        _check(not briefings, "小样不应生成交底")
        events.append(dict(at=event["at"], phase=event["source"], rank=event["rank"], rows=rows))

    history = {"v7_data": obj["old"], "v7_record": obj["history"]} if warm else None
    result = solve(obj["plan"], seed=obj["seed"], objective="time", tolerance=0, seconds=SECONDS,
                   history=history, keep_memory=False, progress=progress)
    _check(not result.get("solver_error"), "V8 求解异常")
    st = result.get("stats", {})
    primary = result.get("primary")
    if primary:
        _check(not primary["briefings"] and _key(primary["rows"]) == _key(result["balanced"]["rows"]),
               "零容差方案不一致")
    return dict(status=result["status"], verified=result["verified"],
                business_verified=result["business_verified"], history=result["history"],
                reused=st.get("memory_reused", 0), preserved=st.get("memory_final", 0),
                proof=result["optimality_proven"], solver_status=st.get("status"),
                infeasibility_proven=st.get("infeasibility_proven", False),
                rank=primary["rank"] if primary else None,
                source=primary["source"] if primary else None,
                primary_at=primary["at"] if primary else None,
                exact_calls=st.get("exact_calls", 0), exact_improved=st.get("exact_improved", 0),
                elapsed=result["elapsed"], accepted=events)


def _inspect(name, obj, runs):
    legal = census(obj["plan"])
    best = min(legal.values(), default=None)
    optimum = list(best) if best else None
    ties = sum(v == best for v in legal.values())
    truth = obj["truth"]
    _check((len(legal), optimum, ties) == (truth["count"], truth["optimum"], truth["ties"]),
           name + " 独立枚举与归档不一致")
    old = obj["selected"]
    old_rank = None
    if old["rows"]:
        old_rank = list(legal[_key(old["rows"])])
        score = old["score"]
        _check(old_rank == [-score["p1"], -score["p2"], score["resume"], score["cost"]],
               name + " 旧版归档打分不匹配")
    for mode in MODES:
        trial = runs[mode]
        _check(trial["history"] == ("cold" if mode == "cold" else "changed"), name + " 记忆分支错误")
        events = trial["accepted"]
        for step in events:
            _check(0 <= step["at"] <= SECONDS, name + " 超时验收")
            match = legal.get(_key(step["rows"]))
            _check(match is not None, name + " 排班不属于合法解全集")
            _check(list(match) == step["rank"], name + " 计分错误")
        _check(bool(events) == trial["verified"] == trial["business_verified"],
               name + " 验收标志与班表不一致")
        _check(trial["rank"] == min((e["rank"] for e in events), default=None), name + " 主方案有误")
        if events:
            _check(any((e["at"], e["rank"], e["phase"]) ==
                       (trial["primary_at"], trial["rank"], trial["source"]) for e in events),
                   name + " 主方案未在限时内验收")
        _check(not trial["proof"] or (best and trial["rank"] == optimum), name + " 错误最优声明")
        _check(not trial["infeasibility_proven"] or not legal, name + " 错误无解声明")
    return dict(name=name, digest=_hash(obj), scenario=obj["scenario"], seed=obj["seed"],
                legal=len(legal), optimum=optimum, ties=ties, v7_recorded=old_rank, runs=runs)

def _report(cases):
    feasible = [c for c in cases if c["legal"]]
    infeasible = [c for c in cases if not c["legal"]]
    archived = [c for c in feasible if c["v7_recorded"] == c["optimum"]]
    summary = dict(pairs=len(cases), feasible=len(feasible), infeasible=len(infeasible),
                   legal_schedules=sum(c["legal"] for c in cases),
                   v7_archived_optimal_hits=len(archived),
                   v7_archived_priority_hits=sum(bool(c["v7_recorded"]) and
                       c["v7_recorded"][:2] == c["optimum"][:2] for c in feasible),
                   hard_violations=0, incorrect_ranks=0, false_proofs=0, runs={})
    for mode in MODES:
        get = lambda c: c["runs"][mode]
        returned = [c for c in feasible if get(c)["rank"]]
        summary["runs"][mode] = dict(
            verified=len(returned), no_result_on_feasible=len(feasible) - len(returned),
            optimal_hits=sum(get(c)["rank"] == c["optimum"] for c in returned),
            priority_hits=sum(get(c)["rank"][:2] == c["optimum"][:2] for c in returned),
            globally_proven=sum(get(c)["proof"] for c in returned),
            higher_than_archive=[c["name"] for c in returned
                                 if c["v7_recorded"] and get(c)["rank"] < c["v7_recorded"]],
            lower_than_archive=[c["name"] for c in returned
                                if c["v7_recorded"] and get(c)["rank"] > c["v7_recorded"]],
            nonoptimal=[c["name"] for c in returned if get(c)["rank"] != c["optimum"]],
            accepted_candidates=sum(len(get(c)["accepted"]) for c in cases),
            with_reuse=sum(get(c)["reused"] > 0 for c in returned),
            improved_by_exact=sum(get(c)["exact_improved"] > 0 for c in returned),
            infeasible_emitted=sum(bool(get(c)["accepted"]) for c in infeasible),
            infeasible_internally_proved=sum(get(c)["infeasibility_proven"] for c in infeasible),
            infeasible_public_proven=sum(get(c)["status"] == "infeasible" for c in infeasible),
            infeasible_public_unknown=sum(get(c)["status"] == "unknown" for c in infeasible))
    return dict(schema=1, samples="../调度引擎V7/results/ga/oracle/", logical_core=CORE,
                seconds_per_branch=SECONDS, objective="time", tolerance=0,
                summary=summary, cases=cases)


def generate():
    import bench
    bench.bind(CORE)
    import short_hybrid  # Warm only dependencies before the first independent solve.
    cases = []
    for i, (name, obj) in enumerate(_samples()):
        before = _hash(obj)
        modes = MODES if i % 2 == 0 else MODES[::-1]
        runs = {m: _run_sample(obj, m == "warm") for m in modes}
        _check(before == _hash(obj), "样本被修改")
        cases.append(_inspect(name, obj, runs))
    doc = _report(cases)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                      encoding="utf-8")
    return doc["summary"]


def replay():
    """Rebuild all feasible assignments and check every accepted candidate, without solving."""
    data = _load(OUTPUT)
    saved = {case["name"]: case["runs"] for case in data["cases"]}
    expected = _report([_inspect(n, d, saved[n]) for n, d in _samples()])
    _check(expected == data, "摘要、原始样本或回放与归档结果不一致")
    return expected["summary"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="V8 短班小样独立穷举")
    parser.add_argument("--verify", "--replay", action="store_true", help="重新枚举并复核已有证据，免求解")
    args = parser.parse_args()
    print(json.dumps(replay() if args.verify else generate(), ensure_ascii=False, indent=2))
