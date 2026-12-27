"""Candidate comparison for fixed multi-unit scopes, split work and handovers allowed."""
from copy import deepcopy
from itertools import combinations
from time import perf_counter
from .dispatch import dispatch
from .joint_support import _environment,_evaluate,_frontier
from .multistart import _profiles
from .coordination import signature


def _order(s):
    return s["added"],s["added_minutes"],s["soft_score"],s["makespan"],s["overtime"]


def _pools(pool,limit):
    # Test the full pool early. A failed smaller subset never proves it impossible.
    yield ()
    if pool:
        yield pool
    if len(pool)>4:
        # Removing one at a time from a full feasible crew is useful when
        # many singletons would all fail. Subsets are not assumed monotone.
        for i in range(len(pool)):
            yield pool[:i]+pool[i+1:]
        for k in reversed(range(1,len(pool)-1)):
            yield pool[:k]
            yield pool[-k:]
    elif len(pool)>1:
        tested=0
        for k in range(1,len(pool)):
            for subset in combinations(pool,k):
                yield subset
                tested+=1
                if tested>=limit:
                    return


def _choose(candidates):
    best=min(candidates,key=_order)
    selected=set(best["support"])
    comparable=[s for s in candidates if set(s["support"])==selected]
    time=min(comparable,key=lambda s:(s["makespan"],s["overtime"],s["soft_score"],s["added_minutes"]))
    ot=min(comparable,key=lambda s:(s["overtime"],s["makespan"],s["soft_score"],s["added_minutes"]))
    return dict(support=best,time=time,overtime=ot)


def search(case,*,seconds=60,limit=72,seed=113):
    start=perf_counter()
    if type(limit) is not int or not 2<=limit<=2000 or not 0<seconds<86400:
        raise ValueError("试算次数须为 2 至 2000，秒数大于零且小于 86400")
    env=_environment(case)
    original,people,holds=env[:3]
    candidates=[]
    log=[]
    stop="候选已检查"
    # In the first pass keep the plan's overtime permission unchanged.
    # An additional pass tries a tighter work calendar. All results must
    # pass validation again on the original data, including standby and travel.
    profiles=list(_profiles(original,4,seed,"company"))
    for active in _pools(tuple(sorted(holds)),limit):
        for normal_only in (False,True):
            for label,profile,_ in profiles:
                if len(log)>=limit or (log and perf_counter()-start>=seconds):
                    stop="次数上限" if len(log)>=limit else "时间上限"
                    break
                d=deepcopy(profile)
                d["workers"]=[w for w in d["workers"] if w["id"] not in holds or w["id"] in active]
                if normal_only:
                    for p in d["plans"]:
                        p["overtime"]=[]
                for w in active:
                    d.setdefault("events",[]).extend(holds[w])
                row=dict(sequence=label,normal_only=normal_only,pool=list(active),accepted=False)
                log.append(row)
                result=dispatch(d, allow_simulated=True)
                row["status"]=result["status"]
                if not result.get("verified") or result["status"]!="feasible":
                    continue
                sol,errors=_evaluate(env,result["rows"],result["briefings"],allow_segments=True)
                if errors:
                    row["reason"]=errors[0]
                    continue
                row.update(accepted=True,key=list(_order(sol)),actual=sorted(sol["support"]))
                candidates.append(sol)
            if stop!="候选已检查":
                break
        if stop!="候选已检查":
            break
    output=dict(snapshot=signature(case),status="unknown",verified=False,optimality_proven=False,
             trials=log,stop=stop,seconds=perf_counter()-start,accepted=len(candidates),
             scope_note="固定清单，给定单工种候选池。人数是已证可行的补人上界，未找到不表示必然缺人。")
    if candidates:
        winners=_choose(candidates)
        output.update(status="feasible",verified=True,comparison_support=sorted(winners["support"]["support"]),
                      frontier=_frontier(candidates),**winners)
    return output


def replay(case,report):
    errors=[]
    if (signature(case)!=report.get("snapshot") or report.get("optimality_proven") is not False or
          report.get("status")!="feasible" or not report.get("verified")):
        return dict(ok=False,errors=["输入已变或无可验结果"])
    env=_environment(case)
    keys=[]
    for label in ("support","time","overtime"):
        old=report[label]
        checked,issues=_evaluate(env,old["rows"],old["briefings"],allow_segments=True)
        if issues or old!=checked:
            errors.append(label+" 排班或指标不一致")
            continue
        if sorted(old["support"])!=report["comparison_support"]:
            errors.append("增援名单不一致")
        keys.append(list(_order(old)))
    accepted=[r for r in report["trials"] if r["accepted"]]
    if not accepted or len(accepted)!=report["accepted"] or len(keys)!=3:
        errors.append("缺少已核实的候选")
    else:
        ref=[r["key"] for r in accepted if r["actual"]==report["comparison_support"]]
        if not ref or (keys[0]!=min(r["key"] for r in accepted) or
                keys[1]!=min(ref,key=lambda s:(s[3],s[4],s[2],s[1])) or
                keys[2]!=min(ref,key=lambda s:(s[4],s[3],s[2],s[1]))):
            errors.append("记录中的选优结果有误")
    return dict(ok=not errors,errors=errors)
