"""Pre-solve portfolio rules. No case ID, score file, sample seed or elapsed outcome is a feature."""
import v81base
import joint_hybrid as jh
import short_hybrid as sh
from planner.replan import _match_history,_components
from planner.coordination import signature
from planner.intake import _reach
from hybrid import ERR,memory_blocked,fingerprint

# Explicit engineering thresholds. No training or automatic live deployment.
DEFAULTS=dict(short_max=40,compact_max=50,large_min=200,short_change=.05,joint_change=.10,
              capacity_min_seconds=2.,max_ticks=64,max_steps=9000)


def _limits(d):
    """A different working envelope must not be treated as a small order edit."""
    keys=('rules','tick','min_segment','allow_night','strict_overtime','overtime',
          'window','delivery','restart','begin','start_minute','briefing_strategy',
          'events','resources','resource_mode','category','type','plant','unit',
          'calendar','equipment','transfer','transfers','night','shifts')
    def one(p):
        return fingerprint({k:p[k] for k in keys if k in p})
    return one(d),sorted(one(p) for p in d.get('plans',[]))


def _conflicts(d):
    pairs=set()
    ids={}
    for p in d.get('plans',[d]):
        key=tuple(p.get(k) for k in ('plant','unit','type','category'))
        names={o['id']:key+(o['standard'],) for o in p['orders']}
        for oid,name in names.items():
            ids.setdefault(name,set()).add(oid)
        pairs.update(frozenset((names[a],names[b])) for a,b in p.get('mutex',[]))
    return pairs,ids


def impact(d,rec):
    old=rec["case_data"]
    before,_=_conflicts(old)
    current_edges,mapping=_conflicts(d)
    touched={oid for edge in before^current_edges for name in edge for oid in mapping.get(name,())}
    if 'plans' in d:
        stub=dict(plans=old['plans'],rows=rec['rows'],briefings=rec['briefings'])
        stub["checksum"]=signature(stub)
        matched,rows,_=_match_history(d,stub)
        ids={o['id'] for p in d['plans'] for o in p['orders']}
        changed=touched|(ids-set(matched.values()))
        a,b=jh._worker_facts(old),jh._worker_facts(d)
        moves={k for k in a if a[k]!=b.get(k)}
        changed.update(r['order'] for r in rows if any(moves.intersection(ws) for ws in r['crew'].values()))
        affected=_reach(changed,_components(d))
    else:
        a,b=sh._signatures(old),sh._signatures(d)
        equal={k for k in b if a.get(k)==b[k]}
        current={o['standard']:o['id'] for o in d['orders']}
        short_map={o["id"]:current[o["standard"]] for o in old["orders"] if o["standard"] in equal}
        ids=set(current.values())
        changed=touched|(ids-set(short_map.values()))
        prev={w['id']:w for w in old['workers']}
        curr={w['id']:w for w in d['workers']}
        moves={k for k in prev if prev[k]!=curr.get(k)}
        changed.update(short_map[r['order']] for r in rec['rows'] if r['order'] in short_map
                       and any(moves.intersection(ws) for ws in r['crew'].values()))
        affected=_reach(changed,_components(dict(plans=[d])))
    return dict(changed_workers=len(moves),direct=len(changed),affected=len(affected),
                fraction=len(affected)/max(1,len(ids)))


def decide(d,goal,scope,budget,rec,state):
    """Choose once from input properties. A conditional repair still has to pass the full verifier."""
    joint="plans" in d
    plans=d.get("plans",[d])
    n=sum(len(p["orders"]) for p in plans)
    steps=sum(len(o['steps']) for p in plans for o in p["orders"])
    key=any(p.get("key_unit") for p in plans)
    special=memory_blocked(d) or joint and jh._special(d)
    route="joint" if joint else "short"
    reason="沿用常规混合搜索"
    if special:reason="临时条件、锁定、交底或外部约束走完整业务逻辑"
    elif goal!="time" or scope!="company":reason="保留人数、加班或单位自排的原目标"
    elif joint:
        if d.get("briefing_strategy")!="release":
            reason="沿用输入指定的交底方式"
        elif key and len(plans)>1 and n<DEFAULTS['large_min'] and budget>=1.5:
            route,reason="focus","重点机组有资源竞争，优先补齐整单和必要前置"
        elif len(plans)>1 and n<=DEFAULTS['compact_max'] and budget>=.5:
            route,reason="compact","小型联合，比较本单位与公司派工，再对关联工序统一调时"
        elif len(plans)>1 and n>=DEFAULTS['large_min'] and budget>=.08*n and not key:
            route,reason="wide","多机组大清单，先用独立初排寻找全选机会，再固定范围精修收尾"
    elif (DEFAULTS['short_max']<n and steps<=DEFAULTS['max_steps']
          and 0<d['window']//d['tick']<=DEFAULTS['max_ticks']
          and budget>=DEFAULTS['capacity_min_seconds'] and d.get("rules")):
        route,reason="pack","短班有工时规则，先按工种等级排时段，再匹配实名人员"
    result=dict(route=route,reason=reason,plans=len(plans),orders=n,steps=steps,key_plan=key,
                memory="cold",memory_reason="没有可用档案，重新排程",archive=state)
    if not rec:
        if state not in ('cold','same'):
            result['memory_reason']={"damaged":"校验失败","policy":"特殊状态不允许复用",
                 "different_scope":"范围不符","rejected":"原案复核失败","disabled":"调用方指定重算"}.get(state,"未通过档案检查")
        return result
    if special or memory_blocked(rec['case_data']):
        result.update(memory_reason="当前或来源是特殊状态")
        return result
    if state=='replayed':
        result.update(memory="incumbent",memory_reason="原班表通过复核，按要求继续改善")
        return result
    old=rec['case_data']
    if _limits(d)!=_limits(old):
        result.update(memory_reason="停机边界、工时规则、外部占用或夜间授权改变")
        return result
    try:
        delta=impact(d,rec)
    except ERR:
        result.update(memory_reason="无法可靠建立关联")
        return result
    threshold=DEFAULTS['joint_change' if joint else 'short_change']
    result.update(delta,limit=threshold)
    if delta['fraction']>threshold:
        result.update(memory_reason="变化沿搭接、互斥或交底扩散，超过修复比例")
    elif budget<max(.25,.0015*n):
        result.update(memory_reason="剩余预算不足以同时修复和重新校验")
    elif route in ('focus','compact','wide','pack'):
        result.update(memory="probe",memory_reason="影响范围小，限时修补后保留独立新排机会")
    else:
        result.update(memory="local",memory_reason="影响范围小，使用原混合引擎局部修复并全表核验")
    return result
