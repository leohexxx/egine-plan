"""Bounded joint search for fixed work packages. Times are absolute integer minutes.

Every retained candidate is replayed by the dispatch and timeline checkers. The domain
is deliberately finite: supplied support pool, whole operations and grid-based starts.
No infeasibility or unrestricted optimum is inferred from a failed or truncated search.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import combinations
from math import isfinite
from time import perf_counter

from .protection import _executing, _policy_errors
from .dispatch import prepare, validate_dispatch
from .qualification import qualified
from .scoring import penalty
from .timeline import audit_timeline


class _Budget(Exception):
    pass


def _environment(case):
    d = deepcopy(case)
    if _executing(d):
        raise ValueError("执行阶段只核实已有记录，不重新派工")
    real = d["workers"]
    pool = d.pop("support_pool", [])
    if any(w.get("simulated") for w in real):
        raise ValueError("模拟人员请单列在 support_pool，不能混入在册名单")
    people = {}
    holds = {}
    for w in real + pool:
        wid = w["id"]
        if not isinstance(wid, str) or not wid.strip() or wid in people:
            raise ValueError(f"人员编号重复或为空 {wid}")
        if (not isinstance(w.get("trades"), dict) or
                any(not isinstance(t, str) or not t or type(n) is not int or n < 0
                    for t, n in w["trades"].items())):
            raise ValueError(f"{wid} 工种或等级错误")
        if type(w.get("reserve", False)) is not bool:
            raise ValueError(f"{wid} 保驾标志应为布尔值")
        people[wid] = w
    for w in pool:
        wid = w["id"]
        if len(w["trades"]) != 1 or w.get("reserve") or w.get("busy"):
            raise ValueError(f"{wid} 须为单工种模拟人，已有工作和专门保驾不得计作新增")
        w["main"] = next(iter(w["trades"]))
        w["simulated"] = True
        # 不把模拟人自带的履历计入在册人员的班组统计。
        for key in ("history", "history_days", "team_history", "team_history_days"):
            w.pop(key, None)
        holds[wid] = []
        for row in w.pop("standby", []):
            if (not all(row.get(k) for k in ("plant", "unit", "equipment"))
                    or type(row.get("begin")) is not int or type(row.get("finish")) is not int
                    or row["begin"] >= row["finish"]):
                raise ValueError(f"{wid} 待命需明确起止和地点")
            if row.keys() - {"plant", "unit", "equipment", "begin", "finish", "allow_night"}:
                raise ValueError(f"{wid} 待命含不支持的字段")
            holds[wid].append(dict(row, kind="wait", worker=wid))
    if any(e["worker"] in holds for e in d.get("events", [])):
        raise ValueError("模拟人员的条件待命只可在 support_pool 下填写，避免计入未启用的人")
    d["workers"] = list(people.values())
    if not d["plans"] or any(not p.get("orders") or not p.get("plant") or not p.get("unit")
                             or type(p.get("begin")) is not int for p in d["plans"]):
        raise ValueError("每份计划须有厂部、机组、整数停机起点和固定清单")
    if any(type(p.get("allow_night", False)) is not bool for p in d["plans"]):
        raise ValueError("夜间施工标志应为布尔值")
    orders, plans, steps, _, defects, pred, conflicts = prepare(d)
    if defects:
        raise ValueError(f"固定清单未通过预检 {defects}")
    weights = dict(match=1, transfer=1, wait=1, overtime=1)
    for k, n in d.get("joint_weights", {}).items():
        if k not in weights or type(n) is not int or n < 0:
            raise ValueError(f"联合择优权重无效 {k}")
        weights[k] = n
    tol = {k: d.get("tolerances", {}).get(k, 0) for k in ("time", "overtime")}
    if any(type(n) is not int or n < 0 for n in tol.values()):
        raise ValueError("工期和加班容差均为非负整数分钟")
    for key, n in d.get("weights", {}).items():
        if key not in ("secondary", "team", "unfamiliar") or type(n) is not int or n < 0:
            raise ValueError(f"资格偏好权重无效 {key}")
    base = audit_timeline(dict(rules=d["rules"], workers=d["workers"], events=d.get("events", [])))
    if not base["ok"]:
        raise ValueError(f"原始个人时间轴不合法 {base['errors']}")
    return d, people, holds, orders, plans, steps, pred, conflicts, weights, tol


def _usage(timeline, active, people):
    """Trace each simulated ID. Idle gaps are labelled, never charged as standby."""
    support, by_trade = {}, Counter()
    grouped = defaultdict(list)
    for e in timeline["events"]:
        if e["worker"] in active:
            grouped[e["worker"]].append(e)
    for wid in sorted(active):
        totals = timeline["workers"][wid]["totals"]
        trade = people[wid]["main"]
        by_trade[trade] += 1
        periods, gaps = [], []
        for e in grouped[wid]:
            if periods and periods[-1]["finish"] < e["begin"]:
                gaps.append([periods[-1]["finish"], e["begin"]])
            periods.append({k: e[k] for k in ("kind", "begin", "finish", "unit", "plant",
                                              "equipment", "order", "step") if k in e})
        support[wid] = dict(trade=trade, periods=periods, gaps=gaps,
                            **{k: totals[k] for k in ("work", "briefing", "transfer", "wait", "total")})
    return support, dict(by_trade)


def _evaluate(env, rows, briefings, *, allow_segments=False):
    d, people, holds, orders, plans, steps, _, _, weights, _ = env
    keys = [(r["order"], r["step"]) for r in rows]
    if allow_segments and set(keys) != steps.keys():
        return None, ["分段施工仍须覆盖固定清单的每道工序"]
    if not allow_segments and (len(keys) != len(steps) or set(keys) != steps.keys()):
        return None, ["固定范围须完整覆盖每道工序且只排一段"]
    if any(b["begin"] % d["tick"] for b in briefings):
        return None, ["交底起点不在本次搜索粒度上"]
    assigned = {wid for row in rows for ids in row["crew"].values() for wid in ids}
    active = assigned & holds.keys()
    events = list(d.get("events", []))
    for wid in sorted(active):
        events.extend(holds[wid])
    data = dict(d, events=events)
    checked = validate_dispatch(data, rows, briefings, allow_simulated=True)
    timeline = checked["timeline"]
    issues = [*checked["errors"], *timeline["warnings"], *_policy_errors(data, rows, briefings)]
    if issues or not checked["ok"] or not timeline["ok"]:
        return None, issues or ["独立复核失败"]
    support, by_trade = _usage(timeline, active, people)
    finish = {}
    cost = 0
    for r in rows:
        order = orders[r["order"]]
        p = plans[r["order"]]
        last = r["finish"] + p["restart"]
        finish[p["plan"]] = max(finish.get(p["plan"], last), last)
        cost += sum((r["finish"] - r["begin"]) * penalty(data, order, people[w], trade)
                    for trade, ws in r["crew"].items() for w in ws)
    totals = timeline["totals"]
    makespan = max(finish.values()) - min(p["begin"] for p in d["plans"])
    soft = weights["match"] * cost + sum(weights[k] * totals[k] for k in ("transfer", "wait", "overtime"))
    return dict(verified=True, selected=sorted(orders), added=len(active), by_trade=by_trade,
                support=support, added_minutes=sum(s["total"] for s in support.values()),
                people=len(assigned), resume=finish, makespan=makespan, overtime=totals["overtime"],
                transfer=totals["transfer"], wait=totals["wait"], match_cost=cost,
                soft_score=soft, rows=rows, briefings=briefings, timeline=timeline), []


def replay_joint(case, solution):
    """Recalculate rosters, rules and reported metrics without invoking candidate search."""
    try:
        out, errors = _evaluate(_environment(case), solution["rows"], solution["briefings"])
        if out:
            errors.extend(f"{k} 与独立复算不符" for k, value in out.items() if solution.get(k) != value)
    except (TypeError, KeyError, ValueError, AttributeError, IndexError) as exc:
        errors = [f"输入或结果结构错误 {exc}"]
    return dict(ok=not errors, errors=errors)


def _rosters(people, step, a, b, assigned, visit):
    """Enumerate simultaneous roles without repeating permutations of the same trade."""
    jobs = []
    for role, count in step["crew"].items():
        level, required = step.get("grades", {}).get(role, [0, 0])
        candidates = [w for w, person in people.items() if not person.get("reserve")
                      and qualified(person, role, a, b)
                      and not any(a < y and x < b for x, y in assigned[w])]
        if len(candidates) < count:
            return
        jobs.append((len(candidates) - count, role, count, level, required, candidates))
    jobs.sort()

    def fill(i, used, roster):
        if i == len(jobs):
            yield roster
            return
        _, role, count, level, required, candidates = jobs[i]
        for group in combinations((w for w in candidates if w not in used), count):
            visit()
            if sum(people[w]["trades"][role] >= level for w in group) >= required:
                yield from fill(i + 1, used.union(group), {**roster, role: list(group)})

    yield from fill(0, set(), {})


def _briefings(env, rows, visit):
    d, _, _, orders, plans, *_ = env
    groups = {}
    for row in rows:
        oid = row["order"]
        p, order = plans[oid], orders[oid]
        if not order.get("briefing") or not row["crew"]:
            continue
        group = p["plan"], order["team"]
        gd = groups.setdefault(group, dict(start=p["begin"] + p["delivery"], deadline=row["begin"],
                                           duration=order["briefing"], workers=set()))
        if order["briefing"] != gd["duration"]:
            raise ValueError(f"同一交底组时长冲突 {group}")
        gd["deadline"] = min(gd["deadline"], row["begin"])
        gd["workers"].update(w for ws in row["crew"].values() for w in ws)
    entries = sorted(groups.items())
    tick = d["tick"]

    def assign(i, items):
        if i == len(entries):
            yield items
            return
        (pid, team), details = entries[i]
        earliest = details["start"]
        for a in range(earliest + (-earliest) % tick, details["deadline"] - details["duration"] + 1, tick):
            visit()
            record = dict(plan=pid, team=team, begin=a, finish=a + details["duration"],
                          workers=sorted(details["workers"]))
            yield from assign(i + 1, items + [record])

    yield from assign(0, [])


def _schedules(env, visit):
    d, people, _, orders, plans, steps, pred, conflicts, _, _ = env
    tick = d["tick"]
    keys = []
    pending = set(steps)
    while pending:
        ready = [key for key in pending if not (pred[key] & pending)]
        if not ready:
            raise ValueError("存在循环依赖，不能生成候选")
        key = min(ready, key=lambda k: (plans[k[0]]["begin"] + plans[k[0]]["window"], k))
        pending.remove(key)
        keys.append(key)
    done, assigned, jobs = {}, defaultdict(list), defaultdict(list)

    def build(i, rows):
        if i == len(keys):
            ordered = sorted(rows, key=lambda r: (r["begin"], r["order"], r["step"]))
            for briefs in _briefings(env, ordered, visit):
                yield ordered, briefs
            return
        oid, sid = key = keys[i]
        step, p = steps[key], plans[oid]
        start = p["begin"] + p["delivery"]
        if step["crew"]:
            start += orders[oid].get("briefing", 0)
        start = max([start] + [done[prev] for prev in pred[key]])
        last = p["begin"] + p["window"] - p["restart"] - step["minutes"]
        for a in range(start + (-start) % tick, last + 1, tick):
            visit()
            b = a + step["minutes"]
            if any(a < q and left < b for other in conflicts[oid] for left, q in jobs[other]):
                continue
            for crew in _rosters(people, step, a, b, assigned, visit):
                done[key] = b
                jobs[oid].append((a, b))
                team = [w for ws in crew.values() for w in ws]
                for wid in team:
                    assigned[wid].append((a, b))
                row = dict(order=oid, step=sid, begin=a, finish=b, crew=crew)
                yield from build(i + 1, rows + [row])
                for wid in team:
                    assigned[wid].pop()
                jobs[oid].pop()
                del done[key]

    yield from build(0, [])


def _metrics(s):
    return s["added"], s["added_minutes"], s["makespan"], s["overtime"]


def _frontier(options):
    # Compare the separate operational dimensions. Never sum people and minutes.
    frontier = []
    for point in sorted(set(map(_metrics, options))):
        if any(all(x <= y for x, y in zip(p, point)) for p in frontier):
            continue
        frontier.append(point)
    return [dict(zip(("added", "added_minutes", "makespan", "overtime"), p)) for p in frontier]


def compare_joint(case, *, seconds=5, max_nodes=50000):
    """Return only verified candidates. A limited search never establishes general optimality."""
    from .coordination import signature

    if (type(max_nodes) is not int or max_nodes <= 0 or type(seconds) not in (float, int)
            or not isfinite(seconds) or seconds <= 0):
        raise ValueError("搜索预算须为正数，节点数须为整数")
    started = perf_counter()
    env = _environment(case)
    stats = dict(nodes=0, candidates=0, accepted=0, stop=None,
                 max_nodes=max_nodes, seconds=seconds)
    rejected = Counter()
    output = dict(status="unknown", verified=False, snapshot=signature(case),
                  search_complete=False, optimality_proven=False, stats=stats,
                  scope_note="固定清单、指定模拟池、统一分钟网格、每道工序整段排。只比较已复核候选，不证明生产全局最优。")

    def visit():
        if stats["nodes"] >= max_nodes or perf_counter() - started >= seconds:
            raise _Budget()
        stats["nodes"] += 1

    # Avoid recursive expansion of a factory-wide plan. Its joint dispatch path is separate.
    if len(env[5]) > 24 or len(env[1]) > 40:
        stats["stop"] = "size_limit"
        output["message"] = "超过整工序对照搜索的 24 道工序或 40 人上限，未测得缺口。"
        return output
    options = []
    try:
        for rows, briefs in _schedules(env, visit):
            stats["candidates"] += 1
            candidate, errors = _evaluate(env, rows, briefs)
            if errors:
                rejected[errors[0]] += 1
                continue
            stats["accepted"] += 1
            # Rebuild the full timelines only for the few retained plans below.
            candidate.pop("timeline")
            options.append(candidate)
        output["search_complete"] = True
    except _Budget:
        stats["stop"] = "max_nodes" if stats["nodes"] >= max_nodes else "time_limit"
    stats["rejected_examples"] = dict(rejected.most_common(6))
    if not options:
        output["message"] = "未找到可完整复核的方案，人员缺口未判定。"
        return output

    def materialize(candidate):
        verified, issues = _evaluate(env, candidate["rows"], candidate["briefings"])
        if issues or any(verified[k] != v for k, v in candidate.items()):
            raise RuntimeError(f"联合候选独立复算失败 {issues}")
        return verified

    # Fixed scope first, then support headcount, then actual support minutes.
    best = min(options, key=lambda o: (*_metrics(o)[:2], o["soft_score"], o["makespan"], o["overtime"]))
    roster = set(best["support"])
    comparable = [o for o in options if set(o["support"]) == roster]
    output.update(status="feasible", verified=True, support=materialize(best),
                  comparison_support=sorted(roster), frontier=_frontier(options),
                  tolerances=env[-1])
    for mode, metric, other in [("time", "makespan", "overtime"), ("overtime", "overtime", "makespan")]:
        main = min(comparable, key=lambda o: (o[metric], o[other], o["soft_score"], o["added_minutes"]))
        allowed = [o for o in comparable if o[metric] <= main[metric] + env[-1][mode]]
        alternative = min(allowed, key=lambda o: (o["soft_score"], o[metric], o[other], o["added_minutes"]))
        output[mode] = materialize(main)
        output[mode + "_balanced"] = materialize(alternative)
    return output
