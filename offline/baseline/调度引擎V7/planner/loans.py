"""两阶段实名借人试算。请求是接收方已经核实的分时缺口，不写回业务记录。"""

from collections import defaultdict
from copy import deepcopy
from itertools import combinations

from .coordination import _approved
from .dispatch import dispatch, validate_dispatch
from .protection import _executing, _policy_errors, changes
from .qualification import qualified
from .timeline import audit_timeline


def _donor_case(data, sources):
    """剥离接收方尚待补人的需求，防止把缺人本身当成调出单位失败。"""
    case = deepcopy(data)
    if len({w["id"] for w in case["workers"]}) != len(case["workers"]):
        raise ValueError("跨单位同一人员编号重复，请先核对归属和已有占用")
    own = {w["id"] for w in case["workers"] if w.get("company") in sources and not w.get("simulated")}
    case["workers"] = [w for w in case["workers"] if w["id"] in own]
    case["events"] = [e for e in case.get("events",[]) if e["worker"] in own]
    jobs = {o["id"] for p in case["plans"] for o in p["orders"] if o.get("company") in sources}
    for p in case["plans"]:
        for o in p["orders"]:
            if not o.get("company"):
                raise ValueError("借调前须标明委托单检修单位")
            if any((o["id"] in jobs) != (d["order"] in jobs) for d in o.get("requires",[])):
                raise ValueError("存在跨调出范围的工序搭接，先核对联合排程")
        if any((x in jobs) != (y in jobs) for x,y in p.get("mutex",[])):
            raise ValueError("存在跨调出范围的干涉约束，先核对联合排程")
        p["orders"] = [o for o in p["orders"] if o["id"] in jobs]
        p["mutex"] = [[x,y] for x,y in p.get("mutex",[]) if x in jobs]
    case["plans"] = [p for p in case["plans"] if p["orders"]]
    if "published_rows" in case:
        if any(r["order"] not in jobs and any(w in own for ws in r["crew"].values() for w in ws)
               for r in case["published_rows"]):
            raise ValueError("调出人员已有其他单位的下发任务，需纳入现有占用后复核")
        case["published_rows"] = [r for r in case["published_rows"] if r["order"] in jobs]
        groups = {(p["plan"],o.get("team")) for p in case["plans"] for o in p["orders"]}
        case["published_briefings"] = [b for b in case.get("published_briefings",[])
                                       if (b["plan"],b["team"]) in groups]
    return case


def _eligible(case, req):
    a, b, role = req["begin"], req["finish"], req["trade"]
    if not all(req.get(k) for k in ("id","source","target","trade","plant","unit","equipment")):
        raise ValueError("需求必须标明编号、来源、接收单位、工种、厂部、机组和设备")
    if not (type(a) is type(b) is int and a < b
            and type(req["count"]) is int and req["count"] > 0
            and type(req.get("grade",0)) is int and req.get("grade",0) >= 0
            and req["source"] != req["target"] and a >= case.get("now",a)):
        raise ValueError("借调时段、人数、等级或调出单位不正确")
    options = {}
    history = defaultdict(list)
    for e in case["events"]:
        history[e["worker"]].append(e)
    for w in case["workers"]:
        if (w.get("company") != req["source"] or w.get("reserve") or w.get("simulated")
                or not qualified(w,role,a,b) or w["trades"][role] < req.get("grade",0)):
            continue
        wid = w["id"]
        event = dict(worker=wid,trade=role,kind="work",order="借调/"+req["id"],
                     step="支援",plant=req["plant"],unit=req["unit"],equipment=req["equipment"],
                     begin=a,finish=b,allow_night=req.get("allow_night",False))
        if "overtime" in req:
            event["overtime"] = req["overtime"]
        timeline = audit_timeline(dict(rules=case["rules"],workers=[w],events=history[wid]+[event]))
        if timeline["ok"]:
            options[wid] = event
    return options


def _bundles(requests, choices):
    """按覆盖岗位总数降序给出跨请求的人员组合，惰性生成，不展开笛卡儿积。"""
    n = len(requests)
    caps = [min(r["count"],len(c)) for r,c in zip(requests,choices)]
    remaining = [0]*(n+1)
    for i in reversed(range(n)):
        remaining[i] = remaining[i+1]+caps[i]

    def explore(i, left, bundle):
        if left == 0:
            yield bundle
            return
        for need in range(min(left,caps[i]), max(left-remaining[i+1],0)-1, -1):
            for group in combinations(choices[i],need):
                yield from explore(i+1,left-need,bundle+[(i,w) for w in group])

    for size in range(remaining[0],0,-1):
        yield from explore(0,size,[])


def _verified(case, rows, briefings):
    check = validate_dispatch(case, rows, briefings, "unit")
    if (not check["ok"] or check["defects"] or check["timeline"]["warnings"]
            or _policy_errors(case, rows, briefings)):
        return None
    if "now" in case and any(e["kind"]=="transfer" and e["begin"]<case["now"]
                             and (e.get("order") or "").startswith("借调/")
                             for e in check["timeline"]["events"]):
        return None
    return check


def _fixed_calendars(case, baseline):
    """直接支援不允许偷偷平移原班次，换班方案仅参与第二轮。"""
    workers = deepcopy(case["workers"])
    for w in workers:
        chosen = baseline["timeline"]["workers"][w["id"]]
        if "actual_normal" in chosen:
            w["normal"] = chosen["actual_normal"]
            for field in ("shift_flex", "shift", "shifts"):
                w.pop(field, None)
        elif "shifts" in w:
            w["shift"] = chosen["shift"]
    return workers


