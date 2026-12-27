"""Quantify emergency scenarios on copies of the verified pre-execution plan."""
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import chain

from .coordination import _approved
from .dispatch import dispatch, prepare, validate_dispatch
from .external import audit_external, normalize_external
from .movements import scenarios
from .protection import (_executing, _fixed, _locked_steps, _policy_errors, partial_locks,
                         changes, eligible_deferrals)


def _complete(check):
    return (check.get("constraints_verified",True) is True and not check.get("temporary_review")
            and not check.get("timeline",{}).get("warnings"))


def _impact_base(case):
    if "published_rows" in case:
        rows = case["published_rows"]
        briefings = case.get("published_briefings", [])
        check = validate_dispatch(case, rows, briefings)
        if (check["ok"] and not check["defects"] and _complete(check)
                and not _policy_errors(case, rows, briefings)):
            return rows,briefings
        return None
    result = dispatch(case)
    if _approved(case, result) and _complete(result):
        return result["rows"],result["briefings"]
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


def _context(data,q,result):
    # 先固定外部约束的原始计时基准。候选只能改副本，不可把试算后的窗口当作基准。
    case = normalize_external(deepcopy(data["impact_case"]))
    if (_executing(case) or _executing(dict(data, plans=[dict(orders=data.get("orders", []))])) or
            any(e.get("started") or e.get("actual_begin") is not None
                for e in data.get("events", []) if e.get("finish", 0) > data.get("now", q["begin"])) or
            any(p["begin"] < data.get("now",p["begin"]) for p in case["plans"])):
        return dict(status="review",reason="仅对未开始的定修做停机试算，执行期间只列已知占用")
    if case["rules"] != data["rules"]:
        return dict(status="review",reason="两份人员工时或转场配置不一致")
    if "external" in case:
        evidence = audit_external(case)
        if not (evidence["ok"] and evidence["ready"]):
            return dict(status="review",reason="外部条件冲突、过期、未确认或仅供参考",
                        external_review=evidence)
    for key in ("temporary_transfers","resources","resource_bookings","resource_mode","external"):
        if key in data and data[key] != case.get(key):
            return dict(status="review",reason=f"{key} 与停机计划中的条件不一致")
    if case.get("resource_mode","off") == "off" and (
            case.get("resources") or case.get("resource_bookings") or q.get("resource_needs") or
            any(s.get("resource_needs") for p in case["plans"] for o in p["orders"] for s in o["steps"])):
        return dict(status="review",reason="存在施工设备需求或占用，设备复核未启用")
    if case.get("stage")=="issued" and not case.get("published_rows"):
        return dict(status="review",reason="已下发计划须提供原实名行，不能替换为新排基准")
    protected = {oid for oid, _ in _locked_steps(case) | partial_locks(case).keys()}
    if protected.intersection(result.get("release", [])):
        return dict(status="review", reason="抢修查询与停机快照的锁定状态不一致，请先核实原安排")
    people = {w["id"]:w for w in case["workers"]}
    current = {w["id"]:w for w in data["workers"]}
    if people != current or len(people)!=len(case["workers"]) or any(w.get("simulated") for w in people.values()):
        return dict(status="review",reason="需同一批实名人员及一致的可用时段和资格快照")
    base = _impact_base(case)
    if base is None:
        return dict(status="review",reason="原计划的人员、设备、交底或外部条件未通过独立核验")
    before,briefings = base
    if not _aligned(data,case,before):
        return dict(status="review",reason="抢修查询与原计划的已知任务、锁定或标准版本不一致")
    orders,_,_,required,_,_,_ = prepare(case)
    can_defer = set(eligible_deferrals(case,orders,required)) - set(result["protected"])
    return dict(case=case,before=before,briefings=briefings,people=people,
                required=required,can_defer=can_defer)


