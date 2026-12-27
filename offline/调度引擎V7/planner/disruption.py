"""Quantify emergency scenarios on copies of the verified pre-execution plan."""
from collections import defaultdict
from copy import deepcopy
from itertools import chain

from .coordination import _approved
from .dispatch import dispatch, validate_dispatch
from .movements import scenarios
from .protection import _executing, _fixed, _locked_steps, _policy_errors, partial_locks


def _impact_base(case):
    if "published_rows" in case:
        rows = case["published_rows"]
        briefings = case.get("published_briefings", [])
        check = validate_dispatch(case, rows, briefings)
        if (check["ok"] and not check["defects"] and not check["timeline"]["warnings"]
                and not _policy_errors(case, rows, briefings)):
            return rows
        return None
    result = dispatch(case)
    if _approved(case, result):
        return result["rows"]
    return None


def _resume(plan, rows, required=None):
    orders = {o["id"] for o in plan["orders"] if required is None or o["id"] in required}
    ends = [r["finish"] for r in rows if r["order"] in orders]
    if not ends:
        return None
    return max(ends) + plan["restart"]


def _aligned(data, case, rows):
    """抢修查询和停机测算必须引用相同的已知义务，不能用旧计划覆盖新增锁定。"""
    orders = {o["id"]:o for p in case["plans"] for o in p["orders"]}
    committed = case.get("events", [])
    locked = _locked_steps(case)
    for order in data.get("orders", []):
        oid = order["id"]
        if oid not in orders:
            continue
        target = orders[oid]
        if any(k in order and order[k] != target.get(k)
               for k in ("priority", "standard", "version", "equipment")):
            return False
        if (_fixed(order) or any(_fixed(s) for s in order.get("steps", []))) and not all(
                (oid, s["id"]) in locked for s in target["steps"]):
            return False
    for e in data.get("events", []):
        if e in committed:
            continue
        oid = e.get("order")
        if oid not in orders or e.get("kind", "work") != "work":
            return False
        # 一项承诺可被多条相接的实名工序段支持，不能只检查单号。
        t = e["begin"]
        for r in sorted(rows, key=lambda row: row["begin"]):
            if (r["order"] != oid or (e.get("step") and e["step"] != r["step"])
                    or not (r["begin"] <= t < r["finish"])
                    or not any(e["worker"] in ids and trade == e.get("trade", trade)
                               for trade,ids in r["crew"].items())):
                continue
            if _fixed(e) and (oid,r["step"]) not in locked:
                return False
            t = r["finish"]
            if t >= e["finish"]:
                break
        if t < e["finish"]:
            return False
    return True


def _window_facts(case, before, plan_result):
    facts = []
    for plan in case["plans"]:
        pid = plan["plan"]
        deadline = plan["begin"] + plan["window"]
        previous = _resume(plan,before)
        resume = plan_result["resume"][pid]
        required = _resume(plan, plan_result["rows"], set(plan_result["required"]))
        facts.append(dict(plan=pid, deadline=deadline, previous=previous, estimated=resume,
                          change=resume-previous if previous is not None else None,
                          extension=max(0,resume-deadline), required_resume=required,
                          required_extension=max(0,required-deadline) if required is not None else None))
    return facts


