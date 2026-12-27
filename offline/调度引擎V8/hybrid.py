"""V8 offline portfolio. All choices remain proposals, even when verified."""
from __future__ import annotations
import copy, math, json, gzip, hashlib, sys
from time import perf_counter as now
from pathlib import Path
from collections import defaultdict
import boot
from planner.calendar_policy import apply_calendars
from planner.memory_ga import clean, _temporary
from planner.intake import inspect_plan, _reach
from planner.verify import check_schedule
from planner.timeline import audit_rows
from planner.multistart import _score
from planner.scoring import metrics
from planner.service import trial, demand
from planner.briefing_scope import needs_joint
from planner.protection import _executing, execution_snapshot
from planner.external import merge_external

SCHEMA="V8/R4/1"
ERR=(ValueError,KeyError,IndexError,TypeError,AttributeError,OverflowError)
LABELS=("历史与初排","遗传与邻域搜索","整数精修","独立复核","多方案比较")


def fingerprint(obj):
    raw=json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def context(data):
    d=copy.deepcopy(data)
    if "external" in d or "external_before" in d:
        if "plans" not in d:raise ValueError("外部条件须交给联合计划")
        d["external"]=merge_external(d.pop("external_before",None),d.get("external"))
    d=apply_calendars(d)
    if 'plans' in d:
        if _executing(d):raise ValueError("已进入执行期，禁止自动重排")
        if any(w.get('simulated') for w in d['workers']):
            raise ValueError("模拟增援人员仅可用于缺口测算")
        if d.get('decisions') or d.get('patches'):raise ValueError("请在委托单确认阶段处理临时变更")
        return d
    return clean(d)


def memory_blocked(d):
    plans=d.get('plans',[d])
    fields=('actual_rows','published_rows','issued','locks','temporary_transfers',
            'actual_briefings','published_briefings','external','external_before','patches','decisions')
    return any(any(r.get(k) for k in fields) or r.get("stage") in ("issued","executing")
               for r in [d,*plans]) or any(_temporary(p) for p in plans)


def family(d):
    if 'plans' in d:
        return ['joint',sorted([[str(p.get("plant","")),str(p.get("unit",""))] for p in d["plans"]])]
    return ['short',*[str(d.get(k,"")) for k in ("plant","unit","type")]]


def read_memory(source,d,scope):
    if source is None:return None,"cold"
    if memory_blocked(d):return None,"policy"
    try:
        if isinstance(source,(Path,str)):
            p=Path(source)
            b=p.read_bytes()
            source=json.loads(gzip.decompress(b) if p.suffix=='.gz' else b)
        if not isinstance(source,dict):raise ValueError("格式错误")
        if "v7_data" in source and "v7_record" in source:
            source=import_v7(source["v7_data"],source["v7_record"],scope=scope)
        payload=source["payload"]
        if payload["schema"]!=SCHEMA or fingerprint(payload)!=source["checksum"]:
            return None,"damaged"
        old=payload['case_data']
        if not isinstance(payload["rows"],list) or not isinstance(payload["briefings"],list):
            return None,"damaged"
        if fingerprint(old)!=payload["input"] or memory_blocked(old):
            return None,"damaged"
        if payload["scope"]!=scope or family(old)!=family(d):return None,"different_scope"
        return payload,"same" if payload["input"]==fingerprint(d) else "changed"
    except ERR+(OSError,EOFError,UnicodeError,RecursionError,gzip.zlib.error):
        return None,"damaged"


def import_v7(old_data,record,*,scope="company",goal="time",tolerance=None):
    """Translate only a V7 cache with the original input and a valid named schedule."""
    from planner.coordination import signature
    from planner.memory_ga import _intact
    d=context(old_data)
    if memory_blocked(d):raise ValueError("带临时调整、执行或外部条件的记忆不允许跨版本复用")
    if "plans" in d:
        if (record.get("snapshot")!=signature(d) or record.get("scope")!=scope or
            record.get("checksum")!=signature({k:v for k,v in record.items() if k!="checksum"})):
            raise ValueError("联合历史校验值、作用域或原始快照不匹配")
    elif not _intact(record) or record["snapshot"]!=fingerprint(d) or scope!="company":
        raise ValueError("短班历史格式、摘要或原始快照不匹配")
    s=score(d,record["rows"],record.get("briefings",[]),goal,scope)
    if not s["hours_checked"]:raise ValueError("旧班表缺少个人工时规则，不能迁移为合格现场档案")
    tol=tolerance if tolerance is not None else d.get("tolerances",{}).get(goal,d.get("tolerance",0) if goal=="time" else 0)
    return freeze(d,fingerprint(old_data),scope,goal,tol,s,s)


