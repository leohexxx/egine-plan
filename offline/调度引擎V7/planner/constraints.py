"""非人员条件的接入和独立复核。人员试排不能作为共享设备、外部条件的确认。"""
from copy import deepcopy


def resource_mode(data):
    value = data.get("resource_mode", "off")
    if value not in ("off", "check", "joint"):
        raise ValueError("resource_mode 只能选 off、check 或 joint")
    return value


def attach_resources(case, payload):
    """An optional sidecar for old joint workbooks. Never replace embedded requirements."""
    if not isinstance(payload, dict) or not isinstance(case.get("plans"), list):
        raise ValueError("共享设备附表须配套联合计划")
    keys={"resource_mode","resources","resource_bookings","assignments"}
    if set(payload)-keys or "resource_mode" not in payload:
        raise ValueError("共享设备附表须含 resource_mode，且仅支持 resources、resource_bookings 和 assignments")
    resource_mode(payload)
    if set(case).intersection(keys-{"assignments"}):
        raise ValueError("计划已有共享设备配置，不得用附件覆盖")
    result=deepcopy(case)
    result.update({k:deepcopy(v) for k,v in payload.items() if k!="assignments"})
    by_key={(o["id"],s["id"]):s for p in result["plans"] for o in p["orders"] for s in o["steps"]}
    if not isinstance(payload.get("assignments",[]),list):
        raise ValueError("设备需求 assignments 须为列表")
    for entry in payload.get("assignments",[]):
        if not isinstance(entry,dict) or set(entry)!={"order","step","resource_needs"}:
            raise ValueError("共享设备需求须指定 order、step 和 resource_needs")
        item=by_key.get((entry["order"],entry["step"]))
        if item is None or "resource_needs" in item:
            raise ValueError("设备需求指定了未知或重复的工序")
        item["resource_needs"]=deepcopy(entry["resource_needs"])
    return result



def review(case, rows, errors):
    """Carry optional evidence into every validator, including repairs and multistart replay."""
    extra={}
    mode=resource_mode(case)
    if mode!="off":
        from .resources import audit_resources
        devices=audit_resources(case,rows)
        extra["resource_review"]=devices
        if mode=="joint" and not devices["verified"]:
            errors.append("共享施工设备未核实或存在占用冲突，不能确认为联合可行")
    if "external" in case:
        from .external import audit_external
        external=audit_external(case)
        extra["external_review"]=external
        if not external["ok"]:
            errors.extend(external["errors"] or ["外部停机条件冲突"])
    if extra:
        extra["constraints_verified"]=(
            (mode=="off" or extra["resource_review"]["verified"]) and
            ("external" not in case or extra["external_review"]["ready"] and extra["external_review"]["ok"]))
    return extra


def annotate(result, case):
    """Keep the default unconfigured run explicit without changing legacy replay keys."""
    mode=resource_mode(case)
    if mode=="off":
        result.setdefault("resource_review",dict(status="off",mode=mode,verified=False,
                          note="共享施工设备未启用，行车、吊车等容量请另核。"))
    else:
        result.setdefault("resource_review",dict(status="review",mode=mode,verified=False,
                          note="没有完整候选，施工设备尚未复核。"))
        result.setdefault("constraints_verified",False)
    if "personnel_trial" in result:
        result["personnel_trial"]["scope"]="只核人员，不可作为联合派工结果。"
        result["personnel_trial"]["personnel_verified"]=bool(result.get("personnel_verified"))
    return result


