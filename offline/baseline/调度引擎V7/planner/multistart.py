"""Opt-in joint dispatch portfolio. Only reorder orders within the same plan."""
from copy import deepcopy
from math import isfinite
from random import Random
from time import perf_counter

from .alternatives import _measure
from .coordination import signature
from .dispatch import dispatch, prepare, validate_dispatch
from .protection import _executing, _policy_errors


def _settings(data, attempts, seed, seconds, scope):
    if type(attempts) is not int or not 1 <= attempts <= 100 or type(seed) is not int:
        raise ValueError("尝试次数须为 1 至 100 的整数，种子须为整数")
    if seconds is not None and (type(seconds) not in (float,int) or not isfinite(seconds) or seconds<=0):
        raise ValueError("试算时间预算须为正数")
    mode = data.get("objective","time")
    if scope not in ("company","unit") or mode not in ("time","people","overtime"):
        raise ValueError("范围为 company 或 unit，目标为 time、people 或 overtime")
    return mode


def _profiles(data, attempts, seed, scope):
    """All choices are derived from the unmodified data. Do not partition the roster."""
    rng = Random(seed)
    staff = [w for w in data["workers"] if not w.get("reserve")]
    counts = {}

    def eligible(company, trade, level):
        key = company,trade,level
        if key not in counts:
            counts[key] = sum((scope=="company" or w.get("company")==company)
                              and w["trades"].get(trade,-1)>=level for w in staff)
        return counts[key]

    def key(order, policy):
        steps = order.get("steps",[]) or []
        grade, ratios, minutes = 0, [], 0
        for s in steps:
            if s.get("kind")=="briefing":
                continue
            for trade,n in s.get("crew",{}).items():
                level,minimum = s.get("grades",{}).get(trade,[0,0])
                ratios.append(eligible(order.get("company"),trade,0)/n)
                if minimum:
                    grade = max(grade,level)
                    ratios.append(eligible(order.get("company"),trade,level)/minimum)
                minutes += n*s["minutes"]
        if policy=="grade_first":
            return -grade
        if policy=="scarcity_first":
            return min(ratios,default=float("inf")),-minutes
        return -minutes,-grade

    names = ["original","grade_first","scarcity_first","labor_first"]
    for i in range(attempts):
        name = names[i] if i<len(names) else f"shuffle_{i-3}"
        case = deepcopy(data)
        for p in case["plans"]:
            if i>=len(names):
                rng.shuffle(p["orders"])
            elif i:
                p["orders"].sort(key=lambda o:key(o,name))
        order = {p["plan"]:[o["id"] for o in p["orders"]] for p in case["plans"]}
        yield name,case,order


def _score(data, mode, scope, rows, briefings):
    """Build the comparison fields from the original inputs and actual intervals only."""
    checked = validate_dispatch(data, rows, briefings, scope)
    errors = checked["errors"] + _policy_errors(data,rows,briefings)
    if errors or checked["defects"] or checked["timeline"]["warnings"]:
        raise ValueError(str(errors or checked["defects"] or checked["timeline"]["warnings"]))
    orders, plans, _, required, *_ = prepare(data)
    used = {row["order"] for row in rows}
    people = {w["id"]:w.get("company") for w in data["workers"]}
    named, borrowed, ends = set(), [], {}
    for row in rows:
        oid = row["order"]
        pid = plans[oid]["plan"]
        ends[pid] = max(ends.get(pid,row["finish"]),row["finish"])
        company = orders[oid].get("company")
        for crew in row["crew"].values():
            named.update(crew)
            borrowed.extend(dict(worker=w,order=oid,target=company,source=people[w],
                                 begin=row["begin"],finish=row["finish"])
                            for w in crew if people[w]!=company)
    resume = {p["plan"]:ends.get(p["plan"],p["begin"]+p["delivery"])+p["restart"]
              for p in data["plans"]}
    result = dict(status="feasible", scope=scope, verified=True, rows=rows,briefings=briefings,
                  selected=sorted(used), deferred=sorted(orders.keys()-used), required=sorted(required),
                  eligible_deferrals=sorted(k for k in orders if k not in required and orders[k]["priority"]=="P2"),
                  borrowed=borrowed, people=len(named), resume=resume, **checked)
    _measure(data,result,mode)
    p1,p2 = result["scope_counts"]
    result["rank"] = [-p1,-p2,result["value"],result["soft_score"]]
    return result


