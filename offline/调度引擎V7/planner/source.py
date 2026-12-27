"""把已导出的维标、委托单、占用和履历整理为只读的本次调度输入。"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy

from .calendar_policy import apply_calendars, authorized_overtime
from .forecast import _day, _experience, _index, _key
from .inputs import net_available, normalize, ranges
from .intake import inspect_plan
from .link_policy import check_graph, permission


def _catalog(records):
    by_id = defaultdict(list)
    equipment = {}
    versions = set()
    for s in records:
        sid, version = _key(s, "id"), _key(s, "version")
        address = _key(s, "unit"), _key(s, "equipment")
        if equipment.setdefault(sid, address) != address:
            raise ValueError(f"{sid} 跨版本机组或设备不一致")
        if (sid, version) in versions:
            raise ValueError(f"{sid}/{version} 版本重复")
        versions.add((sid, version))
        begin = _day(s["valid_from"])
        end = _day(s["valid_until"]) if s.get("valid_until") else None
        if end and end <= begin:
            raise ValueError(f"{sid}/{version} 版本有效期倒置")
        by_id[sid].append((begin, end, s))
    for sid, revisions in by_id.items():
        revisions.sort(key=lambda item: item[0])
        for (_, end, _), (next_begin, _, _) in zip(revisions, revisions[1:]):
            if end is None or end > next_begin:
                raise ValueError(f"{sid} 版本有效期重叠")
    return by_id


def _link(link):
    if (not isinstance(link, dict) or set(link) != {"standard", "node", "at"}
            or type(link["at"]) is not int
            or (link["node"] != "final" and type(link["node"]) is not int)):
        raise ValueError("搭接须指定前置标准、结束节点和本单开始节点")
    return _key(link, "standard"), link["node"], link["at"]


def _bind(plan, catalog, decisions, roles=None):
    """将标准项目的搭接映射为当次单号，保留原始版本的标准项目关系。"""
    pid, unit = _key(plan, "plan"), _key(plan, "unit")
    _day(plan["date"])
    orders = _index(plan["orders"])
    assigned = _index(plan["orders"], "standard")
    bindings = {}
    for oid, o in orders.items():
        sid = o["standard"]
        if any(k in o for k in ("steps", "requires", "briefing")):
            raise ValueError(f"{oid} 不能在单号上覆盖维标工序、搭接或交底")
        if o.get("plan", pid) != pid or o.get("unit", unit) != unit:
            raise ValueError(f"{oid} 计划或机组不一致")
        if sid not in catalog:
            raise ValueError(f"{oid} 找不到维标 {sid}")
        day = _day(o.get("standard_as_of", plan["date"]))
        found = [s for a, b, s in catalog[sid] if a <= day and (b is None or day < b)]
        if len(found) != 1:
            raise ValueError(f"{oid} 在 {day} 无有效维标版本")
        standard = found[0]
        if standard["unit"] != unit or standard["equipment"] != _key(o, "equipment"):
            raise ValueError(f"{oid} 引用的维标与机组或设备不匹配")
        if o.get("version", standard["version"]) != standard["version"]:
            raise ValueError(f"{oid} 所指定版本与 {day} 的有效维标不匹配")
        links = standard.get("requires", [])
        if not isinstance(links, list) or len({_link(x) for x in links}) != len(links):
            raise ValueError(f"{sid} 搭接列表无效或重复")
        bindings[oid] = dict(plan=pid, standard=sid, version=standard["version"],
                             standard_as_of=day.isoformat(), unit=unit, equipment=o["equipment"],
                             original_links=deepcopy(links), current_links=deepcopy(links))
        o.update(version=standard["version"], unit=unit, steps=deepcopy(standard.get("steps")))
        if "plant" in plan:
            o.setdefault("plant", plan["plant"])
        if "briefing" in standard:
            o["briefing"] = deepcopy(standard["briefing"])

    temporary, requests, seen = [], [], set()
    if not isinstance(decisions,list) or any(not isinstance(d,dict) for d in decisions):
        raise ValueError("搭接确认须为记录列表")
    if any(d.get("action")=="exclude_once" for d in decisions):
        original = [dict(orders[oid],requires=[
            dict(order=assigned[sid]["id"],node=node,at=at)
            for sid,node,at in map(_link,b["original_links"]) if sid in assigned])
            for oid,b in bindings.items()]
        if any(e["field"]=="cycle" for e in inspect_plan(dict(plan,orders=original))["errors"]):
            raise ValueError("原始搭接存在循环依赖，请先核实结构")
    for d in decisions:
        oid = _key(d, "target")
        binding = bindings.get(oid)
        if not binding or _key(d, "plan") != pid or _key(d, "version") != binding["version"]:
            raise ValueError("搭接确认须限定到本计划、委托单及其适用版本")
        if _key(d, "standard") != binding["standard"]:
            raise ValueError("搭接确认标准项目号不匹配")
        action = _key(d, "action")
        _key(d, "confirmed_by")
        _key(d, "reason")
        link = d.get("link")
        token = oid, _link(link), action in ("request_revision","request_addition")
        if token in seen:
            raise ValueError("同一搭接重复确认")
        seen.add(token)
        source = permission(d,roles)
        if source:
            d = dict(d,authorization_source=source)
        if action in ("add_once","request_addition"):
            if link in binding["original_links"] or link["standard"]==binding["standard"]:
                raise ValueError("新增搭接重复或指向自身")
        elif link not in binding["original_links"]:
            raise ValueError("所确认的搭接未在该版本维标中找到")
        if action in ("request_revision","request_addition"):
            # 待办不等于生效。只有外部正式发布新版本后，后续引用才会变。
            requests.append(dict(deepcopy(d), status="待标准维护确认", applied=False))
        elif action=="add_once":
            binding["current_links"].append(deepcopy(link))
            temporary.append(dict(deepcopy(d),removed=False,added=True))
        elif action in ("keep", "exclude_once"):
            if action == "exclude_once":
                binding["current_links"].remove(link)
            temporary.append(dict(deepcopy(d), removed=action == "exclude_once"))
        else:
            raise ValueError("未知搭接确认动作")
    for oid, binding in bindings.items():
        deps = []
        for link in binding["current_links"]:
            sid, node, at = _link(link)
            if sid in assigned:
                ref = assigned[sid]["id"]
            else:
                # 不让缺单退化成无前置。由预检统一传播受阻范围。
                ref = "未开单:" + sid
                if ref in orders:
                    raise ValueError(f"单号与缺单标识冲突 {ref}")
            deps.append(dict(order=ref, node=node, at=at))
        orders[oid]["requires"] = deps
    if any(d.get("added") for d in temporary):
        check_graph(plan)
    return bindings, temporary, requests


def _net(data, plan):
    """公司快照可加上已知外部占用。净名单自身带的工时历史始终保留。"""
    scope = data["scope"]
    if scope not in ("company", "unit"):
        raise ValueError("scope 须明确为 company 或 unit")
    if scope == "unit" and data.get("occupancies"):
        raise ValueError("单机组应输入净名单，外部占用请在公司层合并")
    workers = _index(plan["workers"])
    for e in data.get("occupancies", []):
        wid = _key(e, "worker")
        if wid not in workers:
            raise ValueError(f"占用人员不存在 {wid}")
        # 培训、外借等如何计时不预设，要求数据提供方明确给出。
        _key(e, "kind")
        if type(e.get("counts_as_work")) is not bool:
            raise ValueError("每条外部占用须明确 counts_as_work")
        key = "busy" if e["counts_as_work"] else "unavailable"
        workers[wid].setdefault(key, []).append([e["begin"], e["finish"]])
        fields=("plant","unit","equipment")
        if e["counts_as_work"] and any(e.get(k) for k in fields):
            loc={k:_key(e,k) for k in fields}
            workers[wid].setdefault("busy_locations",[]).append(dict(loc,begin=e["begin"],finish=e["finish"]))

    def length(intervals):
        return sum(b - a for a, b in intervals)

    for w in workers.values():
        w["busy"] = ranges(w.get("busy", []))
        w["unavailable"] = ranges(w.get("unavailable", []))
    cleaned = normalize(plan)
    trace = {}
    for w in cleaned["workers"]:
        wid = w["id"]
        gross = ranges(workers[wid].get("available", [[0, plan["window"]]]))
        trace[wid] = dict(input_available=gross, busy=w["busy"], unavailable=w["unavailable"],
                          blocked=ranges(w["busy"] + w["unavailable"]),
                          available=w["available"], available_minutes=length(w["available"]),
                          removed_minutes=length(gross) - length(w["available"]))
        if plan.get("strict_overtime"):
            trace[wid]["before_plan_grants"] = net_available(w, gross)
    return cleaned, trace


def _rescue(plan, request, net):
    """人员时段由相对分钟平移至抢修时钟，现场需求、当前时刻及事件已用绝对分钟。"""
    from .rescue import recommend_rescue

    origin = plan.get("start_minute", 0)
    if type(origin) is not int:
        raise ValueError("start_minute 须为整数分钟")
    if set(request) - {"request", "events", "now", "rescue_weights", "rescue_profile", "rescue_metric", "feedback"}:
        raise ValueError("抢修查询包含未接入的字段")

    def absolute(intervals):
        return [[a + origin, b + origin] for a, b in ranges(intervals)]

    workers = deepcopy(plan["workers"])
    for w in workers:
        if plan.get("strict_overtime"):
            # 独立抢修申请用自己的加班许可。个人日历、请假和已知占用照常生效。
            w["available"] = net[w["id"]]["before_plan_grants"]
        for key in ("available", "normal", "overtime", "unavailable", "busy", "rest_periods"):
            if key in w:
                w[key] = absolute(w[key])
        if "busy_locations" in w:
            w["busy_locations"]=[dict(row,begin=row["begin"]+origin,finish=row["finish"]+origin)
                                 for row in w["busy_locations"]]
        for key in ("shifts", "certificates", "validity"):
            if key in w:
                w[key] = {k: absolute(v) for k, v in w[key].items()}
        if "normal" in w:
            w.setdefault("overtime", w["available"])
    query = dict(request, workers=workers, orders=plan["orders"], rules=plan.get("rules", {}))
    if plan.get("strict_overtime"):
        # 查询本身及传入事件已经是绝对分钟。单据内的时段仍是相对分钟。
        query["strict_overtime"] = True
        query["orders"] = deepcopy(plan["orders"])
        for order in query["orders"]:
            order["overtime"] = authorized_overtime(plan, order)
            for row in (order, *order.get("steps", [])):
                if "overtime" in row:
                    row["overtime"] = absolute(row["overtime"])
    if "experience_weights" in plan and request.get("rescue_profile") != "trial":
        query["experience_weights"] = plan["experience_weights"]
    return recommend_rescue(query)


def prepare_source(data: dict) -> dict:
    """只读预处理。绑定错误拒收，工序与搭接异常由预检列出，受阻计划不做抢修推荐。"""
    data = apply_calendars(data)
    plan = deepcopy(apply_calendars(data["plan"]))
    binding, temporary, requests = _bind(plan, _catalog(data["catalog"]), data.get("decisions", []),
                                          data.get("link_roles"))
    plan, net = _net(data, plan)
    checked = inspect_plan(plan)
    plan = checked.pop("data")
    stats = _experience(dict(data, workers=plan["workers"]), _day(data["as_of"]),
                        {plan["plan"]: plan})
    history = stats
    if "experience_weights" in plan:
        from .experience import SCOPE, checked as check_experience
        plan["experience_weights"] = check_experience(plan["experience_weights"])
    # 当次扫码仍用于判断是否开工，但不可凭本次开工扫码给本次选人加分。
    if stats["plan_headcount"].get(plan["plan"]):
        previous = {oid for oid, row in stats["orders"].items() if row["plan"] != plan["plan"]}
        scans = [r for r in data.get("scans", []) if r.get("order") in previous]
        history = _experience(dict(data, workers=plan["workers"], scans=scans),
                              _day(data["as_of"]), {plan["plan"]: plan})
    for w in plan["workers"]:
        team = _key(w, "team")
        for field, table in (("history", history["people"].get(w["id"], {})),
                             ("team_history", history["teams"].get(team, {}))):
            w[field] = {sid: row["visits"] for sid, row in table.items() if row["visits"]}
            if "experience_weights" in plan or data.get("rescue",{}).get("rescue_metric") == "days":
                w[field + "_days"] = {sid: row["days"] for sid, row in table.items()}
    for o in plan["orders"]:
        if stats["orders"][o["id"]]["workers"]:
            o["scanned"] = True  # 没扫到不等于明示未开工
    if temporary:
        plan["temporary_decisions"] = deepcopy(temporary)
    result = dict(plan=plan, binding=binding, temporary_decisions=temporary,
                  standard_requests=requests, experience=stats, net=net, scope=data["scope"],
                  inspection=checked)
    if "experience_weights" in plan:
        result["experience_policy"] = dict(weights=plan["experience_weights"], scope=SCOPE,
                                           excluded_plan=plan["plan"], calibrated=False,
                                           replaced_weights=["unfamiliar", "team"])
    if "rescue" in data:
        result["rescue"] = (_rescue(plan, data["rescue"], net) if not checked["errors"] else
                            dict(status="invalid", errors=checked["errors"], selected=[], shortage=None))
    return result


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    cli = argparse.ArgumentParser(description="只读生成维标、履历及人员日历快照")
    cli.add_argument("file", type=Path)
    args = cli.parse_args()
    print(json.dumps(prepare_source(json.loads(args.file.read_text(encoding="utf-8"))),
                     indent=2, ensure_ascii=False))
