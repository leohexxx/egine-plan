"""Joint planning portfolio. Every accepted roster is checked on the unmodified case."""
from collections import defaultdict
from math import isfinite
from time import perf_counter

import boot
from bench import digest
import joint_exact
import joint_search
from planner.calendar_policy import apply_calendars
from planner.coordination import _temporary, signature
from planner.dispatch import SearchDeadline, prepare
from planner.external import audit_external, resolve_external
from planner.intake import _reach
from planner.protection import _executing, _locked_steps, partial_locks
from planner.replan import _components, _match_history, _repair


_BAD_RECORD = (KeyError, IndexError, AttributeError, TypeError, ValueError)
_PHASES = ("memory","construct","GA_ALNS","CP","MIP")


def _special(case):
    """These imports need a full V7 dispatch. Never project their constraints to a subset."""
    if _temporary(case) or case.get("temporary_transfers"):
        return "temporary"
    if case.get("resource_mode","off")!="off" or "external" in case:
        return "resource_or_external"
    if (case.get("published_rows") or case.get("published_briefings") or _locked_steps(case)
            or partial_locks(case) or any(r.get("stage")=="issued" for r in [case,*case["plans"]])):
        return "published_or_locked"
    if any(p.get("allow_split_briefing") for p in case["plans"]):
        return "split_briefing"
    if any(o.get("pre_completed") or any(s.get("pre_completed") for s in o["steps"])
           for p in case["plans"] for o in p["orders"]):
        return "pre_completed"
    return None


def _worker_facts(case):
    facts = {}
    events = defaultdict(list)
    for e in case.get("events",[]):
        events[e["worker"]].append(e)
    for w in case["workers"]:
        facts[w["id"]] = ({k:v for k,v in w.items() if k not in ("history","team_history")},events[w["id"]])
    return facts


def _rules(case,seed):
    # Preserve V7's default for dedicated cases. A release-time briefing is
    # also worth trying if an unmodified crew calendar fails to place it.
    if "briefing_strategy" not in case:
        yield "default",case
    yield from joint_search.seed_cases(case,seed)


def _keep_talks(case, keep, rows, talks):
    # A removed order may have been the sole reason for a particular attendee.
    groups = {o["id"]:(p["plan"],o.get("team")) for p in case["plans"] for o in p["orders"]
              if o.get("briefing") or o.get("has_briefing")
              or any(s.get("kind")=="briefing" for s in o["steps"])}
    active = defaultdict(set)
    for row in rows:
        k = row["order"]
        if k in keep and k in groups:
            for ids in row["crew"].values():
                active[groups[k]].update(ids)
    return [dict(b,workers=sorted(active[b["plan"],b["team"]])) for b in talks
            if active[b["plan"],b["team"]]]


def _local(case, record, until, stats):
    """Return an audited incumbent and only the actually retained whole orders."""
    previous = record["case_data"]
    if record.get("input")!=digest(previous):
        stats["memory_status"]="input_mismatch"
        return None
    if record.get("scope",case["scope"])!=case["scope"]:
        stats["memory_status"]="scope_mismatch"
        return None
    if _executing(previous) or _special(previous):
        stats["memory_status"]="protected_history"
        return None
    # Validate the old rows against their own case before using the V7 mapping.
    old = joint_search.recheck(dict(previous,scope=case["scope"]),record["rows"],record["briefings"])
    envelope = dict(plans=previous["plans"],rows=old["rows"],briefings=old["briefings"],
                    scope=old["scope"],snapshot=signature(previous))
    envelope["checksum"]=signature(envelope)
    matched,rows,talks = _match_history(case,envelope)
    stats["memory_matched"]=len(matched)
    if not matched:
        stats["memory_status"]="no_match"
        return None
    ids = {o["id"] for p in case["plans"] for o in p["orders"]}
    prior, current = _worker_facts(previous),_worker_facts(case)
    changed = {w for w in prior if current.get(w)!=prior[w]}
    dirty = ids-set(matched.values())
    dirty.update(row["order"] for row in rows
                 if any(w in changed for staff in row["crew"].values() for w in staff))
    # Keep neither half of a changed dependency, mutex or joint team briefing frozen.
    keep = ids-_reach(dirty,_components(case))
    stats.update(memory_dirty=len(dirty),memory_affected=len(ids-keep))
    for path in ("local","expanded"):
        if not keep or perf_counter()>=until:
            break
        stats["local_attempts"]+=1
        try:
            result = _repair(case,keep,rows,_keep_talks(case,keep,rows,talks),ids,case["scope"],until)
        except SearchDeadline:
            break
        except _BAD_RECORD:
            result=None
        if (result and result["verified"] and result.get("constraints_verified",True)
                and not result.get("temporary_review") and perf_counter()<until):
            stats.update(memory_status=path,memory_reused=len(keep))
            return result,keep
        units = {p["unit"] for p in case["plans"] if any(o["id"] not in keep for o in p["orders"])}
        smaller = {o["id"] for p in case["plans"] if p["unit"] not in units for o in p["orders"]} & keep
        if smaller==keep:
            break
        keep=smaller
    stats["memory_status"]="no_valid_repair"
    return None


