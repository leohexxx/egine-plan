"""Joint plan repair. Keep independent components, rebuild the rest, then recheck the whole roster."""
from collections import defaultdict
from copy import deepcopy
from math import isfinite
from time import perf_counter

from .calendar_policy import apply_calendars
from .coordination import cache_record, signature, _temporary
from .dispatch import dispatch, prepare, validate_dispatch, SearchDeadline
from .intake import _reach
from .multistart import _score
from .protection import _executing, _locked_steps, partial_locks


def _components(case):
    neighbors=defaultdict(set)
    for plan in case["plans"]:
        teams={}
        for o in plan["orders"]:
            oid=o["id"]
            for r in o.get("requires",[]):
                neighbors[oid].add(r["order"])
                neighbors[r["order"]].add(oid)
            if o.get("team") and (o.get("briefing") or o.get("has_briefing") or
                    any(s.get("kind")=="briefing" for s in o["steps"])):
                peer=teams.setdefault(o["team"],oid)
                neighbors[oid].add(peer)
                neighbors[peer].add(oid)
        for a,b in plan.get("mutex",[]):
            neighbors[a].add(b)
            neighbors[b].add(a)
    return neighbors


def _subset(case, selected):
    plans=[]
    for p in case["plans"]:
        jobs=[o for o in p["orders"] if o["id"] in selected]
        if jobs:
            plans.append(dict(p,orders=jobs,mutex=[x for x in p.get("mutex",[]) if set(x)<=selected]))
    return dict(case,plans=plans)


def _match_history(case,record):
    """An order number can change. Standard, version, dependencies and plan scope may not."""
    if (not isinstance(record,dict) or record.get("checksum")!=signature(
            {k:v for k,v in record.items() if k!="checksum"}) or _temporary(case)):
        return {},[],[]
    def key(plan, order):
        return (plan["plant"],plan["unit"],plan.get("type"),plan.get("category"),order["standard"])
    previous=defaultdict(list)
    selected={r["order"] for r in record["rows"]}
    for p in record["plans"]:
        for o in p["orders"]:
            if o["id"] in selected:
                previous[key(p,o)].append((p,o))
    current=defaultdict(list)
    for p in case["plans"]:
        for o in p["orders"]:
            current[key(p,o)].append((p,o))
    pair=[]
    for k,items in current.items():
        if len(items)==len(previous[k])==1:
            (p,o),(q,r)=previous[k][0],items[0]
            pair.append((p,o,q,r))
    mapping={o["id"]:r["id"] for p,o,q,r in pair}
    matched,shifts,groups={},{},{}
    for p,o,q,r in pair:
        prior=deepcopy(o)
        prior["id"]=r["id"]
        for edge in prior.get("requires",[]):
            edge["order"]=mapping.get(edge["order"])
        if prior!=r:
            continue
        delta=q["begin"]-p["begin"]
        matched[o["id"]]=r["id"]
        shifts[o["id"]]=delta
        if o.get("team"):
            groups[p["plan"],o["team"]]=(q["plan"],delta)
    rows=[dict(row,order=matched[row["order"]],begin=row["begin"]+shifts[row["order"]],
               finish=row["finish"]+shifts[row["order"]]) for row in record["rows"] if row["order"] in matched]
    meetings=[]
    for row in record["briefings"]:
        k=row["plan"],row["team"]
        if k in groups:
            pid,dt=groups[k]
            meetings.append(dict(row,plan=pid,begin=row["begin"]+dt,finish=row["finish"]+dt))
    return matched,rows,meetings


def _repair(case, keep, rows, meetings, ids, scope, deadline):
    """A boundary never cuts a dependency, mutex pair or common briefing."""
    frozen=_subset(case,keep)
    group_keys={(p["plan"],o.get("team")) for p in frozen["plans"] for o in p["orders"]
                if o.get("briefing") or o.get("has_briefing") or
                   any(s.get("kind")=="briefing" for s in o["steps"])}
    old_rows=[r for r in rows if r["order"] in keep]
    old_talks=[r for r in meetings if (r["plan"],r["team"]) in group_keys]
    # Build raw work and briefing events only. Travel and waits are derived again at each pass.
    audit=validate_dispatch(dict(frozen,events=[]),old_rows,old_talks,scope)
    if not audit["ok"] or audit["defects"] or audit["timeline"]["warnings"]:
        return None
    fixed=[r for r in audit["timeline"]["events"] if r["kind"] in ("work","briefing")]
    if ids-keep:
        active=_subset(case,ids-keep)
        active["events"]=[*case.get("events",[]),*fixed]
        trial=dispatch(active,scope,deadline=deadline)
        if trial["status"]!="feasible":
            return None
        old_rows=old_rows+trial["rows"]
        old_talks=old_talks+trial["briefings"]
    return _score(case,case.get("objective","time"),scope,old_rows,old_talks)


