"""Reassign an immutable selected order set. Return only independently validated witnesses."""
from __future__ import annotations
from collections import Counter,defaultdict
from math import ceil
import copy,json
from time import perf_counter as clock
import base82
import adaptive
from hybrid import fingerprint,score,memory_blocked
from planner.qualification import qualified,certified,certificate_needs
from ortools.sat.python import cp_model


def people(rows):
    return {wid for row in rows for team in row['crew'].values() for wid in team}


def contract(d,choice,scope='company'):
    """Raw plans always remain intact, including priorities, omitted jobs and their IDs."""
    if memory_blocked(d):raise ValueError('已发布、锁定、外部条件或实绩，请先按专用流程核实')
    if not choice.get('rows'):raise ValueError('缺少完整施工行')
    q=score(d,choice['rows'],choice.get('briefings',[]),'time',scope)
    if not q['hours_checked']:raise ValueError('缺个人工时规则')
    for field in ('selected','required','deferred'):
        if field not in choice:continue
        given=choice[field]
        if isinstance(given,int):
            if given!=len(q[field]):raise ValueError('数量不一致 '+field)
        elif set(given)!=set(q[field]):raise ValueError('清单不一致 '+field)
    if 'resume' in choice and q['resume']!=choice['resume']:raise ValueError('基准复机时间不一致')
    if 'hours_checked' in choice and not choice['hours_checked']:raise ValueError('原方案未核工时')
    return q


def checked(d,original,rows,*,talks=None,scope='company'):
    z=score(d,rows,talks or [],'time',scope)
    for field in ('selected','required','deferred'):
        if set(z[field])!=set(original[field]):raise ValueError('不可比，清单变化 '+field)
    if not z['hours_checked']:raise ValueError('不可比，工时未经核验')
    if 'plans' in d:
        if any(v>original['resume'][k] for k,v in z['resume'].items()):raise ValueError('机组复机延迟')
    elif z['resume']>original['resume']:raise ValueError('复机延迟')
    return z


def roles(s):
    if s.get('kind')=='wait':return
    for trade,n in s.get('crew',{}).items():
        limit,m=s.get('grades',{}).get(trade,(0,0))
        for j in range(n):yield trade,limit if j<m else 0


def availability(w,a,b):
    until=a
    for x,y in sorted(w.get('available',[(a,b)])):
        if x<=until:until=max(y,until)
    return (until>=b and not any(a<y and b>x for k in ('busy','unavailable')
                                       for x,y in w.get(k,[])))


def profiles(d,allowed=None):
    """An assignment class comprises only identical hard qualifications and calendars."""
    fields=('trades','validity','certificates','available','unavailable','busy','normal','shifts',
            'overtime','rules','rest','events','calendar_origin')
    groups=defaultdict(list)
    for w in d['workers']:
        if not w.get('reserve') and (allowed is None or w['id'] in allowed):
            groups[fingerprint({k:w.get(k) for k in fields})].append(w)
    return list(groups.values())


def fixed(d,base,rows,until,seed,allowed=None):
    """One variable per eligibility class and interval, followed by interval colouring."""
    start=clock()
    groups=profiles(d,allowed)
    if not groups or len(groups)>256:return None,dict(status='unsupported_profiles')
    lookup={o['id']:o for o in d['orders']}
    step={(o['id'],s['id']):s for o in d['orders'] for s in o['steps']}
    old=people(base['rows'])
    piles=defaultdict(list)
    cache={}
    for i,r in enumerate(rows):
        a,b=r['begin'],r['finish']
        s=step[r['order'],r['step']]
        need=certificate_needs(lookup[r['order']],s)
        for tr,level in roles(s):
            key=tr,level,a,b,tuple(need.get(tr,[]))
            if key not in cache:
                cache[key]=tuple(j for j,g in enumerate(groups)
                    if (w:=g[0])['trades'].get(tr,-1)>=level and availability(w,a,b)
                    and qualified(w,tr,a,b) and certified(w,list(key[-1]),a,b))
            if not cache[key]:return None,dict(status='missing_trade')
            piles[a,b,cache[key]].append((i,tr))
    model=cp_model.CpModel()
    active,extra=[],[]
    has=defaultdict(list)
    assigns={}
    for g in groups:
        retained=model.new_int_var(0,len(g),'')
        active.append(retained)
        new=model.new_int_var(0,len(g),'')
        model.add(new>=retained-sum(w['id'] in old for w in g))
        extra.append(new)
    for (a,b,options),demand in piles.items():
        take={}
        for g in options:
            take[g]=x=model.new_int_var(0,min(len(demand),len(groups[g])),'')
            has[g].append((a,b,x))
        model.add(sum(take.values())==len(demand))
        assigns[a,b,options]=take
    for j,terms in has.items():
        for t in sorted({a for a,b,x in terms}):
            model.add(sum(x for a,b,x in terms if a<=t<b)<=active[j])
    basefactor=sum(len(g) for g in groups)+1
    model.minimize(basefactor*sum(active)+sum(extra))
    if clock()>=until:return None,dict(status='deadline')
    solver=cp_model.CpSolver()
    solver.parameters.num_search_workers=1
    solver.parameters.random_seed=seed
    solver.parameters.max_time_in_seconds=until-clock()
    status=solver.solve(model)
    stats=dict(status=solver.status_name(status),groups=len(groups),seconds=clock()-start)
    if status not in (cp_model.OPTIMAL,cp_model.FEASIBLE):return None,stats
    stats['target']=sum(solver.value(x) for x in active)
    stats['model_lower']=int(solver.best_objective_bound+.00001)//basefactor
    crews=[sorted(g,key=lambda w:(w['id'] not in old,w['id']))[:solver.value(n)] for g,n in zip(groups,active)]
    out=[dict(r,crew={}) for r in rows]
    last=defaultdict(lambda:-10**12)
    for key in sorted(piles):
        a,b,options=key
        avail=[w for j,num in assigns[key].items() for w in
               [w for w in crews[j] if last[w['id']]<=a][:solver.value(num)]]
        if len(avail)!=len(piles[key]):raise ValueError("区间着色失败")
        for i,tr in piles[key]:
            r=rows[i]
            prior=r.get('crew',{}).get(tr,[])
            std=lookup[r['order']]['standard']
            w=min(avail,key=lambda w:(w['id'] not in prior,w.get('main')!=tr,
                                    std not in w.get('history',[]),last[w['id']],w['id']))
            avail.remove(w)
            last[w['id']]=b
            out[i]['crew'].setdefault(tr,[]).append(w['id'])
    try:z=checked(d,base,out)
    except (ValueError,KeyError,TypeError) as e:
        return None,dict(stats,rejected=str(e)[:280])
    return z,stats


