"""Scenario comparison. Suggestions never modify source orders or calendars."""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json
from .dispatch import dispatch, validate_dispatch
from .forecast import _day
from .heuristics import _match
from .qualification import certified, qualified
from .intake import _reach
from .daily_network import network, check_daily
from .service import demand
from .movements import impact_table, scenarios
from .protection import (changes, deferral_checks, execution_snapshot, _fixed, _executing,
                         _locked_steps, _policy_errors, lock_modes)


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
    return (event.get("category") == "日修" and event.get("movable", True) is True
            and not _fixed(event) and not event.get("mandatory") and not event.get("predecessor")
            and event.get("actual_begin") is None and event.get("actual_finish") is None
            and (now is None or event["begin"] >= now)
            and event.get("priority") not in ("P0", "P1")
            and event.get("trade") and type(event.get("latest_finish")) is int
            and event.get("kind","work")=="work")


def _daily_protected(case):
    roots, needs = set(), defaultdict(set)
    for event in case.get("events", []):
        oid = event.get("order")
        if not oid:
            continue
        if (event.get("priority") in ("P0", "P1") or event.get("mandatory")
                or event.get("predecessor") or event.get("locked") or lock_modes(event)):
            roots.add(oid)
        for link in event.get("requires", []):
            needs[oid].add(link["order"] if isinstance(link, dict) else link)
    return _reach(roots, needs)


def _daily_groups(case, groups, sequence):
    """同工序多人一起调整。没有明确先后顺序的多段任务和不明实绩不动。"""
    now = case.get("now")
    protected = _daily_protected(case)
    for key in sequence:
        oid, records = key[0], groups[key]
        # 已明确完工的先前工序留在个人实际时间轴，后续独立工序可另行协调。
        group = [e for e in records if not (
            now is not None and e["finish"] <= now and (e.get("completed") or e.get("executed")))]
        if not oid or oid in protected or len({tuple(e.get(k) for k in ("step","begin","finish","plant","unit",
                                                    "equipment","remaining")) for e in group}) != 1:
            continue
        if any(e.get("actual_finish") is not None or e.get("actual_begin") is not None
               or e.get("completed") or e.get("executed") for e in group):
            continue
        if all(_relocatable(e, now) for e in group):
            yield key, group, False
        elif (type(now) is int and all(
                e.get("category")=="日修" and e.get("kind","work")=="work" and e.get("trade")
                and e.get("movable") is True and e.get("started") is True and e["begin"]<now<=e["finish"]
                and type(e.get("remaining")) is int and e["remaining"]>0
                and type(e.get("latest_finish")) is int
                and e.get("priority") not in ("P0","P1")
                and not any(e.get(k) for k in ("locked","mandatory","predecessor","completed","executed"))
                and (e.get("split", True) is True or e.get("change", True) is True)
                for e in group)):
            yield key, group, True


def _daily_crew(trial, group, started, start, minutes, result):
    """逐岗位核对原任务、去返程与新定修，再联合匹配，避免把一人重复借给多人岗。"""
    now = trial.get("now")
    choices = []
    for job in group:
        names = job.get("certificates", {})
        if isinstance(names, dict):
            if set(names) - {e["trade"] for e in group}:
                return None
            names = names.get(job["trade"], [])
        people = sorted(trial["workers"],key=lambda w:w["id"]!=job["worker"])
        options = {}
        for worker in people:
            wid, trade = worker["id"], job["trade"]
            replacement = job["worker"] != wid
            if (worker.get("reserve") or worker.get("simulated")
                    or not qualified(worker,trade,start,start+minutes)
                    or not certified(worker,names,start,start+minutes)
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
    try:
        nodes, parents, sequence = network(trial.get("events",[]))
    except ValueError:
        return None
    groups = list(_daily_groups(trial,nodes,sequence))
    if not groups:
        return None
    ends = {k:max(e["finish"] for e in records) for k,records in nodes.items()}
    movable = {id(e) for _,group,_ in groups for e in group}
    trial["events"] = [e for e in trial["events"] if id(e) not in movable]
    for _,group,started in groups:
        if started:
            trial["events"].extend(dict(e,finish=now,actual=True,movable=False) for e in group)
    result = dispatch(trial)
    if not _approved(trial, result):
        return None
    suggestions = []
    for key,group,started in groups:
        first = group[0]
        minutes = first["remaining"] if started else first["finish"]-first["begin"]
        latest = min(e["latest_finish"] for e in group)-minutes
        earliest = max(e.get("earliest",e["begin"]) for e in group)
        earliest = max(earliest,max((ends[p] for p in parents[key]),default=earliest))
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
                ends[key] = start+minutes
                for before,after in zip(group,proposed):
                    if before != after:
                        suggestions.append(dict(before=before,after=after,
                            preserved=[before["begin"],now] if started else None))
                break
        else:
            return None
    try:
        check_daily(trial["events"])
    except ValueError:
        return None
    result.update(daily_changes=suggestions, read_only=True, daily_network_verified=True,
                  management_required=any(s["preserved"] is not None for s in suggestions))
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
    # deferred 是所有未排入的单，只有通过暂缓资格核对的 P2 才能建议暂缓。
    skipped = set(result["deferred"])
    confirm = {oid for oid in skipped if oids[oid]["priority"] == "P1"}
    suggest = skipped.intersection(result["eligible_deferrals"])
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
                  to_confirm=sorted(confirm), suggest_defer=sorted(suggest),
                  protected_unselected=sorted(skipped - confirm - suggest),
                  offsets=delta,costs=costs,soft_score=soft,
                  rank=[protected,len(delta),shift,-priority[0],-priority[1],
                        len(result.get("daily_changes",[])),soft])


