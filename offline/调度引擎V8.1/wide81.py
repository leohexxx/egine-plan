"""Dispatch alternatives for large company-wide plans. A single deadline covers all stages."""
import v81base
from time import perf_counter as now
import joint_hybrid,joint_search,joint_exact


class _Complete(Exception):
    pass


def run(d,seed,until,emit,record=None,goal="time",scope="company"):
    case=dict(d,scope=scope,objective=goal)
    n=sum(len(p['orders']) for p in case['plans'])
    if goal!='time' or scope!='company' or joint_hybrid._special(case) or record:
        return joint_hybrid.run(d,seed,until,emit,record,goal,scope)
    t=now()
    stats=dict(exact_calls=0,exact_improved=0,phase_seconds={},crossovers=0,repairs=0,
               construction=[],exact=[],early_complete=False,optimality_proven=False)
    best=None
    def track(rows,talks,meta):
        nonlocal best
        if now()>=until:return
        key=meta['rank']
        if best is not None and key>=best['rank']:return
        best=dict(rows=rows,briefings=talks,rank=list(key))
        emit(rows,talks,dict(phase='joint_'+meta.get("method",meta.get("phase","search"))))
    def discover(rows,talks,meta):
        track(rows,talks,meta)
        stats["construction"].append(dict(at=now()-t,phase=meta["phase"],rank=meta["rank"],
                                       attempt=meta.get("attempt"),operators=meta.get("operators",[])))
        if len({r["order"] for r in rows})==n and now()<until:
            stats['early_complete']=True
            raise _Complete
    try:
        sub=joint_search.run(case,"GA_ALNS",seed,t+.39*(until-t),discover,round_limit=16)
        stats.update(crossovers=sub["crossovers"],repairs=sub["repairs"])
    except _Complete:
        # Count only the improving moves observed. Subsequent passes retain the complete roster.
        stats.update(crossovers=sum("crossover" in a['operators'] for a in stats['construction']),
                     repairs=sum('repair' in a['operators'] for a in stats['construction']))
    stats["phase_seconds"]["construct"]=now()-t
    if not best:
        return joint_hybrid.run(d,seed,until,emit,None,goal,scope)
    for method,fraction in (('CP',.55),('MIP',1.)):
        t=now()
        if until-t<max(.15,.002*n):break
        z=joint_exact.run(case,method,seed,t+fraction*(until-t),track,incumbent=best)
        stats["phase_seconds"][method]=now()-t
        stats["exact_calls"]+=z['solve_calls']
        stats["exact_improved"]+=z['improvements']
        stats["exact"].append({k:z[k] for k in ("method","solve_calls","improvements","statuses")})
    stats['status']="verified"
    return stats
