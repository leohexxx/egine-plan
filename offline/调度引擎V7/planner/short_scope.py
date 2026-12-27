"""Short-shift input policy, shared by selection, fixed scope and shortage trials."""
from collections import defaultdict
from copy import deepcopy

from .intake import inspect_plan
from .link_policy import check_graph, permission
from .inputs import ranges
from .protection import lock_modes
from .calendar_policy import apply_calendars


def _flag(record, field):
    value = record.get(field, False)
    if type(value) is not bool:
        raise ValueError(f"{field} 须为布尔值")
    return value


def _guard(plan, support, *, joint=False):
    """No short-shift solver can preserve an issued roster or known execution."""
    if not isinstance(plan, dict) or not isinstance(plan.get("orders"), list):
        raise ValueError("需提供委托单列表 orders")
    if plan.get("temporary_transfers") or "external" in plan:
        raise ValueError("临时跨组调入或外部约束须使用实名联合计划核验")
    from .constraints import resource_mode
    if resource_mode(plan)!="off" and not joint:
        raise ValueError("设备约束请使用短班正式入口或联合排程，不能在旧版记忆中忽略")
    staff = plan.get("workers",[])
    if not isinstance(staff,list):
        raise ValueError("需提供人员列表 workers")
    if not support and any(isinstance(w,dict) and w.get("simulated") for w in staff):
        raise ValueError("模拟增援不能进入常规短班名单")
    if "allow_night" in plan:
        _flag(plan, "allow_night")
    rules = plan.get("rules")
    if plan.get("allow_night") is False and (not isinstance(rules,dict) or not rules.get("night")):
        raise ValueError("计划禁止夜间施工，须先配置夜间时段 rules.night")
    if not rules and type(plan.get("window")) is int:
        window = plan["window"]
        # An adjacent past or already committed duty can turn even a short
        # trial into a full day of continuous work. Do not add disjoint days.
        if window >= 1440 or any(
                b-a >= 1440 for w in staff if isinstance(w,dict) and w.get("busy")
                for a,b in ranges([*w["busy"],[0,window]])):
            raise ValueError("长窗口或既往工作占用须先配置个人工时规则，禁止连续工作 24 小时")
    records = [plan]
    for o in plan["orders"]:
        if isinstance(o,dict):
            records.append(o)
            if isinstance(o.get("steps"), list):
                records.extend(s for s in o["steps"] if isinstance(s,dict))
    for row in records:
        if (lock_modes(row) or row.get("stage","draft") not in ("draft","planning","preparing")
                or any(row.get(k) is not None for k in ("now","actual_begin","actual_finish"))
                or any(row.get(k) for k in ("actual_rows","actual_briefings","published_rows",
                      "published_briefings","events","started","completed","executed","locked",
                      "scanned","issued","frozen"))):
            raise ValueError("在施、实绩、锁定、已下发或含外部任务的计划不能按短班重排，请使用联合入口核实")
        marked = _flag(row,"has_briefing")
        duration = row.get("briefing",0)
        if type(duration) is not int or duration < 0:
            raise ValueError("交底分钟须为非负整数")
        if (row.get("briefings") or ((row.get("kind")=="briefing" or marked or duration)
                and (not joint or row is plan))):
            raise ValueError("集中交底需使用 dispatch 联合调度入口，交底须按委托单填报")
        if any(row.get(k) for k in ("certificates","certificate","required_certificates","certificate_requirements")):
            raise ValueError("短班不支持附加证书要求，请先核实岗位有效资格")
        _flag(row,"pre_completed")
    for tag in ("delivery","restart"):
        if _flag(plan,tag+"_in_standard"):
            plan[tag] = 0


def _decide(plan, decisions, strict):
    """A stored decision is scoped to its original plan, standard and version."""
    if not isinstance(decisions,list):
        raise ValueError("搭接确认须为列表")
    if decisions and any(e["field"]=="cycle" for e in inspect_plan(plan)["errors"]):
        raise ValueError("原始搭接存在循环依赖，须修正结构后再做当次确认")
    trace,seen = [],set()
    for d in decisions:
        if not isinstance(d,dict) or d.get("action") not in (
                "keep","exclude_once","request_revision","add_once","request_addition"):
            raise ValueError("搭接确认动作不合法")
        action,link = d["action"],d.get("link")
        adding = action in ("add_once","request_addition")
        matches = [o for o in plan["orders"] if isinstance(o,dict) and o.get("id")==d.get("target")]
        if (len(matches)!=1 or not isinstance(d.get("target"),str)
                or not isinstance(link,dict) or set(link)!={"at","order","node"}
                or not isinstance(link["order"],str) or type(link["at"]) is not int
                or (type(link["node"]) is not int and link["node"]!="final")
                or not link["order"].strip() or not isinstance(matches[0].get("requires",[]),list)
                or (not adding and matches[0].get("requires",[]).count(link)!=1)):
            raise ValueError("需准确指定唯一原始搭接")
        order = matches[0]
        if adding and (link["order"]==d["target"] or link in order.get("requires",[])
                and not any(t.get("added") and t["target"]==d["target"] and t["link"]==link for t in trace)):
            raise ValueError("新增搭接重复或指向自身")
        if order.get("plan",plan.get("plan"))!=plan.get("plan"):
            raise ValueError("搭接确认的目标委托单与本计划不符")
        expected = dict(plan=plan.get("plan"),standard=order.get("standard"),version=order.get("version"))
        for k,v in expected.items():
            if k=="version" and v is None and k not in d:
                continue
            if (strict or adding or k in d or k=="version") and (not isinstance(v,str) or not v.strip() or d.get(k)!=v):
                raise ValueError(f"搭接确认 {k} 与本计划、标准项目或适用版本不符")
        for field in ("confirmed_by","reason") if strict or adding or action=="exclude_once" else ("confirmed_by",):
            if not isinstance(d.get(field),str) or not d[field].strip():
                raise ValueError(f"搭接确认须记录 {field}")
        token = order["id"],link["order"],link["node"],link["at"],action in ("request_revision","request_addition")
        if token in seen:
            raise ValueError("同一搭接重复或冲突确认")
        seen.add(token)
        source = permission(d,plan.get("link_roles"))
        if source:
            d = dict(d,authorization_source=source)
        if action=="exclude_once":
            order["requires"].remove(link)
        if action=="add_once":
            order.setdefault("requires",[]).append(deepcopy(link))
            d = dict(d,added=True)
        if action=="request_addition":
            d = dict(d,applied=False,status="待标准维护确认")
        trace.append(dict(deepcopy(d),removed=action=="exclude_once"))
    if any(t["action"]=="add_once" for t in trace):
        check_graph(plan)
    return trace