def _simulate(data,q,result,cert_limit,context,*,retain=False):
    case, before, people = context["case"],context["before"],context["people"]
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
    reservations, seen = [], set()
    for trade, ids in assignments.items():
        level, minimum = q.get("grades",{}).get(trade,[0,0])
        count = 0
        for wid in ids:
            w = people.get(wid)
            if (not w or wid in seen or w.get("simulated")
                    or trade not in w["trades"] or cert_limit(w,trade,q,q["finish"]) != q["finish"]):
                return dict(status="review",reason=f"{wid} 人员快照、岗位、资格或占用需确认")
            seen.add(wid)
            count += w["trades"][trade] >= level
            details = {k:q[k] for k in ("plant","unit","equipment","allow_night","overtime") if k in q}
            reservations.append(dict(**details,worker=wid,trade=trade,kind="work",
                                     order="假设抢修占用",step="抢修",begin=q["begin"],finish=q["finish"]))
        if count < minimum:
            return dict(status="review",reason=f"{trade} 等级组合不足")
    if any(t["worker"] in seen for t in case.get("temporary_transfers",[])):
        return dict(status="review",reason="涉临时调入人员，抢修到岗准备或补交底须单独核实")
    if set(result["release"]) - context["can_defer"]:
        return dict(status="review",reason="涉及未证实可暂缓的项目或必要前置，须管理组核实")
    trial = deepcopy(case)
    trial["events"] = trial.get("events",[]) + reservations
    for need in q.get("resource_needs",[]):
        if not isinstance(need,dict) or set(need)!={"resource"} or not q.get("unit"):
            return dict(status="review",reason="抢修所需施工设备须指定可复核的设备编号和机组")
        trial.setdefault("resource_bookings",[]).append(dict(resource=need["resource"],unit=q["unit"],
                                        begin=q["begin"],finish=q["finish"]))
    if "now" in data:
        trial["now"] = data["now"]
    # 一次只比较延长停机，不把平移日期产生的变化当作抢修工期。
    for p in trial["plans"]:
        p["proposals"] = []
    moves = () if retain else scenarios(trial)[1]
    budget = case.get("max_scenarios",128)
    if type(budget) is not int or budget <= 0:
        raise ValueError("max_scenarios 需为正整数")
    attempts, best, failed = 0, None, []
    for delta in chain([{}],moves):
        if attempts >= budget:
            break
        attempts += 1
        work = deepcopy(trial)
        for plan in work["plans"]:
            plan["window"] += delta.get(plan["plan"],{}).get("extend",0)
        if retain:
            # A/B/C 直接拿原实名行逐项复核，禁止借助重排或额外暂缓消除冲突。
            rows = [r for r in before if r["order"] not in result["release"]]
            proposed = dict(status="feasible",verified=True,ok=True,rows=rows,
                            briefings=context["briefings"],required=sorted(context["required"]),
                            selected=sorted({r["order"] for r in rows}),deferred=result["release"],
                            resume={p["plan"]:_resume(p,rows) or p["begin"]+p["delivery"]+p["restart"]
                                    for p in case["plans"]})
        else:
            proposed = dispatch(work)
        if not _approved(work,proposed) or not _complete(proposed):
            if proposed.get("resource_review",{}).get("status") in ("review","conflict"):
                failed.append("共享施工设备待核或冲突")
            if proposed.get("temporary_review"):
                failed.append("临时调入交底待核")
            continue
        lost = {r["order"] for r in before}-set(proposed["selected"])
        if lost - context["can_defer"]:
            failed.append("不得跳过受保护单或必要前置")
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
        return dict(status="unknown",attempts=attempts,
                    reason="、".join(sorted(set(failed))) or "未找到可核实的停机方案，不能推断延期量为零")
    _, facts, proposed, delta = best
    return dict(status="measured",plans=facts,assumed=reservations,attempts=attempts,
                affected_orders=sorted({oid for oid,_ in changes(before,proposed["rows"])["steps"]}),
                required_complete=set(context["required"]) <= set(proposed["selected"]),
                origin="management" if "impact_workers" in data else "candidates",
                tested_extension=delta, rows=proposed["rows"],briefings=proposed["briefings"],
                deferred=sorted({r["order"] for r in before}-set(proposed["selected"])),
                management_required=True,optimality_proven=False)


def _options(result):
    names = ("空闲和保驾","暂缓可延期 P2","跨单位借人或增加支援","调整允许变动的施工安排","延长窗口并协调外部条件")
    return [dict(code=code,label=name,status="review",management_required=True,write_back=False,
                 shortage=deepcopy(result["shortage"]),affected_orders=None,required_complete=None,
                 resume=None,extension_minutes=None,violates_limits=None,
                 reason="资料待核，不推断复机时间或延期量") for code,name in zip("ABCDE",names)]


def _display(option,scenario):
    if scenario["status"] != "measured":
        option.update(status=scenario["status"],reason=scenario["reason"])
        return
    option.update(status="measured",affected_orders=scenario["affected_orders"],
                  required_complete=scenario["required_complete"],
                  resume={p["plan"]:p["estimated"] for p in scenario["plans"]},
                  extension_minutes={p["plan"]:p["extension"] for p in scenario["plans"]},
                  requested_extension={p["plan"]:scenario["tested_extension"].get(
                      p["plan"],{}).get("extend",0) for p in scenario["plans"]},
                  violates_limits=False,assumed=scenario["assumed"],deferred=scenario["deferred"],
                  reason="按假设名单复核通过，仅供管理组比较，不自动调人或下发")


