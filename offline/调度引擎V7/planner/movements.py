"""按变更机组数枚举有限候选。每个组合仍需联合排人和独立复核。"""
from itertools import combinations, product
from math import prod

from .protection import _fixed


def _minutes(values, label):
    if not isinstance(values, list) or not all(type(v) is int for v in values):
        raise ValueError(f"{label} 需给出整数分钟列表")
    return sorted(set(values))


def _window_options(case, plan):
    """明确的范围与允许停机窗口为硬限制。有候选清单时只取给出的分钟。"""
    if _fixed(plan):
        return []
    tick = case["tick"]
    start, width = plan["begin"], plan["window"]
    explicit = plan.get("proposals", case.get("proposals"))
    if "offset_range" in plan:
        lo, hi = plan["offset_range"]
        if not (type(lo) is type(hi) is int and lo <= hi):
            raise ValueError("offset_range 须按先后给出两个整数分钟")
        if explicit is None:
            explicit = [*range(lo, hi+1, tick), hi]
    offsets = _minutes(explicit if explicit is not None else [-60,60,1440], "proposals")
    more = plan.get("extensions", case.get("extensions"))
    if "max_extend" in plan:
        limit = plan["max_extend"]
        if type(limit) is not int or limit < 0:
            raise ValueError("max_extend 须为非负分钟")
        if more is None:
            more = [*range(tick,limit+1,tick),limit]
    extensions = _minutes(more if more is not None else [60], "extensions")
    if extensions and extensions[0] < 0:
        raise ValueError("extensions 只能指定非负延长量")
    candidates = []
    for offset, extra in product(set(offsets) | {0}, set(extensions) | {0}):
        if not (offset or extra):
            continue
        if offset and extra and not case.get("combined_adjustments", True):
            continue
        if "offset_range" in plan and not lo <= offset <= hi:
            continue
        if "max_extend" in plan and extra > limit:
            continue
        begin = start + offset
        if begin < max(0,case.get("now",0)):
            continue
        if "allowed_windows" in plan and not any(
                x <= begin and begin + width + extra <= y for x,y in plan["allowed_windows"]):
            continue
        candidates.append((offset,extra))
    return sorted(candidates, key=lambda x:(abs(x[0])+x[1], x[1], x[0]))


def scenarios(case):
    """逐批返回一个、两个直至全部可移计划的调整。迭代时才创建具体调整组合。"""
    choices = {p["plan"]:_window_options(case,p) for p in case["plans"]}
    ids = [p["plan"] for p in sorted(case["plans"],key=lambda p:bool(p.get("key_unit")))
           if choices[p["plan"]]]
    forced=[]
    if "external" in case:
        # 已被外部明确排除的原窗不能保留，避免把组合预算耗在必然违规的子集上。
        from .external import audit_external
        facts=audit_external(case)
        forced=[pid for pid,row in facts["plans"].items() if not row["ok"]]
        if any(not choices[pid] for pid in forced):
            return 0,iter(())
        ids=[pid for pid in ids if pid not in forced]
    total = (prod(len(choices[pid]) for pid in forced) *
             prod(len(choices[pid])+1 for pid in ids) - int(not forced))

    def batches():
        for size in range(0 if forced else 1,len(ids)+1):
            for other in combinations(ids,size):
                group=tuple(forced)+other
                for values in product(*(choices[k] for k in group)):
                    yield {k:dict(offset=v[0],extend=v[1]) for k,v in zip(group,values)}
    return total, batches()


def impact_table(case, result, offsets):
    if not result.get("verified") or result.get("status")!="feasible":
        return []
    table = []
    for p in case["plans"]:
        pid = p["plan"]
        shift = offsets.get(pid, {})
        start = p["begin"] + shift.get("offset",0)
        finish = start + p["window"] + shift.get("extend",0)
        ids = {order["id"] for order in p["orders"]}
        staff = {w for r in result["rows"] if r["order"] in ids
                 for ws in r["crew"].values() for w in ws}
        changed = None
        if "published_rows" in case:
            prior = {w for r in case["published_rows"] if r["order"] in ids
                     for ws in r["crew"].values() for w in ws}
            changed = dict(added=sorted(staff-prior),removed=sorted(prior-staff))
        table.append(dict(plan=pid,key_unit=bool(p.get("key_unit")),
                          original=[p["begin"], p["begin"] + p["window"]],
                          proposed=[start, finish], estimated_resume=result["resume"][pid],
                          slack=finish-result["resume"][pid], people=len(staff),workers=sorted(staff),
                          staff_changes=changed,
                           to_confirm=sorted(ids.intersection(result["to_confirm"])),
                           suggest_defer=sorted(ids.intersection(result["suggest_defer"])),
                           protected_unselected=sorted(ids.intersection(result["protected_unselected"])),
                          deferred=sorted(ids & set(result["deferred"]))))
    return table