def solve_repair(data, record=None, *, seconds=60, compare=False):
    """One budget per path. A full cold solve is always available on a miss."""
    if type(seconds) not in (float,int) or not isfinite(seconds) or seconds<=0:
        raise ValueError("局部重排须指定正数秒预算")
    if _executing(data):
        return dict(dispatch(data),used=False,hit=False,read_only=True)
    start=perf_counter()
    case=apply_calendars(data)
    scope=case.get("scope","company")
    mode=case.get("objective","time")
    if scope not in ("unit","company") or mode not in ("time","people","overtime"):
        raise ValueError("范围或主目标无效")
    orders,_,_,_,defects,*_=prepare(case)
    ids=set(orders)
    if defects:
        return dict(status="review",defects=defects,verified=False,used=False,hit=False)
    # A local subset cannot retain reservations belonging to another unit,
    # a dated external decision or a one-off arrival. Rebuild and audit the complete case.
    history_ok=(not _temporary(case) and not case.get("temporary_transfers") and
                case.get("resource_mode","off")=="off" and "external" not in case
                and not case.get("published_rows") and not case.get("published_briefings")
                and not _locked_steps(case) and not partial_locks(case)
                and all(not o.get("pre_completed") and not any(s.get("pre_completed") for s in o["steps"])
                        for p in case["plans"] for o in p["orders"]))
    matched,rows,talks={},[],[]
    if history_ok and record:
        try:
            matched,rows,talks=_match_history(case,record)
        except (KeyError,ValueError,TypeError,IndexError,AttributeError):
            matched,rows,talks={},[],[]
    trials=[]
    best=None
    first=None
    chosen,kept=None,set()
    def retain(result,path,frozen,t0):
        nonlocal best,first,chosen,kept
        ok=bool(result and result.get("verified") and result.get("status")=="feasible")
        elapsed=perf_counter()-t0
        trials.append(dict(path=path,retained=len(frozen),replanned=len(ids-frozen),
                           seconds=round(elapsed,6),status="feasible" if ok else "unknown",
                           rank=result["rank"] if ok else None))
        if ok:
            if first is None:
                first=round(perf_counter()-start,6)
            if best is None or result["rank"]<best["rank"]:
                best,chosen,kept=result,path,frozen

    if matched:
        neighbors=_components(case)
        dirty=ids-set(matched.values())
        # Reopen absent workers' orders and their linked jobs before attempting a partial solve.
        eligible={w["id"] for w in case["workers"] if not w.get("simulated") and not w.get("reserve")}
        dirty.update(row["order"] for row in rows if any(w not in eligible for ws in row["crew"].values() for w in ws))
        keep=ids-_reach(dirty,neighbors)
        local_end=start+seconds*(1 if compare else 0.65)
        for index in range(2):
            if not keep or perf_counter()>=local_end:
                break
            t=perf_counter()
            try:
                result=_repair(case,keep,rows,talks,ids,scope,local_end)
            except (SearchDeadline,ValueError,KeyError,TypeError,IndexError,AttributeError):
                result=None
            retain(result, "local" if index==0 else "expanded",keep,t)
            if result and not result.get("deferred"):
                break
            # Release dependencies on the units whose content changed. Keep unrelated units.
            changed={p["unit"] for p in case["plans"] if any(o["id"] not in keep for o in p["orders"])}
            subset={o["id"] for p in case["plans"] if p["unit"] not in changed for o in p["orders"]}
            less=keep & subset
            if less==keep:
                break
            keep=less
    cold=None
    if compare or not best or best["deferred"]:
        t=perf_counter()
        try:
            cold=dispatch(case,scope,deadline=(t if compare else start)+seconds)
            if cold.get("status")=="feasible":
                cold=_score(case,mode,scope,cold["rows"],cold["briefings"])
        except SearchDeadline:
            cold=None
        retain(cold,"cold",set(),t)
    output=dict(best or cold or dict(status="unknown",verified=False))
    output.update(hit=bool(matched),matched=len(matched),used=bool(kept),retained=sorted(kept),
                  replanned=sorted(ids-kept),chosen_path=chosen,trials=trials,first_seconds=first,
                  elapsed_seconds=round(perf_counter()-start,6),seconds_per_path=seconds,
                  optimality_proven=False,read_only=True)
    if best and history_ok:
        output["joint_record"]=cache_record(case,best)
    return output
