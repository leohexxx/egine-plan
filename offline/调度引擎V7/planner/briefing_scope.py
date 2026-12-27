"""Bridge short-window minutes to joint dispatch for work with team briefings."""
from collections import defaultdict
from copy import deepcopy
from graphlib import TopologicalSorter
from time import perf_counter

from .dispatch import SearchDeadline, dispatch, prepare, validate_dispatch
from .inputs import ranges
from .joint_support import _usage as support_usage, compare_joint
from .scoring import metrics


def _duration(order):
    explicit = next((s["minutes"] for s in order["steps"] if s.get("kind")=="briefing"),None)
    return explicit if explicit is not None else order.get("briefing",30 if order.get("has_briefing") else 0)


def needs_joint(plan):
    return bool(plan["orders"]) and (plan.get("resource_mode","off")!="off" or "min_segment" in plan or any(
        _duration(o) or any(s.get("split") or s.get("change") for s in o["steps"])
        for o in plan["orders"]))


def minimum_window(plan):
    """Unbounded workforce, no travel or calendar losses. Only a necessary bound.

    Each task waits for all incoming edges, including cross-order milestones.
    A shared briefing is a release time, never an additive charge per order.
    """
    incoming, steps, edges = defaultdict(set),{},{}
    for order in plan["orders"]:
        oid=order["id"]
        duration=_duration(order)
        for step in order["steps"]:
            key=oid,step["id"]
            incoming[oid,step["end"]].add(key)
            steps[key]=(order,step,duration if step.get("crew") and step.get("kind")!="briefing" else 0)
    for key,(order,step,_) in steps.items():
        start=step["start"]
        deps=edges[key]=set(incoming[key[0],start])
        for d in order.get("requires",[]):
            if d["at"]==start:
                deps.update(incoming[d["order"],d["node"]])
    finish={}
    for key in TopologicalSorter(edges).static_order():
        _,step,release=steps[key]
        start=max((finish[p] for p in edges[key]),default=0)
        finish[key]=max(start,release)+step["minutes"]
    return plan["delivery"]+max(finish.values(),default=0)+plan["restart"]


def _case(data, fixed):
    """The short API uses relative rows and calendars, absolute start and daily night rules."""
    origin=data.get("start_minute")
    if (type(origin) is not int or not data.get("rules") or
            any(not isinstance(data.get(k),str) or not data[k].strip() for k in ("plan","plant","unit"))):
        raise ValueError("集中交底需有计划、厂部、机组、start_minute 和个人工时规则")
    if type(data.get("allow_night")) is not bool:
        raise ValueError("集中交底须明确计划是否允许夜间施工 allow_night")
    if origin % data["tick"]:
        raise ValueError("联合施工按绝对分钟网格排程，停机起点未对齐 tick，请使用能表示该起点的步长")

    def clock(pairs):
        return [[a+origin,b+origin] for a,b in ranges(pairs)]

    plan={key:deepcopy(data[key]) for key in (
        "plan","plant","unit","window","delivery","restart","allow_night","allow_split_briefing",
        "orders","mutex") if key in data}
    plan["begin"]=origin
    if "overtime" in data:
        plan["overtime"]=clock(data["overtime"])
    if "allowed_windows" in data:
        plan["allowed_windows"]=[[a+origin,b+origin] for a,b in data["allowed_windows"]]
    lengths={}
    for o in plan["orders"]:
        if fixed:
            o["priority"]="P0"
        o.setdefault("equipment",data.get("equipment"))
        if not o.get("equipment"):
            raise ValueError("集中交底须提供作业设备编码")
        duration=_duration(o)
        if duration and (not isinstance(o.get("team"),str) or not o["team"].strip()):
            raise ValueError(f"{o['id']} 交底缺少派工班组 team")
        if duration and lengths.setdefault(o["team"],duration)!=duration:
            raise ValueError("同一班组交底时长冲突，请确认后再排程")
        for row in [o,*o["steps"]]:
            if "overtime" in row:
                row["overtime"]=clock(row["overtime"])
        for s in o["steps"]:
            for k in ("earliest","latest_finish"):
                if k in s:
                    if type(s[k]) is not int:
                        raise ValueError("工序独立时窗须为相对停机的整数分钟")
                    s[k]+=origin
    workers=deepcopy(data["workers"])
    for w in workers:
        if w.get("simulated"):
            if len(w["trades"])!=1 or w.get("standby") or w.get("busy") or w.get("reserve"):
                raise ValueError("短班增援仅支持单工种、无既往工作及条件待命的模拟人员")
            w["main"]=next(iter(w["trades"]))
        if "normal" in w:
            w.setdefault("overtime",w["available"])
        for k in ("normal","available","overtime","busy","unavailable","rest_periods"):
            if k in w:
                w[k]=clock(w[k])
        for k in ("shifts","validity","certificates"):
            if k in w:
                w[k]={name:clock(periods) for name,periods in w[k].items()}
        for event in w.get("busy_locations",[]):
            event["begin"]+=origin
            event["finish"]+=origin
    # Company templates were expanded on the relative clock by prepare_short.
    # Preserve strictness but do not intersect absolute shifts with raw templates.
    case={k:deepcopy(data[k]) for k in ("rules","tick","weights","experience_weights","tolerances","strict_overtime")
          if k in data}
    case.update(min_segment=data.get("min_segment",data["tick"]),plans=[plan],workers=workers,events=[])
    if data.get("resource_mode","off")!="off":
        case["resource_mode"]=data["resource_mode"]
        for key in ("resources","resource_bookings"):
            if key in data:
                case[key]=deepcopy(data[key])
        for resource in case.get("resources",[]):
            for k in ("available","unavailable"):
                if k in resource:
                    resource[k]=clock(resource[k])
        for entry in case.get("resource_bookings",[]):
            entry["begin"]+=origin
            entry["finish"]+=origin
    return case