def run(data,seed,deadline,emit,record=None,objective="time",scope="company"):
    """Absolute perf_counter deadline. Accept raw cases or already expanded company calendars."""
    if objective not in ("time","people","overtime") or scope not in ("company","unit"):
        raise ValueError("无效的优化目标或调度范围")
    if type(seed) is not int or type(deadline) not in (int,float) or not isfinite(deadline):
        raise ValueError("需提供整数种子及有限的绝对截止时间")
    start=perf_counter()
    case=dict(data,objective=objective,scope=scope)
    n=sum(len(p["orders"]) for p in case["plans"])
    # Reserve time for the caller's independent replay of the last emitted roster.
    reserve=min(max(0.,deadline-start)*.16,max(.005,.00064*n,.00018*len(case["workers"])))
    until=deadline-reserve
    elapsed={k:0. for k in _PHASES}
    stats=dict(memory_reused=0,memory_matched=0,memory_final=0,local_attempts=0,
               memory_status="none",phase_seconds=elapsed,objective=objective,scope=scope,
               crossovers=0,repairs=0,exact_calls=0,exact_improved=0,emitted=0,alternatives=0,
               first_seconds=None,best_rank=None,optimality_proven=False,exact=[],construction=[],
               review_reserve=round(reserve,6))
    winner=None
    inherited={}
    frontier=[]
    def publish(rows,talks,info):
        nonlocal winner
        if perf_counter()>=until:
            return
        rank=info["rank"]
        primary = winner is None or rank<winner["rank"]
        metrics = (info["time"],info["people"],info["overtime"],info["transfer"],rank[3])
        if not primary:
            if rank[:2]!=winner["rank"][:2] or stats["alternatives"]>=5:
                return
            if any(all(x<=y for x,y in zip(v,metrics)) for v in frontier):
                return
            stats["alternatives"]+=1
        elif winner is None or rank[:2]!=winner["rank"][:2]:
            frontier.clear()
        frontier.append(metrics)
        if primary:
            winner=dict(rows=rows,briefings=talks,rank=list(rank))
            stats["best_rank"]=list(rank)
            stats["best_phase"]=info["phase"]
        if stats["first_seconds"] is None:
            stats["first_seconds"]=round(perf_counter()-start,6)
        stats["emitted"]+=1
        emit(rows,talks,dict(info,alternative=not primary,objective=objective,scope=scope))

    def finish(status):
        if winner is not None and inherited:
            final=joint_exact._by_order(winner["rows"])
            stats["memory_final"]=sum(k in final and joint_exact._signature(final[k])==sig
                                      for k,sig in inherited.items())
        stats.update(status=status,elapsed_seconds=round(perf_counter()-start,6),
                     phase_seconds={k:round(t,6) for k,t in elapsed.items()})
        return stats

    if perf_counter()>=until:
        return finish("deadline")
    if _executing(case):
        stats["message"]="执行中只核实实绩，不生成替代排班。"
        return finish("review")
    if (("company_calendars" in case or case.get("strict_overtime")) and
            (any("calendar_origin" not in w for w in case["workers"])
             or any("overtime" not in p for p in case["plans"]))):
        case=apply_calendars(case)
    if not case["plans"] or prepare(case)[4]:
        stats["message"]="请先核实计划、委托单和维标依赖。"
        return finish("review")
    if (any(w.get("simulated") for w in case["workers"]) or
            len({w["id"] for w in case["workers"]})!=len(case["workers"])):
        stats["message"]="正式联排要求实名且唯一的人员。"
        return finish("review")
    if scope=="unit" and any(not isinstance(x.get("company"),str) or not x["company"].strip()
           for x in [*case["workers"],*(o for p in case["plans"] for o in p["orders"])]):
        stats["message"]="单位自排需明确人员与委托单的单位归属。"
        return finish("review")
    if "external" in case or "external_before" in case:
        checked=audit_external(case)
        if not checked.get("ok") or not checked.get("ready"):
            stats["full_dispatch_reason"]="resource_or_external"
            stats["message"]="外部条件缺失、未确认或与停机窗口冲突。"
            return finish("review")
        case=resolve_external(case)
    if perf_counter()>=until:
        return finish("deadline")
    special=_special(case)
    stats["full_dispatch_reason"]=special
    if record is not None and special:
        stats["memory_status"]="full_dispatch_required"
    elif record is not None:
        t=perf_counter()
        try:
            local=_local(case,record,t+.47*(until-t),stats)
        except _BAD_RECORD:
            stats["memory_status"]="invalid_history"
            local=None
        if local:
            proposal,keep=local
            inherited={o:joint_exact._signature(rs) for o,rs in
                       joint_exact._by_order(proposal["rows"]).items() if o in keep}
            publish(proposal["rows"],proposal["briefings"],dict(phase="memory",
                    retained=len(keep),**joint_search.summary(proposal)))
        elapsed["memory"]+=perf_counter()-t

    # Preserve the first feasible witness immediately. The first dispatch has the
    # entire remaining budget; exhausting an arbitrary phase split must not lose it.
    estimate=0.
    construction_order=None
    if winner is None and perf_counter()<until:
        t=perf_counter()
        count={}
        joint_search._init_stats(count)
        for rule,trial in _rules(case,seed):
            if perf_counter()>=until:
                break
            before=perf_counter()
            result=joint_search._decode(case,trial,until,count)
            duration=perf_counter()-before
            stats["construction"].append(dict(rule=rule,seconds=round(duration,6),valid=bool(result)))
            if result is not None:
                estimate=duration
                construction_order=joint_search._encode(trial)
                publish(result["rows"],result["briefings"],dict(phase="construct",rule=rule,
                                                               **joint_search.summary(result)))
                break
            if count["failures"].get("invalid") or count["failures"].get("deadline"):
                break
        stats["construction_failures"]=count["failures"]
        elapsed["construct"]+=perf_counter()-t

    def precise(method, share, rounds):
        t=perf_counter()
        remaining=until-t
        if winner is None or special or remaining*share<max(.06,.00165*n):
            return
        sub=joint_exact.run(case,method,seed+len(stats["exact"]),t+remaining*share,publish,
                            incumbent=winner,round_limit=rounds)
        elapsed[method]+=perf_counter()-t
        stats["exact_calls"]+=sub["solve_calls"]
        stats["exact_improved"]+=sub["improvements"]
        stats["exact"].append({k:sub[k] for k in ("method","rounds","columns","solve_calls",
            "improvements","verified","rejected","statuses","solver_seconds","best_rank")})

    # Avoid another full decode before a first compact refinement on long jobs.
    if n>=250 or stats["memory_reused"]:
        precise("CP",.23,1)
    left=until-perf_counter()
    available=left*(1 if special or winner is None else (.39 if n>=250 else .52))
    if available>=max(.02,.001*n,estimate*1.12):
        t=perf_counter()
        def genetic(rows,talks,info):
            publish(rows,talks,dict(info,phase="GA_ALNS",stage=info["phase"]))
        sub=joint_search.run(case,"GA_ALNS",seed,t+available,genetic,incumbent=winner,
                             construction_order=construction_order,alternatives=True,
                             round_limit=12 if n>=250 else 28)
        stats.update(crossovers=sub["crossovers"],repairs=sub["repairs"],
                     genetic={k:sub[k] for k in ("attempts","valid","failures","iterations",
                              "improvements","operators","stop")})
        elapsed["GA_ALNS"]+=perf_counter()-t
    # CP and MIP both inherit the most recent complete roster. If only a small
    # fraction of the budget is left, run one backend rather than two short starts.
    precise("CP",.54 if until-perf_counter()>max(.20,.005*n) else 1.,None)
    precise("MIP",1.,None)
    if winner is None:
        reasons=set(stats.get("construction_failures",{})) | set(stats.get("genetic",{}).get("failures",{}))
        if reasons & {"review","invalid","partial","rejected","mismatch"}:
            stats["message"]="候选未通过人员、维标、交底或附加条件复核，请核实输入。"
            return finish("review")
    return finish("verified" if winner else "unknown")
