"""V8.1 dispatcher. Keep V8's verifier and output contract, change the search policy only."""
from __future__ import annotations
import copy, math
from time import perf_counter as now
import v81base
# Initialise the HiGHS scheduler before any embedded legacy workflow.
from run import initialize_solver
from hybrid import (ERR, fingerprint, context as base_context, memory_blocked, import_v7, freeze, read_memory,
                    score, choose, compatible_short, run_compatible, inspect_plan,
                    _executing, execution_snapshot)
import short_hybrid as sh
import joint_hybrid as jh
import joint_exact
import policy81,compact,focus,wide81,tail81,backfill


def planned_reserves(data):
    """Do not reserve handover/restart twice if those steps are in the standard."""
    if 'plans' not in data:return data
    plans=[]
    for p in data['plans']:
        q=dict(p)
        for key in ('delivery','restart'):
            flag=p.get(key+'_in_standard',False)
            if not isinstance(flag,bool):
                raise ValueError(key+'_in_standard 必须是布尔值')
            if flag:q[key]=0
        plans.append(q)
    return dict(data,plans=plans)


def context(data):
    return base_context(planned_reserves(data))


def _probe(d,record,end,emit,goal,scope):
    """A speculative repair cannot dictate the solution or consume the whole budget."""
    t=now()
    details=dict(memory_reused=0,local_attempts=0,memory_status='skipped')
    pins=[]
    try:
        if "plans" in d:
            old=jh._local(dict(d,objective=goal,scope=scope),record,end,details)
            if old and now()<end:
                result,keep=old
                if emit(result['rows'],result['briefings'],dict(phase='repair')):
                    pins=[r for r in result['rows'] if r['order'] in keep]
        elif now()<end:
            fixed=sh._restore(d,record,details)
            if fixed and now()<end:
                space=sh.Space(d,0)
                sh._night_filter(space.net)
                net=sh._level_neutral(space.net)
                rows=net.decode(sh._hint(space,fixed),pinned=fixed)
                if rows is not None and now()<end and emit(rows,[],dict(phase='repair')):
                    pins=fixed
                    details.update(memory_status="partial",local_attempts=1)
    except ERR:
        details['memory_status']='invalid_history'
    details.update(memory_reused=len({r['order'] for r in pins}),seconds=now()-t)
    return details,pins


def _search(d,seed,until,emit,record,goal,scope,decision,options,info):
    route=decision["route"]
    action=decision["memory"]
    n=decision["orders"]
    start=now()
    stage=None
    if action=='probe':
        stage,pins=_probe(d,record,start+.15*max(0.,until-start),emit,goal,scope)
        decision['probe']=stage
    if action not in ('local','incumbent'):record=None
    if route in ('short','joint'):
        if route=='short':return sh.run(d,seed,until,emit,record,goal)
        return jh.run(d,seed,until,emit,record,goal,scope)
    # Independent construction may need to explore a legal start that ranks below
    # an older verified plan. Keep its private best separate from the global best.
    def explore(rows,talks,meta):
        previous=info['rejected']
        emit(rows,talks,meta)
        return previous==info['rejected'] and now()<until
    if route=='pack':
        stats=backfill.run(d,seed,until,explore,None,goal)
    else:
        reserve=min((until-now())*.06,.004*n+.2) if route=='wide' else 0.
        runner={"compact":compact,"focus":focus,"wide":wide81}[route]
        stats=runner.run(d,seed,until-max(0.,reserve),explore,None,goal,scope)
        if route=='wide' and options and now()<until:
            top=min(options.values(),key=lambda z:z['rank'])
            stats['tail']=tail81.polish(d,top,until,emit)
    if stage:
        stats.update(memory_status=stage["memory_status"],memory_reused=stage["memory_reused"],
                     memory_final=0)
        if pins and options:
            primary=min(options.values(),key=lambda x:x["rank"])
            if "plans" in d:
                a=joint_exact._by_order(pins)
                b=joint_exact._by_order(primary["rows"])
                stats["memory_final"]=sum(k in b and joint_exact._signature(r)==joint_exact._signature(b[k])
                                          for k,r in a.items())
            else:stats["memory_final"]=sh._unchanged(pins,primary['rows'])
    return stats


