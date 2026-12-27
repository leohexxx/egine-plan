"""Scenario comparison. Suggestions never modify source orders or calendars."""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from .dispatch import dispatch, validate_dispatch
from .heuristics import _match
from .qualification import qualified
from .service import demand
from .movements import impact_table, scenarios
from .protection import (changes, execution_snapshot, _fixed, _executing,
                         _locked_steps, _policy_errors)


def signature(case):
    return sha256(json.dumps(case, sort_keys=True, ensure_ascii=False).encode()).hexdigest()




def _approved(case, result, scope="company"):
    """用当前试算输入独立验证，阻止可疑候选进入自动推荐或历史记录。"""
    if result.get("status") != "feasible":
        return False
    if (result.get("verified") is not True or result.get("ok") is not True
            or result.get("errors") or result.get("defects") or result.get("warnings")
            or not all(isinstance(result.get(k), list) for k in ("rows", "selected", "briefings"))
            or result.get("timeline", {}).get("warnings")):
        result.update(status="review", verified=False)
        return False
    check = validate_dispatch(case, result["rows"], result["briefings"], scope)
    check["errors"].extend(_policy_errors(case, result["rows"], result["briefings"]))
    if set(result.get("selected", [])) != {r["order"] for r in result["rows"]}:
        check["errors"].append("入选项目与实际工序不一致")
    check["ok"] = not check["errors"]
    result.update(check)
    if not check["ok"] or check["defects"] or check["timeline"]["warnings"]:
        result.update(status="review", verified=False)
        return False
    return True


def _relocatable(event, now=None):
    return (event.get("category") == "日修" and event.get("movable") is True
            and not _fixed(event) and not event.get("mandatory") and not event.get("predecessor")
            and (now is None or event["begin"] >= now)
            and event.get("priority") not in ("P0", "P1")
            and event.get("trade") and "latest_finish" in event
            and event.get("kind","work")=="work")


def _daily_groups(case):
    """同单多人同时调整。多段、缺施工实绩或未经许可的在施任务不移动。"""
    now = case.get("now")
    groups = defaultdict(list)
    for event in case.get("events", []):
        groups[event.get("order")].append(event)
    for oid, records in groups.items():
        # 已明确完工的先前工序留在个人实际时间轴，后续独立工序可另行协调。
        group = [e for e in records if not (
            now is not None and e["finish"] <= now and (e.get("completed") or e.get("executed")))]
        if not oid or len({tuple(e.get(k) for k in ("step","begin","finish","plant","unit",
                                                    "equipment","remaining")) for e in group}) != 1:
            continue
        if all(_relocatable(e, now) for e in group):
            yield group, False
        elif (type(now) is int and all(
                e.get("category")=="日修" and e.get("kind","work")=="work" and e.get("trade")
                and e.get("movable") is True and e.get("started") is True and e["begin"]<now<=e["finish"]
                and type(e.get("remaining")) is int and e["remaining"]>0
                and type(e.get("latest_finish")) is int
                and e.get("priority") not in ("P0","P1")
                and not any(e.get(k) for k in ("locked","mandatory","predecessor","completed","executed"))
                and (e.get("split", True) is True or e.get("change", True) is True)
                for e in group)):
            yield group, True