def _record(case, data, candidate, support):
    """Recompute every accepted result, including merged rosters and simulated person time."""
    check=validate_dispatch(case,candidate["rows"],candidate["briefings"],allow_simulated=support)
    timeline=check["timeline"]
    if not check["ok"] or check["defects"] or timeline["warnings"]:
        return None
    origin=data["start_minute"]
    def relative(row):
        return dict(row,begin=row["begin"]-origin,finish=row["finish"]-origin)
    rows=[relative(r) for r in candidate["rows"]]
    sessions=[relative(b) for b in candidate["briefings"]]
    staff={w["id"]:w for w in case["workers"]}
    active={w for r in rows for ids in r["crew"].values() for w in ids if staff[w].get("simulated")}
    usage,by_trade=support_usage(timeline,active,staff)
    for entry in usage.values():
        entry["periods"]=[relative(r) for r in entry["periods"]]
        entry["gaps"]=[[a-origin,b-origin] for a,b in entry["gaps"]]
    totals=timeline["totals"]
    audit=dict(timeline,checked=True,status="valid")
    record=metrics(data,rows)
    if "resource_review" in check:
        record.update(resource_review=check["resource_review"],resource_clock="absolute",
                      constraints_verified=check["constraints_verified"])
    record.update(rows=rows,briefings=sessions,timeline=audit,verified=True,
                  business_verified=True,model_verified=True,added=len(active),
                  by_trade=by_trade,support=usage,added_minutes=sum(w["total"] for w in usage.values()),
                  overtime=totals["overtime"],briefing_minutes=totals["briefing"],
                  occupied_minutes=totals["work"]+totals["briefing"]+totals["transfer"],
                  occupied_peak=max((r["occupied"] for r in timeline["curves"]),default=0),
                  transfer=totals["transfer"],splits=check["splits"],replacements=check["replacements"])
    return record


def solve_joint(data, mode, *, seconds, compare=True, tolerance=0):
    """Search joint candidates, retaining short API units and priority/tolerance rules."""
    if type(tolerance) is not int or tolerance<0:
        raise ValueError("容差需为非负整数")
    started=perf_counter()
    case=_case(data,mode!="select")
    _,_,steps,_,defects,_,_=prepare(case)
    if defects:
        raise ValueError(f"交底清单未通过联合预检 {defects}")
    support=mode=="support"
    result=dict(mode=mode,tolerance=tolerance,optimality_proven=False,engine="联合交底调度")
    if mode!="select":
        bound=result["minimum_window"]=minimum_window(data)
        if bound>data["window"]:
            return dict(result,status="infeasible",hours_status="no_solution",
                        message=f"交付、交底、串行工序和试车至少需 {bound} 分钟，补人无法压缩至原窗口。")
    pool=[]
    def keep(candidate):
        item=_record(case,data,candidate,support)
        if item and (mode=="select" or not item["deferred"]):
            pool.append(item)

    deadline=started+seconds
    real=[w for w in case["workers"] if not w.get("simulated")]
    simulated=[w for w in case["workers"] if w.get("simulated")]
    attempts=[dict(case,workers=real),case] if simulated else [case]
    for attempt in attempts:
        try:
            trial=dispatch(attempt,allow_simulated=support,deadline=deadline)
            if "resource_review" in trial and case.get("resource_mode")=="joint" and not trial["verified"]:
                result["resource_review"]=trial["resource_review"]
                if trial.get("personnel_verified"):
                    result["personnel_trial"]=dict(rows=trial.get("rows",trial.get("personnel_trial",{}).get("rows",[])),
                                                   clock="absolute",verified=False)
        except SearchDeadline:
            break
        if trial["status"]=="invalid" and trial.get("errors") and not trial.get("rows"):
            raise ValueError(f"集中交底人员时间轴无效 {trial['errors']}")
        if trial.get("verified") and trial["status"]=="feasible":
            keep(trial)
            if support and pool and not pool[-1]["added"]:
                break

    # Enumerate additional non-split candidates on the same fixed list. The
    # joint constructor above can also hand over work or split a long task.
    remaining=deadline-perf_counter()
    if (remaining>0 and (mode!="select" or not pool) and len(steps)<=24 and len(case["workers"])<=40
            and not (support and pool and not pool[-1]["added"])):
        bounded=compare_joint(dict(case,workers=real,support_pool=simulated),
                              seconds=remaining,max_nodes=3000)
        if bounded["verified"]:
            for key in ("support","time","time_balanced","overtime","overtime_balanced"):
                keep(bounded[key])
        result["search_stop"]=bounded["stats"]["stop"]
    if not pool:
        if "resource_review" in result:
            return dict(result,status="unknown",hours_status="no_solution",
                        message="施工设备资料不完整或存在占用冲突，请核实设备明细。")
        return dict(result,status="unknown",hours_status="no_solution",
                    message="未找到能复核完整清单、交底及人员工时的方案，缺口未判定。")

    result.pop("resource_review",None)
    result.pop("personnel_trial",None)
    key={"select":"resume","time":"resume","people":"people","support":"added_minutes",
         "overtime":"overtime"}[mode]
    def level(item):
        return -item["p1"],-item["p2"],item["added"]
    main=min(pool,key=lambda r:(level(r),r[key],r["resume"],r["cost"]))
    result.update(status="feasible",primary=main,hours_status="verified",
                  hours_note="已复核实际交底人员、施工、转场、班次及个人工时，未证明全局最优。")
    if compare:
        eligible=[r for r in pool if level(r)==level(main) and r[key]<=main[key]+tolerance]
        result.update(balanced=min(eligible,key=lambda r:(r["cost"],r["resume"])),balanced_status="feasible")
    return result
