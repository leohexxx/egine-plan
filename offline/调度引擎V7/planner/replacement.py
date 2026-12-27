"""Q87. Audit unit replacement and project completion independently on forecast copies."""
from datetime import timedelta

from .forecast import _day, _integer, _key, _months, _period, _span, _flag
from .protection import _fixed


def guard_source(row, plan, starts):
    rule = row["replacement"]
    rule["relation_confirmed"] = rule["confirmed"]
    def protected(item):
        return (_fixed(item) or item.get("stage")=="executing" or item.get("actual_rows")
                or item.get("actual_begin") is not None or item.get("actual_finish") is not None)
    locked = protected(plan)
    for item in plan.get("orders",[]):
        if not item.get("active",True):
            continue
        stats = starts[item["id"]]
        if (protected(item) or any(protected(step) for step in item.get("steps",[]))
                or stats["workers"] or stats["project_end"] or stats["day_ends"]):
            locked = True
    if locked:
        rule["confirmed"] = False
        row["notes"].append("短修或原单已有锁定或施工记录，保留原单交管理组")
    return not rule["confirmed"]


def check_deferral(row, detail, item, standard, inclusive):
    """A recorded decision can remain pending even when the route has been specified."""
    dates = _period(standard,inclusive) if standard.get("kind")=="周期" else None
    earliest = [_day(r["earliest"]) for r in (item,standard) if r.get("earliest")]
    latest = [_day(r["latest"]) for r in (item,standard) if r.get("latest")]
    if dates:
        earliest.append(dates[0])
        latest.append(dates[2])
    reason = None
    next_date = detail.get("next_date")
    if not next_date:
        reason = "缺少下次窗口"
    elif not latest or not standard:
        reason = "缺少可核实的项目最迟日期或维标"
    else:
        day = _day(next_date)
        if day<=_day(row["date"]):
            reason = "下次窗口须晚于本次"
        elif day>min(latest):
            reason = "下次窗口超过最迟日期"
        elif earliest and day<max(earliest):
            reason = "下次窗口早于允许日期"
    detail.update(latest=min(latest).isoformat() if latest else None, confirmed=reason is None)
    if reason:
        row["disposition"].setdefault("blocked_deferrals",[]).append(item["id"])
        row["notes"].append(f"{item['id']} {reason}，延期待核")
        detail["reason"] = reason


def cycle_updates(data, plans, rows, simulate, standards):
    evidence = {}
    if not simulate:
        records = data.get("replacement_completions",[])
        if not isinstance(records,list):
            raise ValueError("长修实施记录须为列表")
        for item in records:
            short = _key(item,"short_plan")
            if short in evidence or short not in rows or _key(item,"long_plan")!=rows[short].get("covered_by"):
                raise ValueError("重复或不匹配的长短修实绩")
            evidence[short] = item
    for short,row in rows.items():
        if "replacement" not in row:
            continue
        rule, trace = row["replacement"],row["disposition"]
        target = rows[row["covered_by"]]
        blocked = set(trace["unresolved"]+trace.get("blocked_deferrals",[]))
        for order in row["orders"]:
            if order["id"] in blocked and order["priority"] in ("P0","P1"):
                label = "必须承接" if order["priority"]=="P0" else "优先承接，不能转入则协调"
                row["notes"].append(f"{order['id']} {label}")
        ready = bool(rule["confirmed"] and not blocked and not row["errors"] and target["dispatch_ready"])
        rule.update(confirmation_ready=ready,confirmed=ready)
        if not ready:
            target["dispatch_ready"] = False
            if trace.get("blocked_deferrals"):
                target["notes"].append(f"{short} 延期窗口或期限未核实，暂缓正式派工")
        moved = {x["order"] for x in trace["decisions"] if x["action"]=="move"}
        projects = {o["id"]:dict(standard=o["standard"],refreshed=False,
                    last_done=standards.get(o["standard"],{}).get("last_done")) for o in row["orders"]}
        result = dict(refreshed=False,last_done=plans[short].get("last_done"),next_due=None,projects=projects)
        row["cycle_update"] = result
        record = evidence.get(short)
        if not ready or not record or simulate:
            continue
        if (record.get("simulated") or record.get("simulation_only") or record.get("cancelled")
                or not _flag(record,"completed",True)):
            row["notes"].append("长修未实际完工，仅保留原周期")
            continue
        start = _day(record.get("performed_on"))
        finish = _day(record.get("completed_on"))
        a,b = _span(target)
        if not (a.date()<=start<=(b-timedelta(microseconds=1)).date()
                and start<=finish<=_day(data["as_of"])):
            raise ValueError("长修实际实施日须在窗口内，完工日须在实施日至测算日之间")
        done = record.get("completed_orders",[])
        if (not isinstance(done,list) or not all(isinstance(x,str) for x in done)
                or len(done)!=len(set(done)) or set(done)-moved):
            raise ValueError("只可登记已承接且实际完成的项目，不得重复或计入延期项目")
        for oid in done:
            project = projects[oid]
            if project["last_done"] and _day(project["last_done"])>start:
                raise ValueError("不得覆盖更新的项目实绩")
            project.update(refreshed=True,last_done=start.isoformat())
        if not _flag(record,"assumes_short_cycle"):
            continue
        approver = _key(record,"management_confirmed_by")
        spec = plans[short]
        if result["last_done"] and _day(result["last_done"])>start:
            raise ValueError("不得覆盖更新的短修实绩")
        if "cycle_days" in spec and "cycle_months" in spec:
            raise ValueError("短修周期不能同时指定天和月")
        if "cycle_days" in spec:
            next_day = start+timedelta(days=_integer(spec["cycle_days"],1))
        elif "cycle_months" in spec:
            next_day = _months(start,_integer(spec["cycle_months"],1))
        else:
            next_day = None
            row["notes"].append("未提供机组短周期，保留实施日，无法推断下次日期")
        result.update(refreshed=True,last_done=start.isoformat(),management_confirmed_by=approver,
                      next_due=next_day.isoformat() if next_day else None)
