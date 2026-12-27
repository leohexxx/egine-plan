"""Small multi-unit schedules: independent local crews, CP-SAT retiming, MILP edits."""
from collections import Counter, defaultdict
from time import perf_counter as now
from math import isfinite
import v81base
import joint_exact
import joint_hybrid
import joint_search
from ortools.sat.python import cp_model
from planner.dispatch import Builder, SearchDeadline, prepare
from planner.protection import _executing
from planner.timeline import _travel


def _retime(case, origin, seed, until, log):
    """Move many linked operations at once, retaining the selected orders and talks.

    This is a restricted proposal model. Calendar, qualification, and cumulative
    limits are always checked on the complete roster before it may be emitted.
    """
    rows = origin["rows"]
    talks = {(b["plan"], b["team"]): b for b in origin["briefings"]}
    if len(rows)>450 or len(talks)!=len(origin["briefings"]):
        log["status"]="size_or_split_briefing"
        return
    orders, plans, steps, _, _, pred, mutex = prepare(case)
    per_plan = {p["plan"]:p for p in case["plans"]}
    staff = {w["id"]:w for w in case["workers"] if not w.get("reserve") and not w.get("simulated")}
    tick = case["tick"]
    counts = Counter((r["order"],r["step"]) for r in rows)
    load = Counter(w for r in rows for crew in r["crew"].values() for w in crew)
    peak = max(load.values(), default=0)
    model = cp_model.CpModel()
    starts, ends, options = [], [], {}
    by_order, by_step, by_worker = defaultdict(list), defaultdict(list), defaultdict(list)
    close = {k:model.new_int_var(p["begin"]+p["delivery"],p["begin"]+p["window"]-p["restart"],"")
             for k,p in per_plan.items()}

    # Split steps stay at the accepted times with their current handover.
    for i,r in enumerate(rows):
        if now()>=until:
            return
        oid=r["order"]
        key=(oid,r["step"])
        order,plan,step=orders[oid],plans[oid],steps[key]
        duration=r["finish"]-r["begin"]
        lower=max(plan["begin"]+plan["delivery"],step.get("earliest",plan["begin"]))
        upper=min(plan["begin"]+plan["window"]-plan["restart"],
                  step.get("latest_finish",plan["begin"]+plan["window"]))-duration
        talk=talks.get((plan["plan"],order.get("team"))) if order.get("briefing") else None
        if talk and r["crew"]:
            lower=max(lower,talk["finish"])
        if counts[key]>1 or r["begin"]%tick:
            start=model.new_constant(r["begin"])
        else:
            slot=model.new_int_var(-(-lower//tick),upper//tick,"")
            model.add_hint(slot,r["begin"]//tick)
            start=slot*tick
        starts.append(start)
        ends.append(start+duration)
        model.add(close[plan["plan"]]>=ends[i])
        by_step[key].append(i)
        by_order[oid].append(i)
        site=dict(plant=plan["plant"],unit=plan["unit"],order=oid,
                  equipment=order["equipment"],kind="work")
        assigned={w for ids in r["crew"].values() for w in ids}
        for trade,crew in r["crew"].items():
            for w in crew:
                # Limit alternatives to single-seat, heavily booked trades. An
                # alternative must be in the original briefing, if required.
                pool=[]
                if len(crew)==1 and counts[key]==1 and load[w]>=peak-1:
                    level=step.get("grades",{}).get(trade,[0])[0]
                    source=talk["workers"] if talk else (
                        v for v,g in staff.items() if g.get("company")==order.get("company"))
                    pool=[v for v in source if v not in assigned and v in staff
                          and load[v]<load[w] and staff[v]["trades"].get(trade,-1)>=level]
                if pool:
                    names=[w]+sorted(pool,key=lambda v:(load[v],v))[:2]
                    bits={v:model.new_bool_var("") for v in names}
                    options[i,trade]=bits
                    model.add_exactly_one(bits.values())
                    for v,b in bits.items():
                        model.add_hint(b,int(v==w))
                        by_worker[v].append((start,ends[i],site,[b]))
                else:
                    by_worker[w].append((start,ends[i],site,[]))

    # Require all incoming node predecessors. Mutex rules only forbid overlap.
    for key,indices in by_step.items():
        for src in sorted(pred[key]):
            for i in by_step.get(src,()):
                for j in indices:
                    model.add(ends[i]<=starts[j])
    for oid,others in sorted(mutex.items()):
        for other in sorted(others):
            if oid>=other:
                continue
            for i in by_order[oid]:
                if now()>=until:
                    return
                for j in by_order[other]:
                    before=model.new_bool_var("")
                    model.add(ends[i]<=starts[j]).only_enforce_if(before)
                    model.add(ends[j]<=starts[i]).only_enforce_if(~before)

    # Keep original talks fixed. A person who leaves a team can be removed
    # from the talk when materialising the solution. Match the original tier
    # rules for inter-unit and inter-equipment travel.
    for b in talks.values():
        p=per_plan[b["plan"]]
        place=dict(plant=p["plant"],unit=p["unit"],equipment="*",kind="briefing")
        a,f=model.new_constant(b["begin"]),model.new_constant(b["finish"])
        for w in b["workers"]:
            by_worker[w].append((a,f,place,[]))
    for events in by_worker.values():
        for i,(a,b,site,active) in enumerate(events):
            if now()>=until:
                return
            for u,v,other,use in events[:i]:
                before=model.new_bool_var("")
                go=_travel(site,other,case["rules"])[0]
                back=_travel(other,site,case["rules"])[0]
                model.add(b+go<=u).only_enforce_if(before,*active,*use)
                model.add(v+back<=a).only_enforce_if(~before,*active,*use)
    model.minimize(sum(close.values()))
    solver=cp_model.CpSolver()
    solver.parameters.num_search_workers=1
    solver.parameters.random_seed=seed%2147483647
    log["flexible_seats"]=len(options)
    remaining=until-now()
    if remaining<.015:
        return
    solver.parameters.max_time_in_seconds=remaining
    result=solver.solve(model)
    log.update(status=solver.status_name(result),solve_calls=1)
    if result not in (cp_model.FEASIBLE,cp_model.OPTIMAL) or now()>=until:
        return
    candidate=[dict(r,begin=solver.value(starts[i]),finish=solver.value(ends[i]))
               for i,r in enumerate(rows)]
    for (i,t),bits in options.items():
        crew={**candidate[i]["crew"],t:[v for v,b in bits.items() if solver.value(b)]}
        candidate[i]=dict(candidate[i],crew=crew)
    present=defaultdict(set)
    for r in candidate:
        oid=r["order"]
        if orders[oid].get("briefing"):
            group=plans[oid]["plan"],orders[oid]["team"]
            for crew in r["crew"].values():
                present[group].update(crew)
    briefings=[dict(b,workers=sorted(present[g])) for g,b in talks.items() if present[g]]
    try:
        return joint_search.recheck(case,candidate,briefings)
    except (KeyError,TypeError,ValueError) as exc:
        log.update(rejected=True,reason=str(exc)[:180])


def run(d,seed,until,emit,record=None,goal="time",scope="company"):
    """All construction, validation and refinement share one wall-clock limit."""
    if type(seed) is not int or type(until) not in (int,float) or not isfinite(until):
        raise ValueError("须给出整数种子及有限的绝对截止时间")
    start=now()
    n=sum(len(p["orders"]) for p in d["plans"])
    if (goal!="time" or scope!="company" or record is not None or _executing(d) or "external_before" in d
            or d.get("briefing_strategy")!="release" or joint_hybrid._special(d)
            or n>50 or len(d["plans"])<2 or until-start<.5):
        return joint_hybrid.run(d,seed,until,emit,record,goal,scope)

    case=dict(d,objective=goal,scope=scope)
    budget=until-start
    end=until-min(.15*budget,max(.025,n*.001))
    winner=None
    stats=dict(memory_reused=0,memory_final=0,objective=goal,scope=scope,
               construction=[],retiming=[],exact_calls=0,exact_improved=0,
               crossovers=0,repairs=0,emitted=0,optimality_proven=False,
               solver_threads=1,method="local_company_cp_mip",phase_seconds={})

    ids=[w["id"] for w in case["workers"]]
    if (len(set(ids))!=len(ids) or any(w.get("simulated") for w in case["workers"])
            or prepare(case)[4]):
        return dict(stats,status="review",message="请核对委托单缺陷和实名人员库")

    def publish(rows,talks,meta):
        nonlocal winner
        if now()>=end:
            return
        improved=winner is None or meta["rank"]<winner["rank"]
        if not improved and meta["rank"][:2]!=winner["rank"][:2]:
            return
        if emit(rows,talks,meta) is False:
            return
        if improved:
            winner=dict(rows=rows,briefings=talks,rank=meta["rank"])
            stats.update(best_rank=meta["rank"],best_phase=meta["phase"])
        if stats["emitted"]==0:
            stats["first_seconds"]=now()-start
        stats["emitted"]+=1

    origins=[]
    for mode in ("company","unit"):
        limit=start+.31*budget
        if now()>=limit:
            break
        result=next(joint_search.seed_solutions(dict(case,scope=mode),seed,limit),None)
        if result:
            name,z=result
            if mode=="unit":
                z=joint_search.recheck(case,z["rows"],z["briefings"])
            origins.append((mode,z))
            stats["construction"].append(dict(scope=mode,rule=name,rank=z["rank"]))
            publish(z["rows"],z["briefings"],dict(phase="initial_"+mode,**joint_search.summary(z)))
    # A separate scratch construction allows optional and mandatory tasks to
    # compete for early slots together. Discard it if not all can be included.
    if now()<limit:
        local=dict(case,scope="unit")
        trial=next(t for name,t in joint_search.seed_cases(local,seed) if name=="scarcity_first")
        try:
            b=Builder(trial,"unit",deadline=limit)
            b.required=set(b.orders)
            proposal=b.run()
            if proposal is not None and now()<limit:
                z=joint_search.recheck(case,*proposal[:2])
                origins.append(("local_batch",z))
                stats["construction"].append(dict(scope="unit",rule="batch_scarcity",rank=z["rank"]))
                publish(z["rows"],z["briefings"],dict(phase="batch_scarcity",**joint_search.summary(z)))
        except SearchDeadline:
            stats["batch"]="deadline"
        except (KeyError, TypeError, ValueError) as exc:
            stats["batch"]="rejected"
            stats["batch_reason"]=str(exc)[:180]
    stats["phase_seconds"]["construct"]=now()-start
    if not origins:
        return joint_hybrid.run(d,seed,until,emit,record,goal,scope)

    # Local dispatch can avoid a bottleneck even when borrowing is permitted.
    # Give earlier access to the model with better priority coverage and time.
    t=now()
    for mode,z in sorted(origins,key=lambda pair:pair[1]["rank"]):
        if now()>=end or (winner is not None and z["rank"][:2]>winner["rank"][:2]):
            continue
        deadline=min(start+.69*budget,now()+.38*budget)
        if now()>=deadline:
            break
        log=dict(scope=mode,solve_calls=0,status="deadline",restricted=True)
        stats["retiming"].append(log)
        y=_retime(case,z,seed,deadline,log)
        stats["exact_calls"]+=log["solve_calls"]
        if y and now()<end:
            log["rank"]=y["rank"]
            stats["exact_improved"]+=int(winner is None or y["rank"]<winner["rank"])
            publish(y["rows"],y["briefings"],dict(phase="retime_cp_"+mode,**joint_search.summary(y)))
    stats["phase_seconds"]["CP"]=now()-t
    t=now()
    if winner and end>t:
        report=joint_exact.run(case,"MIP",seed,end,publish,incumbent=winner)
        stats["exact_calls"]+=report["solve_calls"]
        stats["exact_improved"]+=report["improvements"]
        stats["mip"]={k:report[k] for k in ("rounds","solve_calls","improvements","statuses")}
    stats["phase_seconds"]["MIP"]=now()-t
    stats["status"]="verified" if winner else "unknown"
    return stats