def _idle_options(requests, choices, baseline):
    """直接借人只从确有空档的人选取。可穿插的待命留到内部调整轮再讨论。"""
    spans = defaultdict(list)
    for e in baseline["timeline"]["events"]:
        spans[e["worker"]].append((e["begin"],e["finish"]))

    direct, seed = [], []
    for i,(req,options) in enumerate(zip(requests,choices)):
        a,b = req["begin"],req["finish"]
        idle = [w for w in options if not any(a<y and x<b for x,y in spans[w])]
        direct.append(set(idle))
        # 两轮共用搜索上限，先试验一个避开既有作业的组合，避免预算耗在全员调出上。
        used = {w for j,w in seed if requests[j]["begin"]<b and a<requests[j]["finish"]}
        seed.extend((i,w) for w in [w for w in idle if w not in used][:req["count"]])
    return direct, seed


def _report(requests, bundle, old, rows, briefings, checked, baseline=None):
    named = []
    for i,request in enumerate(requests):
        workers = sorted(w for j,w in bundle if j==i)
        named.append(dict(request=request["id"],source=request["source"],target=request["target"],
                          begin=request["begin"],finish=request["finish"],trade=request["trade"],
                          workers=workers,shortage=request["count"]-len(workers)))
    moved = changes(old,rows)
    shifts = []
    if baseline is not None:
        for w,old_clock in baseline["timeline"]["workers"].items():
            new_clock = checked["timeline"]["workers"][w]
            if any(old_clock.get(k)!=new_clock.get(k) for k in ("shift","shift_offset")):
                shifts.append(dict(worker=w,previous=old_clock["shift"],proposed=new_clock["shift"],
                                   old_offset=old_clock.get("shift_offset",0),
                                   new_offset=new_clock.get("shift_offset",0)))
    return dict(covered=len(bundle),people=len({w for _,w in bundle}),
                shortage=sum(r["shortage"] for r in named),requests=named,changes=moved,
                rows=rows,briefings=briefings,shift_changes=shifts,
                deferred=sorted({r["order"] for r in old}-{r["order"] for r in rows}),
                transfer=[e for e in checked["timeline"]["events"] if e["kind"]=="transfer"
                          and e["worker"] in {w for _,w in bundle}])


def loan_capacity(data):
    """比较不改变调出单位原计划和允许内部调整时的总支援能力。"""
    if _executing(data):
        return dict(status="review",message="执行阶段不自动改派",direct=None,adjusted=None)
    reqs = data["loan_requests"]
    if not reqs or len({r["id"] for r in reqs}) != len(reqs):
        raise ValueError("借调需求须非空且编号唯一")
    budget = data.get("max_loan_scenarios",512)
    if type(budget) is not int or budget < 1:
        raise ValueError("max_loan_scenarios 须为正整数")
    try:
        case = _donor_case(data,{r["source"] for r in reqs})
    except ValueError as exc:
        return dict(status="review",message=str(exc),direct=None,adjusted=None)
    if "published_rows" in case:
        old, briefs = case["published_rows"],case["published_briefings"]
        baseline = "published"
    else:
        original = dispatch(case,"unit")
        if not _approved(case,original,"unit"):
            return dict(status="unknown",message="调出单位未取得可复核基准",direct=None,adjusted=None)
        old, briefs = original["rows"],original["briefings"]
        baseline = "simulation"
    verified = _verified(case,old,briefs)
    if not verified:
        return dict(status="review",message="调出单位基准未通过复核",direct=None,adjusted=None)

    options = [_eligible(case,r) for r in reqs]
    calendars = _fixed_calendars(case,verified)
    idle, seed = _idle_options(reqs,options,verified)
    direct = adjusted = _report(reqs,[],old,old,briefs,verified)
    tried, limited = 0, False
    if seed:
        tried += 1
        trial = dict(case, workers=calendars,events=case["events"]+[options[i][w] for i,w in seed])
        check = _verified(trial,old,briefs)
        if check:
            direct = adjusted = _report(reqs,seed,old,old,briefs,check)
    for bundle in _bundles(reqs,options):
        if len(bundle) <= direct["covered"]:
            break
        if tried >= budget:
            limited = True
            break
        tried += 1
        events = [options[i][w] for i,w in bundle]
        trial = dict(case, events=case["events"]+events)
        # 共享人员同时占用、两次支援之间赶路、返回原班和三项工时限制统一复核。
        check = (all(w in idle[i] for i,w in bundle)
                 and _verified(dict(trial, workers=calendars),old,briefs))
        if check:
            direct = _report(reqs,bundle,old,old,briefs,check)
            if direct["covered"] >= adjusted["covered"]:
                adjusted = direct
            break
        if len(bundle) > adjusted["covered"]:
            result = dispatch(trial,"unit")
            if _approved(trial,result,"unit"):
                candidate = _verified(trial,result["rows"],result["briefings"])
                if candidate:
                    adjusted = _report(reqs,bundle,old,result["rows"],result["briefings"],candidate,verified)
    return dict(status="limited" if limited else "measured",source=baseline,direct=direct,
                adjusted=adjusted,net_added=adjusted["covered"]-direct["covered"],
                attempts=tried,budget=budget,optimality_proven=False,
                note="按请求时段统计可支援岗位数，每组方案内部人员去重。调整后已含直接支援，不能相加。")