def _daily_crew(trial, group, started, start, minutes, result):
    """逐岗位核对原任务、去返程与新定修，再联合匹配，避免把一人重复借给多人岗。"""
    now = trial.get("now")
    choices = []
    for job in group:
        people = sorted(trial["workers"],key=lambda w:w["id"]!=job["worker"])
        options = {}
        for worker in people:
            wid, trade = worker["id"], job["trade"]
            replacement = job["worker"] != wid
            if (worker.get("reserve") or worker.get("simulated")
                    or not qualified(worker,trade,start,start+minutes)
                    or worker["trades"][trade] < job.get("grade",0)
                    or (replacement and job.get("change",True) is not True)):
                continue
            proposed = dict(job,worker=wid,begin=start,finish=start+minutes)
            if started:
                proposed.update(handover=replacement, continued=True)
            trial["events"].append(proposed)
            check = validate_dispatch(trial,result["rows"],result["briefings"])
            trial["events"].pop()
            if not check["ok"] or check["defects"] or check["timeline"]["warnings"]:
                continue
            if now is not None and any(
                    e["kind"]=="transfer" and e["worker"]==wid and e.get("order")==job["order"]
                    and e["finish"]==start and e["begin"]<now
                    for e in check["timeline"]["events"]):
                continue
            options[wid] = proposed
        if not options:
            return None
        choices.append(options)
    slots = sorted(enumerate(choices),key=lambda pair:len(pair[1]))
    selected = _match(slots,lambda _:True)
    if selected:
        return [options[selected[i][0]] for i,options in enumerate(choices)]
    return None


def _move_daily(case):
    """仅试算已授权的日修调整，锁定和已发生时段原样保留。"""
    trial = deepcopy(case)
    now = case.get("now")
    groups = list(_daily_groups(trial))
    if not groups:
        return None
    movable = {id(e) for group,_ in groups for e in group}
    trial["events"] = [e for e in trial["events"] if id(e) not in movable]
    for group,started in groups:
        if started:
            trial["events"].extend(dict(e,finish=now,actual=True,movable=False) for e in group)
    result = dispatch(trial)
    if not _approved(trial, result):
        return None
    suggestions = []
    for group,started in sorted(groups,key=lambda x:min(e["latest_finish"] for e in x[0])):
        first = group[0]
        minutes = first["remaining"] if started else first["finish"]-first["begin"]
        latest = min(e["latest_finish"] for e in group)-minutes
        earliest = max(e.get("earliest",e["begin"]) for e in group)
        if now is not None:
            earliest = max(now,earliest)
        if started and (now-first["begin"]<case["min_segment"]
                        or not all(e.get("split",True) is True for e in group)):
            latest = min(latest,now)
        # 原时刻仍可排时，不为其他任务的协调挪动无关日修。
        starts = list(range(earliest,latest+1,trial["tick"]))
        original = now if started else first["begin"]
        if earliest <= original <= latest:
            starts = [original] + [v for v in starts if v!=original]
        for start in starts:
            proposed = _daily_crew(trial,group,started,start,minutes,result)
            if proposed:
                trial["events"].extend(proposed)
                for before,after in zip(group,proposed):
                    if before != after:
                        suggestions.append(dict(before=before,after=after,
                            preserved=[before["begin"],now] if started else None))
                break
        else:
            return None
    result.update(daily_changes=suggestions)
    return result if _approved(trial, result) else None


def _evaluate(case, result, delta, old):
    if result.get("status") != "feasible" or not result.get("verified"):
        return
    offsets={o["id"]:delta.get(p["plan"],{}).get("offset",0)
             for p in case["plans"] for o in p["orders"]}
    diff=changes(old,result["rows"],offsets) if old else dict(steps=[],workers=[],shift=0)
    oids={o["id"]:o for p in case["plans"] for o in p["orders"]}
    selected=result["selected"]
    totals=result["timeline"]["totals"]
    priority=[sum(oids[k]["priority"]==p for k in selected) for p in ("P1","P2")]
    shift=sum(abs(d.get("offset",0))+d.get("extend",0) for d in delta.values())
    protected=sum(bool(p.get("key_unit")) for p in case["plans"] if p["plan"] in delta)
    costs=dict(transfer=totals["transfer"],standby=totals["wait"],overtime=totals["overtime"],
               splits=result["splits"],replacements=result["replacements"],
               changes=len(diff["steps"]) if case.get("stage")=="issued" else 0,
               loans=len({r["worker"] for r in result["borrowed"]}))
    weight={"splits":20,"replacements":20,"loans":30,"changes":60,**case.get("soft_weights",{})}
    if any(type(v) is not int or v<0 for v in weight.values()):
        raise ValueError("综合权重须为非负整数")
    soft=sum(v*weight.get(k,1) for k,v in costs.items())
    result.update(demand=demand(result["rows"]),priority_counts=priority,changes=diff,
                  offsets=delta,costs=costs,soft_score=soft,
                  rank=[protected,len(delta),shift,-priority[0],-priority[1],
                        len(result.get("daily_changes",[])),soft])


