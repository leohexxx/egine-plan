"""定修计划预检。先保留原始前置关系及必做范围，再隔离异常与受阻委托单。"""

from collections import defaultdict
from copy import deepcopy


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _positive(value):
    return type(value) is int and value > 0


def _crew(value):
    return isinstance(value, dict) and bool(value) and all(
        _name(trade) and _positive(count) for trade, count in value.items()
    )


def _can_fill_crew(old, value):
    if not _crew(value):
        return False
    if old in (None, "", {}):
        return True
    # 工种已知、仅缺个别人数时，保留其余岗位和已有定员。
    if not isinstance(old, dict) or old.keys() != value.keys() or _crew(old):
        return False
    return all(n in (None, "") or (_positive(n) and value[t] == n)
               for t, n in old.items())


def _reach(seeds, neighbors):
    found = set(seeds)
    pending = list(found)
    while pending:
        for item in neighbors.get(pending.pop(), ()):
            if item not in found:
                found.add(item)
                pending.append(item)
    return found


def _cycles(edges):
    """在节点事件图上找强连通分量，不把环的单向后继误判为环内节点。"""
    reverse = defaultdict(set)
    for parent, children in edges.items():
        for child in children:
            reverse[child].add(parent)

    # 非递归的两遍遍历，跨单长链不受 Python 递归深度限制。
    seen, finished = set(), []
    for root in edges:
        stack = [(root, False)]
        while stack:
            node, leaving = stack.pop()
            if leaving:
                finished.append(node)
            elif node not in seen:
                seen.add(node)
                stack.append((node, True))
                stack.extend((child, False) for child in edges.get(node, ()))

    while finished:
        root = finished.pop()
        if root not in seen:
            continue
        stack, component = [root], []
        while stack:
            node = stack.pop()
            if node in seen:
                seen.remove(node)
                component.append(node)
                stack.extend(reverse.get(node, ()))
        if len(component) > 1 or root in edges.get(root, ()):
            yield sorted(component)


def _patch(orders, patches, tick):
    if not isinstance(patches, list):
        raise ValueError("临时补值须为列表")
    records = []
    for patch in patches:
        if not isinstance(patch, dict):
            raise ValueError("临时补值格式错误")
        oid, sid = patch.get("order"), patch.get("step")
        field, value = patch.get("field"), patch.get("value")
        if not _name(oid) or not _name(sid) or field not in ("minutes", "crew"):
            raise ValueError("请指定委托单、工序和允许补充的 minutes 或 crew")
        steps = orders.get(oid, {}).get("steps")
        matches = [s for s in (steps if isinstance(steps, list) else [])
                   if isinstance(s, dict) and s.get("id") == sid]
        if len(matches) != 1:
            raise ValueError(f"{oid}/{sid} 无法唯一定位补值工序")
        step = matches[0]
        old = step.get(field)
        if field == "minutes":
            valid = old in (None, "") and _positive(value) and value % tick == 0
        else:
            valid = step.get("kind", "work") == "work" and _can_fill_crew(old, value)
        if not valid:
            raise ValueError(f"{oid}/{sid} 的 {field} 只允许为缺失字段补入有效值")
        step[field] = deepcopy(value)
        records.append(dict(order=oid, step=sid, field=field, original=old, value=deepcopy(value)))
    return records