def _simulate(data, q, result, cert_limit):
    case = deepcopy(data["impact_case"])
    if (_executing(case) or _executing(dict(data, plans=[dict(orders=data.get("orders", []))])) or
            any(e.get("started") or e.get("actual_begin") is not None
                for e in data.get("events", []) if e.get("finish", 0) > data.get("now", q["begin"])) or
            any(p["begin"] < data.get("now",p["begin"]) for p in case["plans"])):
        return dict(status="review",reason="仅对未开始的定修做停机试算，执行期间只列已知占用")
    if case["rules"] != data["rules"]:
        return dict(status="review",reason="两份人员工时或转场配置不一致")
    protected = {oid for oid, _ in _locked_steps(case) | partial_locks(case).keys()}
    if protected.intersection(result.get("release", [])):
        return dict(status="review", reason="抢修查询与停机快照的锁定状态不一致，请先核实原安排")
    assignments = data.get("impact_workers")
    if assignments is None:
        if result["shortage"]:
            return dict(status="review",reason="尚缺抢修人员。需管理组指定假设人选才能测算停机变化")
        assignments = defaultdict(list)
        for choice in result["selected"]:
            assignments[choice["trade"]].append(choice["worker"])
    if (not isinstance(assignments,dict) or any(not isinstance(ids,list) for ids in assignments.values())
            or {t:len(ids) for t,ids in assignments.items()} != q["crew"]):
        return dict(status="review",reason="假设名单工种和人数与抢修需求不符")
    people = {w["id"]:w for w in case["workers"]}
    current = {w["id"]:w for w in data["workers"]}
    if people != current or len(people)!=len(case["workers"]) or any(w.get("simulated") for w in people.values()):
        return dict(status="review",reason="需同一批实名人员及一致的可用时段和资格快照")
    reservations, seen = [], set()
    for trade, ids in assignments.items():
        level, minimum = q.get("grades",{}).get(trade,[0,0])
        count = 0
        for wid in ids:
            w = people.get(wid)
            if (not w or w != current.get(wid) or wid in seen or w.get("simulated")
                    or trade not in w["trades"] or cert_limit(w,trade,q,q["finish"]) != q["finish"]):
                return dict(status="review",reason=f"{wid} 人员快照、岗位、资格或占用需确认")
            seen.add(wid)
            count += w["trades"][trade] >= level
            details = {k:q[k] for k in ("plant","unit","equipment","allow_night","overtime") if k in q}
            reservations.append(dict(**details,worker=wid,trade=trade,kind="work",
                                     order="假设抢修占用",step="抢修",begin=q["begin"],finish=q["finish"]))
        if count < minimum:
            return dict(status="review",reason=f"{trade} 等级组合不足")
    before = _impact_base(case)
    if before is None:
        return dict(status="review",reason="原计划未独立验证，无法计算相对变化")
    if not _aligned(data,case,before):
        return dict(status="review",reason="抢修查询与原计划的已知任务、锁定或标准版本不一致")
    trial = deepcopy(case)
    trial["events"] = trial.get("events",[]) + reservations
    if "now" in data:
        trial["now"] = data["now"]
    # 一次只比较延长停机，不把平移日期产生的变化当作抢修工期。
    for p in trial["plans"]:
        p["proposals"] = []
    _, moves = scenarios(trial)
    budget = case.get("max_scenarios",128)
    if type(budget) is not int or budget <= 0:
        raise ValueError("max_scenarios 需为正整数")
    attempts, best = 0, None
    for delta in chain([{}],moves):
        if attempts >= budget:
            break
        attempts += 1
        work = deepcopy(trial)
        for plan in work["plans"]:
            plan["window"] += delta.get(plan["plan"],{}).get("extend",0)
        proposed = dispatch(work)
        if not _approved(work,proposed):
            continue
        if "now" in data and any(e["kind"]=="transfer" and e.get("order")=="假设抢修占用"
                                 and e["begin"]<data["now"] for e in proposed["timeline"]["events"]):
            continue
        facts = _window_facts(case,before,proposed)
        delay = sum(f["extension"] for f in facts)
        rank = (sum(f["required_extension"] or 0 for f in facts), delay,
                len(proposed["deferred"]), sum(v["extend"] for v in delta.values()))
        if best is None or rank < best[0]:
            best = rank, facts, proposed, delta
        if not delta:
            break
    if not best:
        return dict(status="unknown",attempts=attempts,reason="未找到可核实的停机方案，不能推断延期量为零")
    _, facts, proposed, delta = best
    return dict(status="measured",plans=facts,assumed=reservations,attempts=attempts,
                origin="management" if "impact_workers" in data else "candidates",
                tested_extension=delta, rows=proposed["rows"],briefings=proposed["briefings"],
                deferred=sorted({r["order"] for r in before}-set(proposed["selected"])),
                management_required=True,optimality_proven=False)


def emergency_impact(data, request, result, cert_limit):
    """Known overlap is not itself a machine delay. Keep trial assumptions explicit."""
    start, finish = result["begin"],result["finish"]
    info = dict(read_only=True, protected_overlaps=[], shortage_minutes=None,
                worker_limits=[dict(worker=c["worker"], trade=c["trade"],
                                    available_until=c["available_until"], next_task=c.get("next_task"),
                                    needs_confirmation=c["needs_confirmation"])
                               for c in result["selected"]])
    if finish is None:
        # 明确后续责任和最早离岗上限，不把未知终点扩成整班，也不估算延误分钟。
        pending = [dict(worker=e["worker"], order=e["order"], begin=e["begin"], finish=e["finish"],
                        reason=result["protected"][e["order"]]) for e in data.get("events", [])
                   if e.get("order") in result["protected"] and e["finish"] > start]
        return dict(**info, status="duration_unknown", protected_commitments=pending,
                    management_required=True, delay_measured=False,
                    reason="时长未定，仅列逐人可用终点与后续责任。缺口人分钟及复机影响待核。")
    info["shortage_minutes"] = {t:n*(finish-start) for t,n in result["shortage"].items()}
    for e in data.get("events",[]):
        oid = e.get("order")
        a,b = max(start,e["begin"]),min(finish,e["finish"])
        if oid in result["protected"] and a < b:
            info["protected_overlaps"].append(dict(worker=e["worker"],order=oid,begin=a,finish=b,
                                                   minutes=b-a,reason=result["protected"][oid]))
    if "impact_case" not in data:
        return dict(**info,status="intervals_only", management_required=True, delay_measured=False,
                    reason="未附未开工的定修基准，仅列已知占用和缺口人分钟")
    try:
        scenario = _simulate(data,request,result,cert_limit)
    except (KeyError,TypeError,ValueError,AttributeError) as exc:
        scenario = dict(status="review",reason=f"复机试算缺少可靠数据 {exc}")
    scenario.setdefault("management_required", True)
    return dict(**info, delay_measured=scenario["status"] == "measured", **scenario)