def _briefing_steps(plan):
    """Let intake validate the original graph, including explicit briefing nodes."""
    saved = {}
    _flag(plan, "allow_split_briefing")
    for i,order in enumerate(plan["orders"]):
        if not isinstance(order,dict) or not isinstance(order.get("steps"),list):
            continue
        if order.get("kind")=="briefing":
            raise ValueError("交底类型应填在工序，委托单请标注 has_briefing")
        for j,step in enumerate(order["steps"]):
            if not isinstance(step,dict):
                continue
            if step.get("has_briefing") or step.get("briefing"):
                raise ValueError("工序交底须使用 kind=briefing，交底时长请填 minutes")
            if step.get("kind")=="briefing":
                if step.get("pre_completed") or order.get("pre_completed"):
                    raise ValueError("停机后交底不得标记为提前完成")
                saved[i,j] = step
                order["steps"][j] = dict(step,kind="wait",crew={},grades={},minutes=step.get("minutes",30))
        if order.get("has_briefing") and order.get("briefing")==0:
            raise ValueError("交底标记与零时长冲突")
    return saved


def prepare_short(data, patches=None, decisions=None, *, support=False, strict=True, joint=False):
    """Precheck the original graph before removing completed steps.

    inspect_plan applies temporary values and expands final links on its own copy.
    Keep the original required closure and blocked orders even when a dependency
    has already reached its milestone and the scheduling edge can be removed.
    """
    plan = deepcopy(apply_calendars(data))
    _guard(plan,support,joint=joint)
    briefings = _briefing_steps(plan) if joint else {}
    trace = _decide(plan,[] if decisions is None else decisions,strict)
    checked = inspect_plan(plan,patches)
    for (i,j),step in briefings.items():
        steps = checked["data"]["orders"][i]["steps"]
        steps[j] = dict(step,minutes=steps[j]["minutes"])
    return filter_completed(checked,trace)


def filter_completed(checked, trace):
    """Remove completed edges after graph validation, retaining required order closure."""
    plan = checked["data"]
    ready = set(checked["ready"])
    active = [o for o in plan["orders"] if o["id"] in ready]
    tagged = [(o,s) for o in active for s in o["steps"] if o.get("pre_completed") or s.get("pre_completed")]
    if not tagged:
        return checked,trace
    finished = {(o["id"],s["id"]) for o,s in tagged}
    incoming = defaultdict(set)
    for o in active:
        for s in o["steps"]:
            incoming[o["id"],s["end"]].add((o["id"],s["id"]))
    done_nodes = {node for node,edges in incoming.items() if edges <= finished}
    for o,s in tagged:
        if incoming[o["id"],s["start"]] - finished:
            raise ValueError("提前完成工序存在未完前置")
        if any((d["order"],d["node"]) not in done_nodes for d in o.get("requires",[]) if d["at"]==s["start"]):
            raise ValueError("提前完成工序存在未完跨单前置")
        trace.append(dict(order=o["id"],step=s["id"],action="pre_completed",minutes=s["minutes"]))
    for o in active:
        o["steps"]=[s for s in o["steps"] if (o["id"],s["id"]) not in finished]
    done = {o["id"] for o in active if not o["steps"]}
    plan["orders"] = [o for o in plan["orders"] if o["id"] not in done]
    checked["ready"] = [oid for oid in checked["ready"] if oid not in done]
    checked["required"] = [oid for oid in checked["required"] if oid not in done]
    plan["mutex"] = [pair for pair in plan.get("mutex",[]) if not done.intersection(pair)]
    for o in active:
        links = []
        for d in o.get("requires",[]):
            if (d["order"],d["node"]) in done_nodes:
                if d["order"] not in done and d["order"] not in checked["required"]:
                    raise ValueError("可选项目依赖部分已完前置节点，请先确认整单范围")
            elif any(s["start"]==d["at"] for s in o["steps"]):
                links.append(d)
        o["requires"]=links
    return checked,trace