def freeze(data,raw_id,scope,objective,tolerance,primary,balanced):
    def fields(x):
        return {k:x[k] for k in ("rows","briefings","rank")}
    record=dict(schema=SCHEMA,scope=scope,input=fingerprint(data),raw=raw_id,case_data=data,
        objective=objective,tolerance=tolerance,**fields(primary))
    if primary is not balanced:record["balanced"]=fields(balanced)
    return dict(checksum=fingerprint(record),payload=record)


def score(d,rows,briefings,goal="time",scope="company"):
    """Recompute hard feasibility and metrics from the original, detached, normalised input."""
    if goal not in ('time','people','overtime') or scope not in ('company','unit'):raise ValueError("目标或范围无效")
    if not isinstance(rows,list) or not isinstance(briefings,list):raise ValueError("排班明细格式错误")
    if 'plans' in d:
        raw=_score(d,goal,scope,rows,briefings)
        if raw.get('constraints_verified') is False or raw.get("temporary_review") or not raw.get("verified"):
            raise ValueError("外部条件、设备或临时调入交底未核实")
        costs=raw['costs']
        out={k:raw[k] for k in ("selected","deferred","people","resume","required","eligible_deferrals","costs")}
        out.update(rank=list(raw['rank']),overtime=costs['overtime'],transfer=costs['transfer'],
             finish=raw["stop_minutes"],cost=raw["soft_score"],hours_checked=True,
             conditions={k:raw[k] for k in ('resource_review','external_review','temporary_briefings') if k in raw})
    else:
        if briefings:raise ValueError("短班入口不能自行插入集中交底")
        errors=check_schedule(d,rows)
        if errors:raise ValueError(str(errors[:3]))
        hours=bool(d.get("rules"))
        if goal=='overtime' and not hours:raise ValueError("按加班排序需要个人工时规则")
        audit=audit_rows(d,rows) if hours else {}
        if hours and (not audit["ok"] or audit["warnings"] or audit["errors"]):
            raise ValueError(str(audit["errors"][:2]+audit["warnings"][:2]))
        m=metrics(d,rows)
        required=sorted(inspect_plan(d)['required'])
        parents={o["id"]:[link["order"] for link in o.get('requires',[])] for o in d["orders"]}
        protected=_reach(set(required)|{o['id'] for o in d['orders'] if o['priority']!='P2'},parents)
        cost=m["cost"]
        ot=audit["totals"]["overtime"] if hours else None
        value=dict(time=m['resume'],people=m['people'],overtime=ot)[goal]
        out=dict(rank=[-m['p1'],-m['p2'],value,cost],overtime=ot,
            transfer=audit["totals"]["transfer"] if hours else None,
            eligible_deferrals=sorted(set(parents)-protected),required=required,finish=m["resume"],
            hours_checked=hours,**m)
    if set(out['required'])-set(out['selected']):raise ValueError("必做前置闭包不完整")
    out.update(count=len(out['selected']),p1=-out["rank"][0],p2=-out["rank"][1],rows=rows,
        briefings=briefings,suggest_defer=sorted(set(out["eligible_deferrals"])&set(out["deferred"])))
    return out


def choose(pool,tolerance):
    """Stay on the same priority levels. Only then relax the chosen objective."""
    primary=min(pool,key=lambda x:x["rank"])
    best=primary["rank"]
    allowed=[q for q in pool if q['rank'][:2]==best[:2] and q["rank"][2]<=best[2]+tolerance]
    return primary,min(allowed,key=lambda q:(q['cost'],q['rank'][2],q['people'],q['finish']))


def compatible_short(d):
    return (needs_joint(d) or d.get("pre_completed") or d.get("required_remaining") or
        any(o.get("pre_completed") or any(s.get("pre_completed") for s in o["steps"]) for o in d["orders"]))


def run_compatible(data,goal,seconds,patches,decisions,fixed):
    """Use the V7 audited model for features outside the short decoder."""
    if not fixed and goal!='time':raise ValueError("此类单机组专用场景须用固定清单比较加班或人数，或改用联合计划")
    r=trial(copy.deepcopy(data),patches,seconds=seconds,mode=goal if fixed else "select",decisions=decisions)
    return dict(route="v7_special",status=r['code'],verified=r["model_verified"],business_verified=r['business_verified'],
                legacy=r,automatic_release=False,history="policy",memory=None)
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
              route="hybrid",optimality_proven=False,trace=[],rejected=0,late=0)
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
                return {**info,**r,"elapsed":now()-started}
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
    t_init=now()-started
    if not reuse and now()<until:
        try:
            if joint:
                from joint_hybrid import run
                stats=run(copy.deepcopy(d),seed,until,emit,rec,goal,scope)
            else:
                from short_hybrid import run
                stats=run(copy.deepcopy(d),seed,until,emit,rec,goal)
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