def _compare(data,q,result,cert_limit,context,scenario,options):
    from .rescue import _match
    case,people = context["case"],context["people"]
    slots = []
    for trade,count in q["crew"].items():
        level,minimum = q.get("grades",{}).get(trade,[0,0])
        slots.extend([(trade,level)]*minimum+[(trade,0)]*(count-minimum))
    companies = {o.get("company") for p in case["plans"] if p["unit"]==q.get("unit")
                 for o in p["orders"]}
    home = q.get("company") or (next(iter(companies)) if len(companies)==1 else None)
    def support(c):
        company = people[c["worker"]].get("company")
        return bool(company and home and company != home)
    available = [c for c in result["candidates"] if c["tier"]==0]
    local = [c for c in available if not support(c)]
    release = [c for c in result["candidates"] if c["tier"]==1 and not support(c)
               and c["release"] and set(c["release"]) <= context["can_defer"]]
    helpers = [c for c in available if support(c)]
    for option,pool in zip(options,(local,local+release,helpers+local)):
        selected,unfilled = _match(slots,pool)
        drop = sorted({oid for c in selected for oid in c["release"]})
        shortage = dict(Counter(item["trade"] for item in unfilled))
        option.update(shortage=shortage,candidates=[c["worker"] for c in selected],
                      affected_orders=drop)
        if option["code"]=="B" and not drop:
            option.update(status="unavailable",reason="无须或没有证实可暂缓的未开工 P2")
        elif option["code"]=="C" and not any(support(c) for c in selected):
            option.update(status="unavailable",reason="未提供可核实的跨单位人员或支援仍待协调")
        elif shortage:
            option.update(status="shortage",reason="当前名单仍缺人，不推断复机变化")
        else:
            trial = dict(data)
            trial.pop("impact_workers",None)
            fixed = _simulate(trial,q,dict(result,selected=selected,shortage={},release=drop),
                              cert_limit,context,retain=True)
            _display(option,fixed)
    adjustment,extension = options[3:]
    for option in (adjustment,extension):
        option.update(affected_orders=sorted(set(result["release"])|set(result["impacted"])|
                      {e["order"] for e in data.get("events",[]) if e.get("order") in result["protected"]
                       and e["begin"] < q["finish"] and e["finish"] > q["begin"]}),
                      assumption="management" if "impact_workers" in data else "candidates")
    limits = {p["plan"]:dict(locked=_fixed(p),max_extend=p.get("max_extend"),
                              allowed_windows=p.get("allowed_windows")) for p in case["plans"]}
    extension.update(limits=limits,coordination=list(audit_external(case)["plans"].values())
                     if "external" in case else [],factory_status="待厂部确认")
    if scenario["status"]=="measured" and scenario["tested_extension"]:
        adjustment.update(status="unknown",reason="原窗口内未找到经复核的调整方案")
        _display(extension,scenario)
    else:
        _display(adjustment,scenario)
        if all(entry["locked"] or entry["max_extend"]==0 for entry in limits.values()):
            extension.update(status="blocked",violates_limits=True,reason="窗口已锁定或明确禁止延长")
        elif scenario["status"]=="measured":
            extension.update(status="unnecessary",reason="原窗口已有通过复核的假设方案，未另测延长")
        else:
            _display(extension,scenario)


def emergency_impact(data, request, result, cert_limit):
    """Known overlap is not itself a machine delay. Keep trial assumptions explicit."""
    start, finish = result["begin"],result["finish"]
    info = dict(read_only=True, write_back=False, options=_options(result),
                protected_overlaps=[], shortage_minutes=None,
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
        if request.get("order"):
            stated = next((o for o in data["orders"] if o["id"]==request["order"]),{})
            for row in (stated,*stated.get("steps",[])):
                if (row is stated or "step" not in request or row["id"]==request["step"]) and "resource_needs" in row:
                    if "resource_needs" in request and row["resource_needs"] != request["resource_needs"]:
                        raise ValueError("抢修请求与原单施工设备要求不同")
                    request = dict(request,resource_needs=row["resource_needs"])
        context = _context(data,request,result)
        if "status" in context:
            scenario = context
            for option in info["options"]:
                option["reason"] = scenario["reason"]
        else:
            scenario = _simulate(data,request,result,cert_limit,context)
            _compare(data,request,result,cert_limit,context,scenario,info["options"])
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError) as exc:
        info["options"] = _options(result)
        scenario = dict(status="review",reason=f"复机试算缺少可靠数据 {exc}")
    scenario.setdefault("management_required", True)
    return dict(**info, delay_measured=scenario["status"] == "measured", **scenario)