def pack(d,base,goal,lb,proof,roster,stats,remaining=None):
    ids=people(goal['rows'])
    old=people(base['rows'])
    if not ids<=roster or not old<=roster:raise ValueError("核实名册与班表不一致")
    if lb>len(ids):raise ValueError('下界与可行见证矛盾')
    return dict(retained=len(ids),release=len(roster-ids),original_unused=len(roster-old),
        removed=len(old-ids),added=len(ids-old),net_new=len(old)-len(ids),people_lb=lb,
        release_ceiling=len(roster)-lb,proven=bool(proof and lb==len(ids)),
        retained_ids=sorted(ids),release_ids=sorted(roster-ids),original_unused_ids=sorted(roster-old),
        removed_ids=sorted(old-ids),added_ids=sorted(ids-old),main=dict(Counter(w['main'] if 'main' in w else '未维护'
             for w in d['workers'] if w['id'] in roster-ids)),
        result=goal,stats=stats,verified=True)


def analyze(data,choice,*,seconds=25,seed=113,scope='company',retime=True,allocated=None):
    if not 0<seconds<=86400:raise ValueError('需要有效秒限')
    if not data.get('rules'):raise ValueError('人员工时未核')
    if not data.get('plans') and (data.get('resources') or data.get('resource_mode','off')!='off'
            or any(s.get('resource_needs') for o in data.get('orders',[]) for s in o.get('steps',[]))):
        raise ValueError('短班不能绕过设备要求，请通过联合入口复核')
    if 'plans' in data:
        import joint_release82
        return joint_release82.analyze(data,choice,seconds=seconds,seed=seed,scope=scope,allocated=allocated)
    start=clock()
    stamp=fingerprint([data,choice])
    d=adaptive.context(data)
    base=contract(d,choice,scope)
    if adaptive.compatible_short(data):
        return dict(status='unsupported',reason='联合计划、交底、锁定、拆段或特殊业务请使用原业务入口，未认定可释放人数')
    if any(w.get('simulated') for w in d['workers']):raise ValueError('模拟增援不可混入实名释放')
    roster={w['id'] for w in d['workers'] if not w.get('reserve') and
            any(b>d['delivery'] and a<base['resume']-d['restart'] for a,b in w.get('available',[]))}
    if allocated is not None:
        if not set(allocated)<=roster:raise ValueError("指定投入超出本次名册")
        roster=set(allocated)
    if not people(base['rows'])<=roster:raise ValueError('已派工人员不在投入名册')
    cap=start+seconds
    z,detail=fixed(d,base,base['rows'],cap,seed,roster)
    if z is None or z['people']>base['people']:z=base
    peak=max(sum(sum(len(ws) for ws in r['crew'].values()) for r in base['rows'] if r['begin']<=t<r['finish'])
              for t in {r['begin'] for r in base['rows']})
    locked=pack(d,base,z,max(peak,detail.get('model_lower',0)),True,roster,detail)
    out=dict(status='verified',orders=len(base['selected']),ids=sorted(base['selected']),input=stamp,seed=seed,
        budget=seconds,roster=len(roster),baseline_used=base['people'],resume=base['resume'],fixed=locked,
        note='释放只针对本批次，不代表其他班组可立即借用。外部占用、转场、休息与调入资格需另核。')
    if retime:
        import timing82
        cand,lb,log=timing82.search(d,base,z,cap,seed,roster)
        out['retimed']=pack(d,base,cand,lb,True,roster,log)
    # Verify once more on the actual retained staff. Nobody slated for
    # release can silently supply a required role in this reduced copy.
    for label in ('fixed','retimed'):
        if label not in out:continue
        entry=out[label]
        keep=set(entry['retained_ids'])
        small=dict(data,workers=[w for w in data['workers'] if w['id'] in keep])
        recheck=checked(adaptive.context(small),base,entry['result']['rows'])
        if people(recheck['rows'])!=keep or entry['release']+entry['retained']!=len(roster):
            raise ValueError('复验名单与实际工作不符')
        entry['reduced_verified']=True
        entry['reduced_sha']=fingerprint(small)
    out['outside_ids']=sorted({w['id'] for w in d['workers']}-roster)
    if stamp!=fingerprint([data,choice]):raise ValueError('排程源数据变化')
    out['seconds']=clock()-start
    return out