def solve(data,*,seconds=30,seed=113,history=None,objective=None,tolerance=None,scope="company",
          repeat="reuse",progress=None,fixed=False,decisions=None,patches=None,keep_memory=True):
    """One absolute budget. Only candidates fully rechecked by the deadline are retained."""
    started=now()
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0:
        raise ValueError("seconds 须为有限正数")
    if repeat not in ("reuse","improve") or scope not in ("company","unit") or type(seed) is not int:
        raise ValueError("种子、调度范围或历史模式不合法")
    if not isinstance(data,dict):raise ValueError("请提供计划对象")
    goal=objective if objective is not None else data.get("objective","time")
    if goal not in ('time','people','overtime'):raise ValueError("目标仅支持 time、people、overtime")
    tol=tolerance if tolerance is not None else data.get('tolerances',{}).get(goal,data.get("tolerance",0) if goal=="time" else 0)
    if type(tol) is not int or tol<0:raise ValueError("容差须为非负整数")
    until=started+seconds
    info=dict(automatic_release=False,budget=seconds,seed=seed,objective=goal,scope=scope,tolerance=tol,
              fixed=fixed,verified=False,business_verified=False,history="cold",memory=None,
              route="hybrid",version="8.1",decision=dict(route="review",memory="policy"),optimality_proven=False,trace=[],rejected=0,late=0)
    def finish(status,**extra):
        return {**info,**extra,"status":status,"elapsed":now()-started}
    try:
        raw=fingerprint(data)
        info['input']=raw
        joint='plans' in data
        if joint and _executing(data):
            return finish("review",reason="执行期仅核对实绩，不调动已开工任务",execution=execution_snapshot(data))
        if joint and (patches or decisions):raise ValueError("联合计划请先完成单据确认")
        if not joint:
            if scope!="company":raise ValueError("单位自排须用联合计划")
            if decisions or patches or compatible_short(data) or inspect_plan(data)["errors"]:
                r=run_compatible(data,goal,max(.001,until-now()),patches,decisions,fixed)
                if now()>until:return finish("unknown",reason="专用模型未在限时内完成")
                return {**info,**r,"decision":dict(route="business",memory="policy",reason="资料待确认或专用业务模型"),"elapsed":now()-started}
        elif not data.get("plans"):raise ValueError("联合计划不能为空")
        source=data
        if fixed:
            source=copy.deepcopy(data)
            for p in source.get('plans',[source]):
                for o in p['orders']:o['priority']='P0'
        d=context(source)
        if not joint and goal=='overtime' and not d.get("rules"):
            raise ValueError("加班目标必须有个人日历及工时规则")
        info['model_input']=fingerprint(d)
        rec,state=read_memory(history,d,scope)
        info["history"]=state
    except ERR as exc:
        return finish("review",reason=str(exc))
    check_seconds=0.0
    options={}
    def emit(rows,briefings,meta):
        nonlocal check_seconds
        if now()>=until:
            info['late']+=1
            return False
        then=now()
        try:
            z=score(d,rows,briefings,goal,scope)
            if fixed and z['deferred']:raise ValueError("固定清单未排完")
        except ERR as exc:
            info['rejected']+=1
            info.setdefault("first_rejection",str(exc)[:350])
            return False
        finally:check_seconds+=now()-then
        value=z['rank']
        if options:
            best=min(q['rank'] for q in options.values())
            if value[:2]>best[:2] or (value[:2]==best[:2] and value[2]>best[2]+tol):return False
        else:best=None
        key=tuple(value[:3])
        if key in options and options[key]['cost']<=z['cost']:return False
        z["source"]=meta.get("phase","candidate")
        z['at']=now()-started
        if z['at']>seconds:
            info["late"]+=1
            return False
        options[key]=z
        if best is None or value<best:
            for k in list(options):
                if k[:2]!=key[:2] or k[2]>key[2]+tol:del options[k]
            event={k:z[k] for k in ('rank','count','people','finish','overtime','transfer','at','source')}
            event['checksum']=fingerprint([rows,briefings])
            info["trace"].append(event)
            if progress is not None:progress(copy.deepcopy(event),copy.deepcopy(rows),copy.deepcopy(briefings))
        return True

    stats={}
    reuse=False
    if rec and state=="same" and rec.get('raw')==raw and rec.get("objective")==goal and rec.get('tolerance')==tol:
        accepted=emit(rec["rows"],rec["briefings"],{"phase":"history_verified"})
        if accepted and list(options.values())[0]["rank"]==rec.get("rank"):
            if isinstance(rec.get("balanced"),dict):
                b=rec["balanced"]
                emit(b.get("rows"),b.get("briefings"),{"phase":"history_balanced"})
            stats=dict(memory_reused=len({x['order'] for x in rec['rows']}))
            info['history']="replayed"
            reuse=repeat=="reuse"
        else:
            info["history"]="rejected"
            rec=None
    elif state=="same":
        info["history"]="retargeted"
    if reuse:
        info["decision"]=dict(route="replay",memory="exact",reason="相同输入、目标及作用范围，原班表重新复核通过")
    else:
        try:
            info["decision"]=policy81.decide(d,goal,scope,until-now(),rec,info["history"])
        except ERR as exc:
            return finish("review",reason="无法确定求解路径 "+str(exc))
    t_init=now()-started
    if not reuse and now()<until:
        try:
            stats=_search(copy.deepcopy(d),seed,until,emit,rec,goal,scope,info["decision"],options,info)
        except ERR as exc:
            # An unexpected optimisation failure must be visible even with a valid fallback.
            info["solver_error"]=type(exc).__name__+" "+str(exc)[:500]
            if not options:return finish("review",reason=info["solver_error"])
    info["init_seconds"]=t_init
    info["validation_seconds"]=check_seconds
    info["stats"]=stats
    info["search_elapsed"]=now()-started
    if not options:
        # Only a complete, unrestricted short model can certify infeasibility.
        # A failed neighbourhood, heuristic or deadline is never sufficient.
        if (not joint and not info["rejected"] and not info["late"] and
                stats.get("infeasibility_proven") and stats.get("status")=="infeasible" and
                any(e.get("mode")=="exact" and e.get("scope")=="global" and
                    e.get("status")=="infeasible" for e in stats.get("exact_log",[]))):
            return finish("infeasible",infeasibility_proven=True,
                          reason="完整短班模型已证明在当前输入和时间步长下无解")
        return finish("review" if info["rejected"] or stats.get('status') in ('invalid','review') else "unknown",
             reason=info.get("first_rejection",stats.get("message","未取得通过原始数据复核的限时方案，不能据此断定无解")))
    primary,balanced=choose(list(options.values()),tol)
    if stats.get("optimality_proven") and not joint and goal=="time" and stats.get("final_rank")==primary["rank"]:
        info['optimality_proven']=True
    info.update(first_at=info["trace"][0]['at'],best_at=primary["at"],verified=True,
                business_verified=primary['hours_checked'] and balanced['hours_checked'],
                duplicate=primary is balanced,options=len(options))
    if not primary['hours_checked']:info["warning"]="缺个人工时参数，仅通过模型校验，不能确认工时合规"
    if joint and d.get('resource_mode','off')=='off':
        info["equipment_note"]="未启用设备容量，未核共享设备"
    if keep_memory and not memory_blocked(d):
        info["memory"]=freeze(d,raw,scope,goal,tol,primary,balanced)
    if fingerprint(data)!=raw:raise AssertionError("原始数据发生变动")
    return finish("feasible" if info["business_verified"] else "model_only",
                  primary=primary,balanced=balanced)