def inspect_plan(data: dict, patches: list | None = None) -> dict:
    """返回本次输入副本、直接异常、受阻单、必做闭包与可试排清单。时间单位为分钟。"""
    if not isinstance(data, dict) or not isinstance(data.get("orders"), list):
        raise ValueError("需提供委托单列表 orders")
    plan = deepcopy(data)
    tick = plan.get("tick")
    if not _positive(tick):
        raise ValueError("tick 须为正整数分钟")
    orders = {}
    for item in plan["orders"]:
        if not isinstance(item, dict) or not _name(item.get("id")):
            raise ValueError("委托单缺少有效单号")
        oid = item["id"]
        if oid in orders:
            raise ValueError(f"委托单号重复：{oid}")
        orders[oid] = item
    log = _patch(orders, [] if patches is None else patches, tick)
    errors = []

    def fault(oid, field, message, step=None):
        errors.append(dict(order=oid, standard=orders[oid].get("standard"),
                           step=step, field=field, message=message))

    refs, starts, ends = defaultdict(list), defaultdict(set), defaultdict(set)
    edges = defaultdict(set)
    for oid, order in orders.items():
        if order.get("priority") not in ("P0", "P1", "P2"):
            fault(oid, "priority", "需由点检员指定 P0、P1 或 P2")
        if not _name(order.get("standard")):
            fault(oid, "standard", "缺少标准项目号")
        else:
            refs[order["standard"]].append(oid)
        steps = order.get("steps")
        if not isinstance(steps, list) or not steps:
            fault(oid, "steps", "缺少维标工序")
            continue
        ids = set()
        for index, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                fault(oid, "steps", f"第 {index} 道工序格式错误")
                continue
            sid = step.get("id")
            if not _name(sid) or sid in ids:
                fault(oid, "id", f"第 {index} 道工序的标识缺失或重复", sid)
            else:
                ids.add(sid)
            a, b = step.get("start"), step.get("end")
            for field in ("start", "end"):
                if type(step.get(field)) is not int:
                    fault(oid, field, "节点须为整数", sid)
            if type(a) is int and type(b) is int:
                starts[oid].add(a)
                ends[oid].add(b)
                # 入边完工可立即供外部搭接使用。外部前置只阻断本节点的出边开工，
                # 否则 A前段→B→A后段 会被错误地建成 A 与 B 互等。
                edges[oid, a, "out"].add((oid, b, "in"))
                edges[oid, b, "in"].add((oid, b, "out"))
            if not _positive(step.get("minutes")) or step["minutes"] % tick:
                fault(oid, "minutes", f"工时须为 {tick} 分钟的正整数倍", sid)
            crew, grades = step.get("crew"), step.get("grades", {})
            if step.get("kind") == "wait":
                if step.setdefault("crew", {}) != {} or grades != {}:
                    fault(oid, "crew", "无人等待不能占用人员或要求技能等级", sid)
                continue
            if step.get("kind", "work") != "work":
                fault(oid, "kind", "工序类型仅支持 work 或 wait", sid)
            if not _crew(crew):
                fault(oid, "crew", "需列明工种及各工种正整数人数", sid)
            elif not isinstance(grades, dict) or any(
                trade not in crew or not isinstance(pair, list) or len(pair) != 2
                or not all(_positive(v) for v in pair) or pair[1] > crew[trade]
                for trade, pair in grades.items()
            ):
                fault(oid, "grades", "技能要求须为 [最低等级, 人数] 且不超过该工种人数", sid)

    for standard, group in refs.items():
        if len(group) > 1:
            for oid in group:
                fault(oid, "standard", f"同计划重复引用 {standard}，涉及 {', '.join(group)}")

    before, after = defaultdict(set), defaultdict(set)
    for oid, order in orders.items():
        links = order.get("requires", [])
        if not isinstance(links, list):
            fault(oid, "requires", "搭接关系须为列表")
            continue
        # 整单依赖等待所有终点。节点号本身没有可比较的时间语义。
        if any(isinstance(d, dict) and d.get("node") == "final" for d in links):
            expanded = []
            for d in links:
                if isinstance(d, dict) and d.get("node") == "final" and _name(d.get("order")):
                    src = d["order"]
                    terminals = sorted(ends[src] - starts[src])
                    if terminals:
                        expanded.extend(dict(d,node=n) for n in terminals)
                        continue
                expanded.append(d)
            links = order["requires"] = expanded
        for index, link in enumerate(links):
            field = f"requires[{index}]"
            if not isinstance(link, dict) or not _name(link.get("order")):
                fault(oid, field, "缺少前置委托单号")
                continue
            source, node, at = link["order"], link.get("node"), link.get("at")
            before[oid].add(source)
            after[source].add(oid)
            if source not in orders:
                fault(oid, field, f"前置单 {source} 未开，请点检员确认搭接关系")
            elif type(node) is not int or node not in ends[source]:
                fault(oid, field, f"前置单 {source} 找不到结束节点 {node}")
            elif type(at) is not int or at not in starts[oid]:
                fault(oid, field, f"本单找不到开始节点 {at}")
            else:
                edges[source, node, "in"].add((oid, at, "out"))

    for members in _cycles(edges):
        nodes = sorted({(oid, n) for oid, n, _ in members})
        detail = "、".join(f"{oid}/{n}" for oid, n in nodes)
        for oid in sorted({oid for oid, _ in nodes}):
            fault(oid, "cycle", f"循环依赖涉及节点 {detail}")

    required = _reach([k for k, v in orders.items() if v.get("priority") == "P0"], before)
    direct = {issue["order"] for issue in errors}
    excluded = _reach(direct, after)
    ready = [oid for oid in orders if oid not in excluded]
    return dict(data=plan, errors=errors, blocked=sorted(excluded - direct),
                required=sorted(required), ready=ready,
                missing_required=sorted(required.difference(ready)), patches=log)
