"""Q56: explicit cross-team arrivals, always derived from existing occupied time."""


def temporary_index(case, orders, plans):
    """Never infer a temporary assignment from different companies, shifts or skills."""
    entries = case.get("temporary_transfers", [])
    if not isinstance(entries, list):
        raise ValueError("temporary_transfers 需为临时跨组调入列表")
    if not entries:
        return {}
    staff = {w["id"]: w for w in case["workers"]}
    keys = {"worker","order","plan","team","from_team"}
    index = {}
    for entry in entries:
        if (not isinstance(entry,dict) or entry.keys() - keys - {"preparation_event"} or
                any(not isinstance(entry.get(k),str) or not entry[k].strip() for k in keys)):
            raise ValueError("临时调入须提供计划、委托单、人员、原班组与目标班组")
        oid, wid = entry["order"], entry["worker"]
        worker, order = staff.get(wid), orders.get(oid)
        if not worker or worker.get("simulated") or worker.get("reserve"):
            raise ValueError(f"{wid} 临时调入必须来自可派的在册人员")
        if (not order or entry["plan"] != plans[oid]["plan"] or entry["team"] != order.get("team")
                or entry["from_team"] == entry["team"]
                or worker.get("team",entry["from_team"]) != entry["from_team"]):
            raise ValueError(f"{wid}/{oid} 临时调入的计划、人员归属或目标班组不符")
        if (oid,wid) in index:
            raise ValueError(f"{wid}/{oid} 重复临时调入记录")
        if (any(row["order"]==oid and any(wid in ids for ids in row["crew"].values())
                for row in case.get("published_rows",[])) or
            any(row["plan"]==entry["plan"] and row["team"]==entry["team"] and wid in row["workers"]
                for row in case.get("published_briefings",[]))):
            raise ValueError(f"{wid}/{oid} 原已排人员不得改作临时调入以替代正式交底")
        event = entry.get("preparation_event")
        if "preparation_event" in entry and (not isinstance(event,str) or not event.strip()):
            raise ValueError("到岗准备需引用非空的既有事件编号")
        if event:
            matching = [e for e in case.get("events",[]) if e.get("event_id")==event]
            p = plans[oid]
            if (len(matching)!=1 or matching[0].get("purpose")!="arrival_preparation"
                    or matching[0].get("kind")!="work" or matching[0].get("worker")!=wid
                    or matching[0].get("plan",p["plan"])!=p["plan"]
                    or matching[0].get("team",entry["team"])!=entry["team"]
                    or matching[0].get("plant")!=p["plant"] or matching[0].get("unit")!=p["unit"]
                    or matching[0].get("equipment")!=order["equipment"]
                    or type(matching[0].get("begin")) is not int or matching[0]["begin"]<p["begin"]
                    or type(matching[0].get("finish")) is not int
                    or not matching[0]["begin"]<matching[0]["finish"]<=p["begin"]+p["window"]):
                raise ValueError(f"{wid}/{oid} 到岗准备记录缺失、重复或人员、地点、时段不符")
        index[oid,wid] = entry
    return index


def review_temporary(index, starts, timeline, attendance, groups, orders):
    """Require evidence on the actual timeline. A planned interval never attests completion."""
    records, pending = [], []
    for key,first in sorted(starts.items()):
        oid,wid = key
        entry = index[key]
        group = entry["plan"],entry["team"]
        event_id = entry.get("preparation_event")
        duty = [e for e in timeline.get("events",[]) if e["worker"]==wid and e["finish"]<=first]
        kind,period = "pending",None
        formal = attendance.get((*group,wid))
        if formal is not None and formal<=first:
            kind = "formal"
        elif event_id:
            period = next((e for e in duty if e["kind"]=="work" and e.get("event_id")==event_id),None)
            if period:
                kind = "preparation"
        else:
            period = next((e for e in duty if e["kind"]=="transfer" and e.get("order")==oid
                            and e["finish"]==first and e["finish"]>e["begin"]),None)
            if period:
                kind = "transfer"
        reason = "已有准备或转场覆盖，临时补交底由现场落实"
        if kind=="formal":
            reason = "已纳入同组正式交底安排，无需重复占时"
        if orders[oid].get("briefing") and group not in groups:
            kind,reason = "pending","缺少原班组正式交底，临时补交底不能替代"
        elif kind=="pending":
            reason = "未核实首次施工前的到岗准备或实际转场，请现场确认"
        if kind=="pending":
            pending.append(f"{wid}/{oid} 补交底待核实，{reason}")
        row = dict(entry,first_use=first,coverage=kind,additional_minutes=0,
                   completion_confirmed=False,message=reason)
        if period:
            row["existing_interval"]=[period["begin"],period["finish"]]
        records.append(row)
    return records,pending