def _show_deferrals(case, result):
    """公司协调页逐单提示，保持多起点搜索的评分和存档结构不变。"""
    if result.get("status") != "feasible" or not result.get("verified"):
        return
    skipped = set(result["deferred"])
    orders = {o["id"]: o for p in case["plans"] for o in p["orders"]
              if o["id"] in skipped and o["priority"] == "P2"}
    checks = deferral_checks(case, orders) if orders else {}
    result["deferral_checks"] = [checks[k] for k in sorted(checks)]
    result["deferral_warnings"] = [
        f"{k} {checks[k]['status']}，请点检员核对优先级和下次窗口"
        for k in sorted(checks) if checks[k]["status"] != "未超最晚期限"]


def staffing_by_period(case, result):
    """按已核实名时间段给出本单位缺口下界。不同时间安排的缺口可能不同。"""
    if result.get("status") != "feasible" or not result.get("verified"):
        return None
    owners = {o["id"]:o.get("company") for p in case["plans"] for o in p["orders"]}
    demand_by_step = {(o["id"],s["id"]):s.get("crew",{}) for p in case["plans"]
                      for o in p["orders"] for s in o["steps"]}
    staff = {w["id"]:w for w in case["workers"] if not w.get("reserve") and not w.get("simulated")}
    local = defaultdict(list)
    for w in staff.values():
        for t in w["trades"]:
            local[w.get("company"),t].append(w)
    changes = defaultdict(lambda: defaultdict(list))
    for r in result["rows"]:
        for trade, names in r["crew"].items():
            group = owners[r["order"]], trade
            needed = demand_by_step[r["order"],r["step"]][trade]
            changes[group][r["begin"]].append((1,names,needed))
            changes[group][r["finish"]].append((-1,names,needed))
    periods = []
    for (company,trade),events in changes.items():
        active, required = set(), 0
        times = sorted(events)
        for a,b in zip(times,times[1:]):
            for direction, names, needed in sorted(events[a]):
                required += direction*needed
                if direction < 0:
                    active.difference_update(names)
                else:
                    active.update(names)
            if not active:
                continue
            foreign = sorted(w for w in active if staff[w].get("company")!=company)
            lower = 0
            if not company:
                lower = None
            elif foreign:
                # 用本单位可能合格的最大人数计算保守下界，不把跨单位派工量当成最少缺员量。
                supply = sum(qualified(w,trade,a,b) for w in local[company,trade])
                lower = max(0,required-supply)
            periods.append(dict(company=company,trade=trade,begin=a,finish=b,required=required,
                                assigned=len(active),unfilled=max(0,required-len(active)),local_shortfall_min=lower,
                                support=[dict(worker=w,source=staff[w].get("company")) for w in foreign]))
    return dict(periods=periods, unscheduled=sorted(result.get("deferred",[])),
                scope="按已核施工时段统计。单位缺口下界仅扣本单位具备有效工种的名册人数，未排单无确定时段。")


def _choice_summary(report):
    label = report["recommendation"]
    if not label:
        return dict(status=report["status"], verified=False, recommendation=None)
    result = (report["company"] if label == "公司原窗口" else
              report["adjust_daily"] if label == "协调日修" else
              next(p["result"] for p in report["alternatives"] if p["label"] == label))
    diff = result["changes"]
    return dict(status=result["status"], verified=result["verified"], recommendation=label,
                selected=result["selected"], deferred=result["deferred"], people=result["people"],
                resume=result["resume"], changed_workers=len(diff["workers"]),
                changed_steps=len(diff["steps"]), changes=diff, window_changes=result["offsets"],
                daily_changes=result.get("daily_changes", []), costs=result["costs"],
                rows=result["rows"], briefings=result["briefings"], impacts=report["impacts"])


