"""整组作业候选。只构造实名行，交由公共校验器从原始输入重新核验。"""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter

from .heuristics import _match
from .timeline import _merge


def _pattern(builder, oid, members):
    """组内按实际工序拓扑匹配岗位，同起点工序不得重复占用人。"""
    ready_at, busy, rows = {}, {}, []
    graph = {k: {p for p in builder.pred[k] if p[0] == oid} for k in builder.by_id[oid]}
    for k in TopologicalSorter(graph).static_order():
        step = builder.steps[k]
        start = max((ready_at[p] for p in graph[k]), default=0)
        slots = []
        for trade, count in step["crew"].items():
            level, minimum = step.get("grades", {}).get(trade, [0,0])
            for index in range(count):
                need = level if index < minimum else 0
                eligible = [w for w in members if w["trades"].get(trade,-1) >= need]
                eligible.sort(key=lambda w: (-w["trades"][trade], w["id"]))
                slots.append((trade, [w["id"] for w in eligible]))
        slots.sort(key=lambda pair: len(pair[1]))
        crew = _match(slots, lambda wid: busy.get(wid,0) <= start)
        if crew is None:
            return None
        finish = start + step["minutes"]
        for workers in crew.values():
            busy.update(dict.fromkeys(workers,finish))
        ready_at[k] = finish
        rows.append(dict(order=oid, step=k[1], begin=start, finish=finish, crew=crew))
    return rows, max(ready_at.values(), default=0)


def _spans(builder, members):
    """全组班次和硬可用区间的交集。弹性班次交回通用算法。"""
    common = None
    for worker in members:
        spans = builder.calendars.get(worker["id"], [])
        for other in (worker.get("available"), common):
            if other is not None:
                spans = [(max(a,c), min(b,d)) for a,b in spans for c,d in _merge(other,"可用")
                         if max(a,c)<min(b,d)]
        if not spans:
            return []
        common = spans
    return common


def team_rows(builder):
    """同一机组的成批作业，按前置层与班组分派。任何不适配都放弃整份候选。"""
    data = builder.case
    if (builder.defects or builder.locked or data.get("events") or data.get("published_rows")
            or any(o.get("briefing") for o in builder.orders.values())
            or any(s.get("certificates") or "earliest" in s or "latest_finish" in s
                   for s in builder.steps.values())):
        return None
    teams = defaultdict(lambda: defaultdict(list))
    for w in builder.staff.values():
        if isinstance(w.get("team"), str) and w["team"] and isinstance(w.get("home_unit"), str):
            teams[w["home_unit"]][w["team"]].append(w)
    if not teams:
        return None
    rows, clocks, ends = [], {}, {}
    tick = builder.tick
    def grid(n):
        return (n+tick-1)//tick*tick
    for plan in data["plans"]:
        unit = plan["unit"]
        groups = sorted(teams[unit].items())
        if not groups or plan.get("mutex"):
            return None
        spans = {name: _spans(builder, members) for name,members in groups}
        links = {o["id"]: {r["order"] for r in o.get("requires", [])} for o in plan["orders"]}
        dag = TopologicalSorter(links)
        try:
            dag.prepare()
        except CycleError:
            return None
        opening = plan["begin"] + plan["delivery"]
        closing = plan["begin"] + plan["window"] - plan["restart"]
        while dag.is_active():
            layer = sorted(dag.get_ready())
            if len(layer)>len(groups):
                return None
            batch = []
            for oid,(name,members) in zip(layer,groups):
                builder._check_time()
                pattern = _pattern(builder, oid, members)
                if not pattern:
                    return None
                batch.append((oid,name,*pattern))
            # 在层内按最长工序链统一节拍，预留同机组设备间的转场。
            stride = grid(max(item[-1] for item in batch) + data["rules"]["transfer"][0])
            for oid,name,pattern,length in batch:
                after = max(clocks.get((unit,name),opening), max((ends[p] for p in links[oid]),default=opening))
                for a,b in spans[name]:
                    start = opening + grid(max(after,a,opening)-opening)
                    if start+length <= min(b,closing):
                        break
                else:
                    return None
                ends[oid] = start + length
                clocks[unit,name] = start + stride
                rows.extend(dict(r, begin=start+r["begin"], finish=start+r["finish"]) for r in pattern)
            dag.done(*layer)
    return rows or None


def equipment_crews(builder):
    """Fallback for concurrent units with repeated work on the same equipment.

    Reserve a crew for each equipment and trade over a plan's service window.
    Serialize that crew's steps, respecting the complete node graph. These
    reservations are conservative and are discarded unless all work passes
    the common auditor, including certificates, breaks and travel.
    """
    case = builder.case
    if (len(case["plans"]) < 2 or builder.defects or builder.completed or
            builder.pinned or builder.locked or case.get("published_rows") or
            case.get("events") or case.get("published_briefings") or
            any(len(s["crew"]) != 1 for s in builder.steps.values())):
        return None
    tick = builder.tick
    rows, meetings = [], {}
    reserved, usage = defaultdict(int), defaultdict(int)
    for p in sorted(case["plans"], key=lambda plan: plan["begin"] + plan["delivery"]):
        builder._check_time()
        opening = p["begin"] + p["delivery"]
        closing = p["begin"] + p["window"] - p["restart"]
        blocks, capacity, priority = {}, defaultdict(int), defaultdict(int)
        graph = {}
        for raw in p["orders"]:
            oid = raw["id"]
            o = builder.orders[oid]
            for k in builder.by_id[oid]:
                s = builder.steps[k]
                trade, count = next(iter(s["crew"].items()))
                group = (o["equipment"], trade, o.get("company") if builder.scope == "unit" else None)
                blocks[k] = group
                graph[k] = sorted(builder.pred[k])
                capacity[group] = max(capacity[group], count)
                level, number = s.get("grades", {}).get(trade, (0, 0))
                if number:
                    priority[group] = max(priority[group], level)
        pool = {}
        for group in sorted(capacity, key=lambda g: -priority[g]):
            _, trade, company = group
            available = [w for w in builder.by_trade[trade] if reserved[w] <= opening
                         and (company is None or builder.staff[w].get("company") == company)]
            available.sort(key=lambda w: (builder.staff[w].get("simulated", False),
                                          -builder.staff[w]["trades"][trade], usage[w], w))
            if len(available) < capacity[group]:
                return None
            pool[group] = available[:capacity[group]]
            for w in pool[group]:
                reserved[w] = closing
        ends, clocks = {}, {}
        try:
            for k in TopologicalSorter(graph).static_order():
                builder._check_time()
                oid, sid = k
                s, o, group = builder.steps[k], builder.orders[oid], blocks[k]
                trade = group[1]
                people = pool[group][:s["crew"][trade]]
                duration = o.get("briefing", 0)
                if duration:
                    g = (p["plan"], o["team"])
                    talk = meetings.setdefault(g, dict(plan=g[0], team=g[1], begin=opening,
                                                       finish=opening + duration, workers=[]))
                    talk["workers"] = sorted(set(talk["workers"]).union(people))
                start = max(opening + duration, clocks.get(group, opening),
                            s.get("earliest", opening), *(ends[a] for a in graph[k]))
                start = (start + tick - 1) // tick * tick
                end = start + s["minutes"]
                if end > min(closing, s.get("latest_finish", closing)):
                    return None
                clocks[group] = ends[k] = end
                for w in people:
                    usage[w] += s["minutes"]
                rows.append(dict(order=oid, step=sid, begin=start, finish=end, crew={trade:people}))
        except CycleError:
            return None
    return (rows, list(meetings.values())) if rows else None