def solve(data, *, attempts=4, seed=113, seconds=None, scope="company", on_best=None):
    """Run at most attempts complete dispatches. The time budget is checked between trials."""
    mode = _settings(data,attempts,seed,seconds,scope)
    if _executing(data):
        return dispatch(data,scope)
    started = perf_counter()
    log, winner, best = [], None, None
    output = dict(status="unknown",verified=False)
    for i,(name,case,order) in enumerate(_profiles(data,attempts,seed,scope),1):
        start = perf_counter()
        if i>1 and seconds is not None and start-started>=seconds:
            break
        candidate = dispatch(case,scope)
        entry = dict(strategy=name, order=order, status=candidate["status"], accepted=False)
        if (candidate["status"]=="feasible" and candidate.get("ok") and candidate.get("verified")
                and not any(candidate.get(k) for k in ("errors","defects","warnings"))
                and isinstance(candidate.get("timeline"),dict) and not candidate["timeline"].get("warnings")):
            try:
                current = _score(data,mode,scope,candidate["rows"],candidate["briefings"])
                if any(candidate.get(k)!=current[k] for k in ("selected","required","people","deferred","resume")):
                    raise ValueError("候选汇总与原始实名工序不一致")
            except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                entry.update(status="review",reason=str(exc))
            else:
                entry.update(accepted=True,rank=current["rank"],rows=current["rows"],briefings=current["briefings"])
                if best is None or current["rank"] < best:
                    winner, best, output = i,current["rank"],current
        else:
            if candidate["status"]=="feasible":
                entry["status"]="review"
            entry["reason"] = (candidate.get("message") or str(candidate.get("errors")
                                 or candidate.get("defects") or candidate.get("timeline",{}).get("warnings")
                                 or "未通过独立复核"))
        entry["seconds"] = round(perf_counter()-start,6)
        log.append(entry)
        if on_best is not None and winner==i:
            snapshot=dict(output,input_signature=signature(data),scope=scope,mode=mode,
                attempts=i,requested_attempts=attempts,seed=seed,seconds_limit=seconds,
                trial_log=log,evaluated=i,best_attempt=i,best_strategy=name,interim=True,
                optimality_proven=False,elapsed_seconds=round(perf_counter()-started,6))
            on_best(deepcopy(snapshot))
        # 不对有缺陷的原始输入进行启发式重排序，保留首轮诊断。
        if i==1 and (candidate.get("defects") or candidate["status"] in ("partial","invalid")):
            output = dict(candidate,verified=False)
            break
    if winner is None:
        if any(t["status"]=="review" for t in log):
            output.update(status="review",verified=False)
        output.setdefault("message","没有找到通过原始数据复核的候选，不能据此认定无解。")
    output.update(input_signature=signature(data),scope=scope,mode=mode,attempts=attempts,seed=seed,
                  seconds_limit=seconds,trial_log=log,evaluated=len(log),best_attempt=winner,
                  best_strategy=log[winner-1]["strategy"] if winner else None,
                  optimality_proven=False,elapsed_seconds=round(perf_counter()-started,6))
    return output


def replay(data, result):
    """Recheck every accepted witness and the comparison without running dispatch."""
    try:
        if (result["input_signature"]!=signature(data) or _executing(data)
                or result.get("status")!="feasible" or result.get("verified") is not True):
            raise ValueError("输入快照不一致、已进入执行期或没有可复核的解")
        size, seed, scope = result["attempts"],result["seed"],result["scope"]
        mode = _settings(data,size,seed,result["seconds_limit"],scope)
        log = result["trial_log"]
        if (not 1<=len(log)<=size or len(log)!=result["evaluated"] or mode!=result["mode"]
                or (len(log)<size and result["seconds_limit"] is None)):
            raise ValueError("试算次数或目标不符")
        best, winner, winning = None,None,None
        checked = 0
        for i,(item,(name,_,order)) in enumerate(zip(log,_profiles(data,len(log),seed,scope)),1):
            if item["strategy"]!=name or item["order"]!=order:
                raise ValueError(f"第 {i} 次试算的构造顺序已改变")
            if not item["accepted"]:
                if item["status"]=="feasible" or any(k in item for k in ("rows","rank","briefings")):
                    raise ValueError(f"第 {i} 次记录相互矛盾")
                continue
            current = _score(data,mode,scope,item["rows"],item["briefings"])
            if item["status"]!="feasible" or current["rank"]!=item["rank"]:
                raise ValueError(f"第 {i} 次复核评分不符")
            checked += 1
            if best is None or current["rank"]<best:
                best,winner,winning = current["rank"],i,current
        if (not winner or winner!=result["best_attempt"] or log[winner-1]["strategy"]!=result["best_strategy"]
                or any(result.get(k)!=v for k,v in winning.items()) or result.get("optimality_proven") is not False):
            raise ValueError("推荐结果与逐项复核结果不符")
        return dict(ok=True,errors=[],checked=checked,unverified_trials=len(log)-checked,
                    best_attempt=winner,best_strategy=result["best_strategy"],rank=best)
    except (KeyError,TypeError,AttributeError,ValueError,IndexError,ZeroDivisionError) as exc:
        return dict(ok=False,errors=[str(exc)])