def compare_units(case):
    """下发后再用相同硬约束试算一次，关闭原安排软偏好只作对照。"""
    if not _executing(case) and any(e.get("category")=="日修" for e in case.get("events",[])):
        try:
            check_daily(case["events"])
        except ValueError as exc:
            return dict(status="review",snapshot=signature(case),unit=None,company=None,adjust_daily=None,
                        read_only=True, alternatives=[],recommendation=None,protected_daily=[],
                        recommendation_reason=str(exc),note="日修依赖待管理组核实，原安排未改动")
    if "external" in case and not _executing(case):
        from .external import normalize_external
        case=normalize_external(case)
    report = _compare_scenarios(case)
    if report.get("execution") is not None:
        return report
    report["read_only"] = True
    if case.get("resource_mode")=="joint":
        from .constraints import resource_options
        resource_options(case,report)
    if case.get("events"):
        protected = _daily_protected(case)
        report["protected_daily"] = [
            dict(order=e["order"], worker=e["worker"], begin=e["begin"], finish=e["finish"],
                 reason="保护项目、锁定任务或必要前置，仅供管理组核实")
            for e in case["events"] if e.get("category") == "日修" and e.get("order") in protected]
    if case.get("stage") == "issued":
        if not case.get("published_rows"):
            report["stability_comparison"] = dict(status="review", reason="缺少已下发实名安排，无法核实变动")
            return report
        # 仍保留 published_rows、交底记录、now 及全部锁；阶段只影响软代价和派工偏好。
        trial = _compare_scenarios(dict(case, stage="draft"))
        stable, alternative = _choice_summary(report), _choice_summary(trial)
        report["stability_comparison"] = dict(
            status="compared" if stable["verified"] and alternative["verified"] else "review",
            stable=stable, reoptimized=alternative, read_only=True,
            note="下发后优先稳定。重新优化仅取消软偏好，硬锁不变。整次移窗和额外工序偏移分别统计。")
    return report


def _compare_scenarios(case):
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
    unit_ok = _approved(case,unit,"unit")
    base_ok = _approved(case,base)
    _evaluate(case,unit,{},old)
    _evaluate(case,base,{},old)
    # 统筹搜索可能先抢用另一单位的稀缺人选。单位自排若更优，必须再按
    # 公司约束复核整张班表，且保留原搜索结果以便回看两次计算。
    company_search = None
    if unit_ok and (not base_ok or unit["rank"] < base["rank"]):
        candidate = dict(deepcopy(unit), scope="company", candidate_source="unit_rechecked")
        if _approved(case, candidate, "company"):
            _evaluate(case, candidate, {}, old)
            if not base_ok or candidate["rank"] < base["rank"]:
                company_search, base = base, candidate
    _show_deferrals(case, unit)
    _show_deferrals(case, base)
    entries = [("公司原窗口",base)]
    daily = _move_daily(case)
    if daily:
        _evaluate(case,daily,{},old)
        _show_deferrals(case, daily)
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
                initial_day = plan["begin"] // 1440
                plan["begin"] += change["offset"]
                plan["window"] += change["extend"]
                # 日期跟随试算开工日。跨午夜不足 24 小时的移窗也要重核延期边界。
                days = plan["begin"] // 1440 - initial_day
                if days and plan.get("date") is not None:
                    plan["date"] = (_day(plan["date"]) + timedelta(days=days)).isoformat()
        result = dispatch(trial)
        if not _approved(trial,result):
            result = _move_daily(trial) or result
        _evaluate(case,result,delta,old)
        _show_deferrals(trial, result)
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
        source = "采用通过公司复核的单位自排方案。" if best.get("candidate_source") == "unit_rechecked" else ""
        reason = (preference + source + f"通过复核的方案中，本案调整 {changed} 台，累计移动和延长 {minutes} 分钟。"
                  f"按机组影响、各级完成数、日修调整与综合代价依次比较。"
                  f"P1 待协调 {len(best['to_confirm'])} 项，P2 建议暂缓 {len(best['suggest_defer'])} 项。")
        if best["protected_unselected"]:
            reason += f"另有 {len(best['protected_unselected'])} 项受保护的未排项目需核实。"
        if best.get("management_required"):
            reason += "含在施日修调整建议，先核实剩余工时，由管理组确认暂停或接替。"
        if best["deferral_warnings"]:
            reason += best["deferral_warnings"][0] + "。"
            if len(best["deferral_warnings"]) > 1:
                reason += f"共 {len(best['deferral_warnings'])} 项延期提醒，详见逐单核查。"
    output = dict(status="suggested" if recommendation else "unknown",
                  snapshot=signature(case),unit=unit,company=base,adjust_daily=daily,
                  alternatives=proposals,recommendation=recommendation[0] if recommendation else None,
                  recommendation_reason=reason, impacts=impacts,
                  deferral_checks=best["deferral_checks"] if recommendation else [],
                  deferral_warnings=best["deferral_warnings"] if recommendation else [],
                  search=dict(configured=total,evaluated=len(proposals),exhausted=total==len(proposals),
                              limit=budget,stop_reason=stop_reason),
                  note="所有结果只供协调。优先在原窗口试排，建议不改变实际业务数据。")
    if company_search is not None:
        output["company_search"] = company_search
    if recommendation:
        output["staffing"] = staffing_by_period(case,best)
        output["staffing"]["reference"] = recommendation[0]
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