def tested_shortening(trial, choice):
    """Reuse the actual rows, close all eligible windows together, audit the entire roster.

    This is a witnessed reduction, not an estimate based on the displayed slack.
    Never move existing commitments, drop selected orders or imply approval.
    """
    from .dispatch import validate_dispatch
    from .protection import _executing, _fixed, _policy_errors
    if (_executing(trial) or choice.get("daily_changes") or trial.get("stage")=="issued" or
            trial.get("published_rows") or not choice.get("verified") or
            not isinstance(choice.get("rows"),list) or not isinstance(choice.get("briefings"),list) or
            not choice.get("constraints_verified",True)):
        return {}
    tick=trial["tick"]
    by_order={o["id"]:p["plan"] for p in trial["plans"] for o in p["orders"]}
    ends={}
    for row in choice["rows"]:
        pid=by_order[row["order"]]
        ends[pid]=max(ends.get(pid,row["finish"]),row["finish"])
    plans, reductions=[],{}
    for plan in trial["plans"]:
        pid=plan["plan"]
        if pid not in ends or _fixed(plan) or plan["begin"] < trial.get("now",0):
            plans.append(plan)
            continue
        needed=ends[pid]+plan["restart"]-plan["begin"]
        if needed>plan["window"] or needed<=plan["delivery"]+plan["restart"]:
            return {}
        minutes=(plan["window"]-needed)//tick*tick
        reductions[pid]=minutes
        plans.append(dict(plan,window=plan["window"]-minutes))
    if not reductions:
        return {}
    changed=dict(trial,plans=plans)
    rows,talks=choice["rows"],choice["briefings"]
    checked=validate_dispatch(changed,rows,talks,choice.get("scope","company"))
    if (not checked["ok"] or checked["defects"] or checked["timeline"]["warnings"]
            or not checked.get("constraints_verified",True) or _policy_errors(changed,rows,talks)):
        return {}
    return reductions


def resource_options(case, report):
    """Company coordination only. Do not turn hypothetical equipment into named assets."""
    from .multistart import solve
    from .dispatch import dispatch
    base=report.get("company") or {}
    issue=base.get("resource_review",{})
    if resource_mode(case)!="joint" or not issue or issue.get("missing") or (
            issue.get("verified") and not base.get("deferred")):
        return
    if issue.get("status") not in ("verified","conflict"):
        return
    plan=dict(read_only=True,simulation_only=True,
              eligible_defer=base.get("suggest_defer",[]), candidates=[],
              note="只在原窗口复算顺序和增调同型设备。已指定设备不替换。移窗和延长见 alternatives。")
    report["resource_options"]=plan
    def save(path,sol,add=None):
        if sol.get("verified") and sol.get("status")=="feasible" and sol["resource_review"]["verified"]:
            plan["candidates"].append(dict(path=path,added=add,selected=sol["selected"],
                    deferred=sol["deferred"],resume=sol["resume"],rows=sol["rows"],
                    briefings=sol["briefings"],allocations=sol["resource_review"]["allocations"]))
            return not sol["deferred"]
        return False
    if save("reorder",solve(case,attempts=4,seconds=3)):
        return
    # Pool capacity is simulated with the same service scope and calendar.
    # Named requirements cannot be fulfilled by a same-type replacement.
    existing={item["id"] for item in case.get("resources",[])}
    pools={n["pool"] for p in case["plans"] for o in p["orders"] for s in o["steps"]
           for n in s.get("resource_needs",[]) if "pool" in n}
    limit=case.get("resource_support_limit",3)
    if type(limit) is not int or not 0<=limit<=20:
        raise ValueError("resource_support_limit 须为 0 至 20 的整数")
    for pool in sorted(pools):
        templates=[item for item in case["resources"] if item["pool"]==pool]
        add=[]
        for i in range(limit):
            rid=f"测算-{pool}-{i+1}"
            while rid in existing:
                rid="_"+rid
            item=templates[i%len(templates)]
            add.append(dict(item,id=rid,simulated=True))
            candidate=dispatch(dict(case,resources=case["resources"]+add))
            if save("additional",candidate,deepcopy(add)):
                break


def external_changes(case, previous, current):
    """Compare confirmed snapshots on an identical maintenance input. No write-back."""
    from .external import exchange
    from .coordination import compare_units
    prior=dict(case,external=previous)
    old=compare_units(prior)
    def summary(data,result):
        exported=exchange(data,result)
        keys=("start","window","minutes","estimated_resume","people","source_status",
              "external_ok","unscheduled","tested_shortening")
        return {p["plan"]:{k:p.get(k) for k in keys} for p in exported["plans"]}
    before=summary(prior,old)
    after=summary(case,current)
    changes=[dict(plan=pid,before=before[pid],after=after[pid]) for pid in after if before[pid]!=after[pid]]
    return dict(read_only=True,previous=old.get("recommendation"),proposed=current.get("recommendation"),
                changed=changes,factory_status="待厂部确认",write_back=False)