def compare_units(case):
    """优先原窗口和可调日修。必要时在配置预算内检查多台机组联动。"""
    if _executing(case):
        return dict(status="review",snapshot=signature(case),unit=None,company=None,adjust_daily=None,
                    alternatives=[],recommendation=None,execution=execution_snapshot(case),
                    note="执行阶段不自动改排，请核实已发生的工作。")
    budget = case.get("max_scenarios", 128)
    if type(budget) is not int or budget < 1:
        raise ValueError("max_scenarios 须为正整数")
    old = case.get("published_rows", [])
    unit = dispatch(case,"unit")
    base = dispatch(case,"company")
    _approved(case,unit,"unit")
    _approved(case,base)
    _evaluate(case,unit,{},old)
    _evaluate(case,base,{},old)
    entries = [("公司原窗口",base)]
    daily = _move_daily(case)
    if daily:
        _evaluate(case,daily,{},old)
        entries.append(("协调日修",daily))

    total, options = scenarios(case)
    proposals = []
    # 没有触动重点机组的方案，按改变的计划数分层。仍把同层备选完整列出。
    width = 1 if any("rank" in r for _,r in entries) else None
    stop_reason = None
    for delta in options:
        if width and len(delta)>width and not case.get("all_combinations",False):
            stop_reason = "已有未移动重点机组的更少变更方案，停止扩大联动范围"
            break
        if len(proposals)>=budget:
            stop_reason = "已达到试算组合预算"
            break
        trial = deepcopy(case)
        for plan in trial["plans"]:
            if plan["plan"] in delta:
                change = delta[plan["plan"]]
                plan["begin"] += change["offset"]
                plan["window"] += change["extend"]
        result = dispatch(trial)
        if not _approved(trial,result):
            result = _move_daily(trial) or result
        _evaluate(case,result,delta,old)
        label = "、".join(f"{pid} 平移 {v['offset']} 分钟，延长 {v['extend']} 分钟"
                         for pid,v in delta.items())
        if result.get("daily_changes"):
            label += "，协调日修"
        pid = next(iter(delta))
        single = len(delta)==1
        proposals.append(dict(plan=pid if single else None,offset=delta[pid]["offset"] if single else None,
                              extend=delta[pid]["extend"] if single else None,label=label,
                              impacts=impact_table(case,result,delta),
                              adjustments=delta,review="待厂部协调，外部条件须另核",result=result))
        entries.append((label,result))
        if result.get("rank") and result["rank"][0]==0 and width is None:
            width = len(delta)

    legal = [(label,r) for label,r in entries if r.get("status")=="feasible" and r.get("verified")]
    recommendation = min(legal,key=lambda x:x[1]["rank"]) if legal else None
    focus = [p["plan"] for p in case["plans"] if p.get("key_unit")]
    reason = "候选范围内暂无通过复核的组合，不能据此判定无解。"
    impacts = []
    if recommendation:
        best = recommendation[1]
        impacts = impact_table(case,best,best["offsets"])
        protected, changed, minutes = best["rank"][:3]
        preference = (f"重点机组 {', '.join(focus)}，其中 {protected} 台需调整。" if focus
                      else "未指定重点机组。")
        reason = (preference + f"通过复核的方案中，本案调整 {changed} 台，累计移动和延长 {minutes} 分钟。"
                  f"按机组影响、各级完成数、日修调整与综合代价依次比较。建议暂缓 {len(best['deferred'])} 项。")
    output = dict(status="suggested" if recommendation else "unknown",
                  snapshot=signature(case),unit=unit,company=base,adjust_daily=daily,
                  alternatives=proposals,recommendation=recommendation[0] if recommendation else None,
                  recommendation_reason=reason, impacts=impacts,
                  search=dict(configured=total,evaluated=len(proposals),exhausted=total==len(proposals),
                              limit=budget,stop_reason=stop_reason),
                  note="所有结果只供协调。优先在原窗口试排，建议不改变实际业务数据。")
    if case.get("loan_requests"):
        from .loans import loan_capacity
        output["loan_capacity"] = loan_capacity(case)
    return output


