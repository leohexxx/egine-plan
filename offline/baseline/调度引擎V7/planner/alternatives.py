"""Generate verified joint planning alternatives. Search never changes business records."""
from collections import Counter,defaultdict
from copy import deepcopy
from random import Random
from time import perf_counter

from .coordination import _approved, _evaluate, _executing, _locked_steps, signature
from .dispatch import dispatch,prepare
from .protection import execution_snapshot
from .scoring import penalty


def _measure(data, result, mode):
    people={w["id"]:w for w in data["workers"]}
    orders={o["id"]:o for p in data["plans"] for o in p["orders"]}
    minutes=Counter()
    penalty_minutes=0
    by_job=defaultdict(set)
    for r in result["rows"]:
        o=orders[r["order"]]
        for trade,workers in r["crew"].items():
            for w in workers:
                duration=r["finish"]-r["begin"]
                minutes[w]+=duration
                penalty_minutes+=penalty(data,o,people[w],trade)*duration
                by_job[o["id"],trade].add(w)
    inertia=sum(len(ids) for ids in by_job.values())
    cohorts=defaultdict(list)
    for w,total in minutes.items():
        p=people[w]
        k=(p.get("main"),tuple(sorted(p["trades"].items())),str(p.get("normal",p.get("shifts"))),
           str(p.get("unavailable")),str(p.get("available")))
        cohorts[k].append(total)
    spread=sum(max(g)-min(g) for g in cohorts.values() if len(g)>1)
    _evaluate(data,result,{},data.get("published_rows",[]))
    extra=dict(matching=penalty_minutes,continuity=inertia,balance=spread)
    weights={"matching":1,"continuity":15,"balance":1,**data.get("soft_weights",{})}
    result["soft_score"]+=sum(weights[k]*v for k,v in extra.items())
    result["costs"].update(extra)
    result["stop_minutes"]=sum(result["resume"][p["plan"]]-p["begin"] for p in data["plans"])
    result["value"]={"time":result["stop_minutes"],"overtime":result["costs"]["overtime"],
                     "people":result["people"]}[mode]
    result["scope_counts"]=[sum(orders[x]["priority"]==q for x in result["selected"])
                            for q in ("P1","P2")]


def alternatives(data, *, seconds=10):
    """Bounded portfolio over orders, with a separate verification of each candidate."""
    mode=data.get("objective","time")
    if mode not in ("time","people","overtime"):
        raise ValueError("联合主目标为 time、people 或 overtime")
    if _executing(data):
        return dict(status="review",execution=execution_snapshot(data),
                    message="执行阶段使用只读抢修推荐及时间轴核实")
    tolerance=data.get("tolerance",0)
    limit=data.get("attempts",8)
    if type(tolerance) is not int or tolerance<0 or type(limit) is not int or not 1<=limit<=100:
        raise ValueError("容差须为非负整数，候选预算须为 1 至 100 的整数")
    rng=Random(data.get("seed",113))
    start=perf_counter()
    pool=[]
    statuses=Counter()
    for i in range(limit):
        if i and perf_counter()-start>=seconds:
            break
        case=deepcopy(data)
        if i:
            rng.shuffle(case["plans"])
            for plan in case["plans"]:
                rng.shuffle(plan["orders"])
        r=dispatch(case)
        accepted = _approved(data, r)
        statuses[r["status"]]+=1
        if not accepted:
            continue
        _measure(data,r,mode)
        r["elapsed"]=perf_counter()-start
        pool.append(r)
    output=dict(status="unknown",snapshot=signature(data),mode=mode,tolerance=tolerance,
                attempts=dict(statuses),optimality_proven=False)
    if not pool:
        return output
    def rank(r):
        p1,p2=r["scope_counts"]
        return -p1,-p2,r["value"],r["soft_score"]
    primary=min(pool,key=rank)
    allowed=[r for r in pool if r["scope_counts"]==primary["scope_counts"]
             and r["value"]<=primary["value"]+tolerance]
    balanced=min(allowed,key=lambda r:(r["soft_score"],r["value"]))
    output.update(status="feasible",first_seconds=pool[0]["elapsed"],primary=primary,balanced=balanced)
    return output


def reconsider(case,ids):
    """Explicit what-if. Remove complete P2 jobs and dependent optional jobs only."""
    if _executing(case):
        return dict(status="review",source=signature(case),excluded=[],affected=[],result=None,
                    execution=execution_snapshot(case),
                    notice="已开始执行，只查询抢修和核对现场任务，不能自动暂缓项目。")
    orders,_,_,required,errors,_,_=prepare(case)
    if errors:
        raise ValueError("需要先处理异常委托单")
    protected = {oid for oid, _ in _locked_steps(case)}
    drop=set(ids)
    if not drop<=orders.keys() or any(k in required or orders[k]["priority"]!="P2" for k in drop):
        raise ValueError("不能暂缓非 P2 或必要前置")
    while True:
        extra={k for k,o in orders.items() if any(d["order"] in drop for d in o.get("requires",[]))}-drop
        if not extra:
            break
        if any(k in required or orders[k]["priority"]!="P2" for k in extra):
            raise ValueError("需保留优先项目的必要前置")
        drop.update(extra)
    if drop & protected:
        raise ValueError(f"不能暂缓已锁定、已开工或已发生的项目 {sorted(drop & protected)}")
    trial=deepcopy(case)
    for p in trial["plans"]:
        p["orders"]=[o for o in p["orders"] if o["id"] not in drop]
        p["mutex"]=[pair for pair in p.get("mutex",[]) if not set(pair)&drop]
    original=dispatch(case)
    known = _approved(case, original)
    affected = [r for r in original.get("rows",[]) if known and r["order"] in drop]
    result = dispatch(trial)
    approved = _approved(trial, result)
    extra = sorted(set(original["selected"]) - drop - set(result["selected"])) if known and approved else []
    if extra:
        result.update(status="review", verified=False,
                      errors=[f"另有已选项目未排入，需管理组确认 {extra}"])
    return dict(status="simulation" if approved and not extra else "review",source=signature(case),
                excluded=sorted(drop),affected=affected,affected_known=known,additional_deferred=extra,
                result=result,notice="仅作调整建议，不改变委托单。原占用时段须结合新方案判断可用性。")