def _temporary(case):
    for data in [case, *case["plans"]]:
        if data.get("patches") or data.get("temporary_exceptions"):
            return True
        if any(d.get("action") == "exclude_once" for d in data.get("decisions", [])):
            return True
    return False


def cache_record(case, result):
    """Cache complete assignments only after rechecking them in the source scenario."""
    scope = result.get("scope", "company")
    if (_temporary(case) or _executing(case) or result.get("daily_changes")
            or result.get("offsets") or not _approved(case, deepcopy(result), scope)):
        raise ValueError("只保存原场景中无临时例外且独立校验通过的方案")
    record = dict(snapshot=signature(case), scope=scope, plans=deepcopy(case["plans"]),
                  rows=deepcopy(result["rows"]), briefings=deepcopy(result["briefings"]))
    # 输入版本相同也不能信任单独被改动的排班明细。
    record["checksum"] = signature(record)
    return record


def replay(case, record):
    """Only an intact exact match can reuse rows. Changes require a new calculation."""
    if _executing(case):
        return dict(hit=False, used=False, status="review",execution=execution_snapshot(case),
                    message="执行阶段仅核实已发生记录和建议，不重写计划")
    intact = (not _temporary(case) and isinstance(record, dict)
              and record.get("checksum") == signature({k: v for k,v in record.items() if k != "checksum"}))
    same = intact and signature(case) == record["snapshot"]
    if same:
        rows, briefings = deepcopy(record["rows"]), deepcopy(record["briefings"])
        check = validate_dispatch(case, rows, briefings, record["scope"])
        if (check["ok"] and not check["defects"] and not check["timeline"]["warnings"]
                and not _policy_errors(case, rows, briefings)):
            return dict(hit=True, used=True, hint_used=False, status="revalidated",
                        rows=rows, briefings=briefings, **check)

    # 相似计划只能借用未变化标准项目的先后提示，不继承人员、时段或临时例外。
    prior = defaultdict(list)
    positions = {}
    if intact and not same:
        for i, row in enumerate(record["rows"]):
            positions.setdefault(row["order"], i)
        for plan in record["plans"]:
            for order in plan["orders"]:
                if order["id"] in positions:
                    prior[plan["plant"],plan["unit"],plan.get("type"),order["standard"]].append(order)

    warm = deepcopy(case)
    matched = []
    for plan in warm["plans"]:
        key = {}
        for order in plan["orders"]:
            previous = prior.get((plan["plant"],plan["unit"],plan.get("type"),order.get("standard")), [])
            if len(previous) == 1 and dict(previous[0], id=order["id"]) == order:
                key[order["id"]] = positions[previous[0]["id"]]
                matched.append(order["id"])
        plan["orders"].sort(key=lambda o: key.get(o["id"], len(positions) + 1))

    scope = case.get("scope", record["scope"] if intact else "company")
    cold = dispatch(case, scope)
    candidates = [(False,cold)]
    if matched and case["plans"] != warm["plans"]:
        candidates.append((True,dispatch(warm, scope)))
    for _, result in candidates:
        if _approved(case, result, scope):
            _evaluate(case,result,{},case.get("published_rows",[]))
    feasible = [(hint,r) for hint,r in candidates if r.get("status")=="feasible" and r.get("verified")]
    hint, chosen = min(feasible,key=lambda x:x[1]["rank"]) if feasible else (False,cold)
    return dict(hit=False, used=False, hint_used=hint, matched=matched, result=chosen,
                status=chosen["status"])
