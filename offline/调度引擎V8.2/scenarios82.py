"""V8.2 opt-in analysis of additional resource pools / qualified workers.

No external writes. A fixed optimization uses a copy of the *selected* scope.
Every comparison witness is independently assessed with original priorities and
all other orders still present in the validator. The daily proof at the end is
deliberately separate from the general minute-scale scheduler.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from math import ceil, isfinite
from time import perf_counter

import base82
import adaptive
from hybrid import fingerprint, ERR


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _int(n, minimum=1):
    return type(n) is int and n >= minimum


def _plans(d):
    return d.get('plans', [d])


def _orders(d):
    return {o['id']:o for p in _plans(d) for o in p['orders']}


def _peak(rows):
    delta = Counter()
    for r in rows:
        n = sum(map(len, r['crew'].values()))
        delta[r['begin']] += n
        delta[r['finish']] -= n
    high = running = 0
    for _, n in sorted(delta.items()):
        running += n
        high = max(high, running)
    return high


def _measure(d, choice, scope, wanted):
    """Always replay on the complete plan, including the deferred alternatives."""
    _check(choice and isinstance(choice.get('rows'),list), '缺实名工序班表')
    _check(d.get('rules'), '缺人员工时规则')
    _check(len(wanted) == len(set(wanted)) and wanted, '比较清单为空或重复')
    if 'selected' in choice:
        _check(sorted(choice['selected']) == sorted(wanted), '申报的选单与基准不符')
    ctx = adaptive.context(d)
    q = adaptive.score(ctx, choice['rows'], choice.get('briefings',[]), 'time', scope)
    _check(q['hours_checked'], '人员工时未核')
    _check(sorted(q['selected']) == sorted(wanted), '单号发生变化，不可比')
    _check(set(wanted) == {r['order'] for r in q['rows']}, '同单工序不全')
    orders = _orders(ctx)
    needed = {e['order'] for oid in wanted for e in orders[oid].get('requires',[])}
    _check(needed <= set(wanted), '比较清单缺少前置')
    if 'plans' in ctx:
        span = max(q['resume'].values()) - min(p['begin'] for p in ctx['plans'])
    else:
        span = q['finish']
    return dict(selected=sorted(wanted), finish=q['finish'], span=span, resume=q['resume'],
                overtime=q['overtime'], transfer=q['transfer'], available=len(ctx['workers']),
                used=q['people'], peak=_peak(q['rows']), rows=deepcopy(q['rows']),
                briefings=deepcopy(q['briefings']), conditions=q.get('conditions',{}),
                verified=True)


def _project(d, wanted):
    # Never discard a plan boundary, prior assignment, safety condition or a
    # constraint between selected jobs. Excluded jobs remain in _measure.
    sub = deepcopy(d)
    for p in _plans(sub):
        p['orders'] = [o for o in p['orders'] if o['id'] in wanted]
        _check(p['orders'], '存在未入选任何委托单的机组，不能安全切分')
        if 'mutex' in p:
            p['mutex'] = [pair for pair in p['mutex'] if set(pair) <= set(wanted)]
    return sub


def _bound(sub):
    """Necessary load lower bounds for one plan. All inventory is optimistically available."""
    if len(_plans(sub)) != 1:
        return None
    p = _plans(adaptive.planned_reserves(sub))[0]
    if p.get('delivery_in_standard') or p.get('restart_in_standard'):
        return None
    if any(o.get('pre_completed') or o.get('briefing') or o.get('has_briefing')
           or any(s.get('pre_completed') or s.get('kind')=='briefing' for s in o['steps'])
           for o in p['orders']):
        return None
    by_id = {r['id']:r['pool'] for r in sub.get('resources',[])}
    cap = Counter(by_id.values())
    ledger = defaultdict(list)
    longest = 0
    for order in p['orders']:
        for step in order['steps']:
            m = step['minutes']
            longest = max(longest, m)
            if sub.get('resource_mode') != 'joint':
                continue
            for r in step.get('resource_needs',[]):
                pool = r.get('pool') or by_id[r['resource']]
                ledger[pool].append(dict(order=order['id'],step=step['id'],
                                         minutes=m,count=r.get('count',1)))
    pools = {}
    for key, jobs in ledger.items():
        _check(cap[key] > 0, '缺资源池 '+str(key))
        load = sum(x['minutes']*x['count'] for x in jobs)
        pools[key] = dict(units=cap[key], load=load, minutes=ceil(load/cap[key]), jobs=jobs)
    raw = max([longest, *(x['minutes'] for x in pools.values())])
    lower = raw + p['delivery'] + p['restart']
    return dict(minutes=lower, longest_step=longest, pools=pools,
                hard_window=p['window'], minimum_shortfall=max(0,lower-p['window']))


def _trade_bound(sub, target):
    """Optimistic, single-unit grade capacity. Do not sum across people with multiple roles."""
    if len(_plans(sub))!=1:
        return None
    p = _plans(adaptive.planned_reserves(sub))[0]
    if p.get('delivery_in_standard') or p.get('restart_in_standard'):
        return None
    authorized = min(p['window'],target) if target else p['window']
    net = max(0,authorized-p['delivery']-p['restart'])
    required = Counter()
    simultaneous = Counter()
    for o in p['orders']:
        for step in o['steps']:
            if step.get('kind')=='briefing':
                continue
            for trade,count in step.get('crew',{}).items():
                level,n = step.get('grades',{}).get(trade,(0,0))
                for threshold,k in [(0,count)]+([(level,n)] if level and n else []):
                    required[trade,threshold] += k*step['minutes']
                    simultaneous[trade,threshold] = max(simultaneous[trade,threshold],k)
    loads = []
    for (trade,level),minutes in sorted(required.items()):
        pool = sum(w['trades'].get(trade,-1)>=level for w in sub['workers'])
        lower = max(ceil(minutes/net),simultaneous[trade,level]) if net else None
        loads.append(dict(trade=trade,grade=level,person_minutes=minutes,optimistic_workers=pool,
                          minimum_additional=max(0,lower-pool) if lower is not None else None))
    return dict(window=authorized,net=net,roles=loads,
                impossible=bool(required and not net) or any(x['minimum_additional'] for x in loads),
                note='工种及等级的独立必要条件，分钟供给乐观放满。多证、等级重叠不可相加，未证缺口不表示齐备')


def _attempt(d, wanted, seed, seconds, scope, target=None):
    sub = _project(d, wanted)
    record = dict(seed=seed, seconds=seconds, input_sha=fingerprint(d), status='unverified',
                  bound=_bound(sub), staffing_bound=_trade_bound(sub,target), measured=None, saved_minutes=None)
    try:
        answer = adaptive.solve(sub, fixed=True, objective='time', scope=scope, seconds=seconds,
                                seed=seed, history=None, keep_memory=False)
        record.update(elapsed=answer['elapsed'], engine_status=answer['status'])
        if (not answer.get('business_verified') or not answer.get('primary')
                or answer.get('solver_error') or answer['status']!='feasible'):
            record.update(reason=answer.get('solver_error') or answer.get('reason') or '未验得同单全量班表')
            return record
        measured = _measure(d, answer['primary'], scope, wanted)
        low = record['bound']
        _check(not low or measured['finish'] >= low['minutes'], '见证班表低于理论下界，请复核')
        record.update(measured=measured, status='verified',
                      proved=bool(low and low['minutes']==measured['finish']))
    except ERR as exc:
        record.update(reason=str(exc)[:800])
    return record


def _extras(d, extra, key):
    _check(isinstance(extra,list) and extra,'增量必须是非空列表')
    expanded = deepcopy(d)
    if key=='resources':
        _check('plans' in d and d.get('resource_mode')=='joint','作业面及设备须在联合容量模型中试算')
        pools = {r['pool'] for r in d[key]}
        _check(all(r['pool'] in pools for r in extra),'新增设备无原资源池')
    else:
        for w in extra:
            _check(w.get('trades') and not w.get('reserve') and not w.get('simulated'),
                   '增员须提供合格、可选的非保驾人员。单工种虚拟缺口使用专用入口')
            _check(('normal' in w or 'shifts' in w) and 'available' in w,
                   '增员须明确正常班和可用时段')
            _check(not w.get('busy'), '新增人员外部占用须先入账，不可只写 busy')
    expanded[key].extend(deepcopy(extra))
    ids = [r['id'] for r in expanded[key]]
    _check(len(ids)==len(set(ids)), '增量与在册标识重复')
    return expanded


def _keep(trial, old, measured, scope, wanted):
    previous = _measure(trial, old, scope, wanted)
    if measured is None:
        return previous,'unverified_replay_only'
    if measured['finish'] > previous['finish']:
        return previous,'search_fluctuation'
    if measured['finish'] == previous['finish'] and measured['overtime'] > previous['overtime']:
        return previous,'less_overtime'
    return measured,'measured'


def _sections(data, choice, opt):
    _check(not set(opt)-{'synthetic','confirmed_by','source','resource_cases','staff_tiers',
                         'seed','seeds','seconds','scope','target_minutes'}, '参数不在试算白名单')
    _check(opt.get('synthetic') is True or all(isinstance(opt.get(k),str) and opt[k].strip()
                for k in ('confirmed_by','source')), '真实条件须注明确认人和依据')
    _check(type(opt.get('synthetic',False)) is bool,'合成场景标记须是布尔值')
    _check(not ('seeds' in opt and 'seed' in opt),'seed 与 seeds 不可同时指定')
    seeds = opt.get('seeds',[opt['seed']] if 'seed' in opt else [113,227,409])
    _check(isinstance(seeds,list) and seeds and all(_int(s,0) for s in seeds),'无效的随机种子')
    seconds = opt.get('seconds',10)
    _check(type(seconds) in (float,int) and isfinite(seconds) and seconds>0,'须明确正的单次预算')
    target = opt.get('target_minutes')
    _check(target is None or _int(target),'工期目标须为正整数分钟')
    scope = opt.get('scope','company')
    _check(scope in ('company','unit') and ('plans' in data or scope=='company'), '调度范围不符')
    jobs = _orders(data)
    _check(len(jobs)==sum(len(p['orders']) for p in _plans(data)),'委托单号重复')
    _check(len(data['workers'])==len({w['id'] for w in data['workers']}),'同一人员不得在基准池中重复')
    _check(not any(o.get('pre_completed') or any(s.get('pre_completed') for s in o['steps'])
                   for o in jobs.values()),'涉及实绩，暂不支持安全切分')
    _check(not any(x.get('actual_rows') or x.get('stage')=='executing'
                   for x in [data,*_plans(data)]),'执行期只读，不重排')
    if 'plans' not in data:
        _check(not adaptive.compatible_short(data) and not adaptive.memory_blocked(data)
               and not data.get('resources') and not data.get('events'),
               '专用短班、锁定、外部占用或设备须经完整联合模型试算')
    elif data.get('resource_mode','off')=='off':
        _check(not data.get('resources') and not any(s.get('resource_needs')
                   for o in jobs.values() for s in o['steps']), '有设备需求，未启用容量校验')
    wanted = sorted(choice.get('selected',{r['order'] for r in choice['rows']}))
    original = _measure(data,choice,scope,wanted)
    resources = opt.get('resource_cases',{})
    tiers = opt.get('staff_tiers',{})
    _check(isinstance(resources,dict) and isinstance(tiers,dict) and (resources or tiers),
           '须显式指定试算条件')
    variants = [(label,_extras(data,add,'resources')) for label,add in resources.items()]
    _check(all(isinstance(label,str) and label.strip() for label in (*resources,*tiers)),
           '试算档位须有唯一名称')
    expanded = data
    additions = []
    for label, add in tiers.items():
        expanded = _extras(expanded,add,'workers')
        additions.append((label,expanded))
    result = dict(status='verified', synthetic=opt.get('synthetic') is True, target_minutes=target,
                  metric='stop_minutes_sum', selected=wanted,
                  priority={k:jobs[k]['priority'] for k in wanted}, scope=scope,
                  original=original, baseline=[], resources=[], staff=[], recommendations=[],
                  staff_order=list(tiers),
                  history='off', device_check=data.get('resource_mode','off'),
                  assumption='试算新增人员可选。真实借调、到场和调出单位影响另核')
    for seed in seeds:
        trial = _attempt(data,wanted,seed,seconds,scope,target)
        baseline,why = _keep(data,original,trial['measured'],scope,wanted)
        trial.update(effective=baseline,selection=why)
        result['baseline'].append(trial)
        best = [dict(label='基准',available=baseline['available'],finish=baseline['finish'])]
        previous = baseline
        prev_tested = bool(trial['measured'])
        for key, batch in [('resources',variants),('staff',additions)]:
            for label, variant in batch:
                record = _attempt(variant,wanted,seed,seconds,scope,target)
                prior = previous if key=='staff' else baseline
                actual,reason = _keep(variant,prior,record['measured'],scope,wanted)
                record.update(label=label, effective=actual, selection=reason)
                if trial['measured'] and record['measured']:
                    record['saved_minutes'] = baseline['finish']-actual['finish']
                    record['raw_difference'] = trial['measured']['finish']-record['measured']['finish']
                    record['span_difference'] = baseline['span']-actual['span']
                else:
                    result['status']='partial'
                if key=='staff':
                    n = actual['available'] - prior['available']
                    feasible = None if target is None else actual['finish']<=target
                    low = record['bound']
                    gaps = record['staffing_bound']
                    record.update(added=n, marginal_minutes_per_person=None,
                                  target_status=('achieved' if feasible else 'not_applicable' if target is None
                                           else 'impossible' if (low and low['minutes']>target
                                                          or gaps and gaps['impossible']) else 'unverified'))
                    if prev_tested and record['measured'] and trial['measured']:
                        record['marginal_minutes_per_person'] = (prior['finish']-actual['finish'])/n
                    previous,prev_tested = actual,bool(record['measured'])
                    if record['measured'] and trial['measured']:
                        best.append(dict(label=label,available=actual['available'],finish=actual['finish']))
                result[key].append(record)
        if additions:
            meets = [x for x in best if target is not None and x['finish']<=target]
            result['recommendations'].append(dict(seed=seed,matched_baseline=bool(trial['measured']),
                fastest=min(best,key=lambda x:(x['finish'],x['available'])),
                minimum_tested=min(meets,key=lambda x:x['available']) if meets else None))
    return result


def analyze(data, choice, *, options=None):
    """Read-only matched trials. The caller owns the output and any file persistence."""
    if not options:
        return dict(status='disabled',production_writes=0)
    before = [fingerprint(x) for x in (data,choice,options)]
    started = perf_counter()
    try:
        report = _sections(deepcopy(data),deepcopy(choice),deepcopy(options))
    except ERR as exc:
        report = dict(status='not_comparable',reason=str(exc)[:800],saved_minutes=None)
    after = [fingerprint(x) for x in (data,choice,options)]
    _check(before==after,'试算输入发生变化')
    report.update(options=deepcopy(options),source_sha=before,final_sha=after,seconds_used=perf_counter()-started,
                  production_writes=0,simulation_only=True,automatic_release=False)
    return report

# This model is exact only for a single independent, whole-day operation per
# order. Full V8.1 trials never pass through this simplified representation.
def _calendar(case, workers):
    _check(set(case) <= {'orders','trade','grade','crew','faces','horizon','day_minutes',
                         'setup_days'},'整日证明只支持同质、独立的单工序工作')
    ids = case['orders']
    _check(isinstance(ids,list) and ids and all(isinstance(i,str) and i for i in ids)
           and len(set(ids))==len(ids),'整日委托单号缺失或重复')
    for k in ('faces','crew','grade','horizon'):
        _check(_int(case[k]), '数量或工作日范围错误 '+k)
    _check(_int(case.get('day_minutes',480)) and _int(case.get('setup_days',0),0),
           '班长和准备天数必须合法')
    _check(isinstance(case['trade'],str) and case['trade'],'岗位名称缺失')
    lookup={}
    for w in workers:
        _check(set(w)<={'id','trades','from_day','through_day','off_days'},'整日人员字段超出证明范围')
        _check(isinstance(w['id'],str) and w['id'] and w['id'] not in lookup, '人员编号缺失或重复')
        _check(isinstance(w['trades'],dict) and all(_int(z,0) for z in w['trades'].values()),'资格未核')
        _check(_int(w.get('from_day',1)) and _int(w.get('through_day',1))
               and all(_int(day) for day in w.get('off_days',[])),'资格和班次日历错误')
        lookup[w['id']]=w
    return lookup


def _eligible(case,worker,day):
    return (day>case.get('setup_days',0) and
            worker['trades'].get(case['trade'],0)>=case['grade'] and
            worker.get('from_day',1)<=day<=worker.get('through_day',case['horizon']) and
            day not in worker.get('off_days',[]))


def verify_days(case, workers, rows):
    """Check exact coverage, turnout, skills, calendar, faces and personal overlaps."""
    available = _calendar(case,workers)
    assigned, occupied, positions = set(), set(), set()
    use = Counter()
    _check(isinstance(rows,list),'整日方案须有施工行')
    for r in rows:
        day,job,crew,face = r['day'],r['order'],r['crew'],r['face']
        _check(_int(day) and day<=case['horizon'] and _int(face) and face<=case['faces'],'越过日历或作业面')
        _check(job not in assigned and (day,face) not in positions,'重复委托或作业面')
        _check(isinstance(crew,list) and len(crew)==case['crew'],'班组人数错误')
        assigned.add(job)
        positions.add((day,face))
        for wid in crew:
            _check(wid in available and _eligible(case,available[wid],day),f'{wid} 第 {day} 天资格或可用性不符')
            _check((day,wid) not in occupied,'同人同日重复派工')
            occupied.add((day,wid))
            use[day]+=1
    _check(assigned==set(case['orders']),'方案的委托单清单与基准不一致')
    return dict(days=max(use),used=len({w for _,w in occupied}),peak=max(use.values()),
                person_minutes=sum(use.values())*case.get('day_minutes',480),
                overtime=0,verified=True,rows=deepcopy(rows))


def _window_gap(case, counts, target_days):
    """Least added workers available on every work day, assuming independently eligible faces."""
    if target_days>case['horizon']:
        return dict(status='unverified', reason='目标超出给定日历')
    n,faces,crew = len(case['orders']),case['faces'],case['crew']
    start = case.get('setup_days',0)
    days=counts[start:target_days]

    def capacity(extras):
        return sum(min(faces,(m+extras)//crew) for m in days)

    result = dict(target_days=target_days,trade=case['trade'],grade=case['grade'],
                  capacity=capacity(0),uncovered=max(0,n-capacity(0)),extra=None)
    if len(days)*faces<n:
        return dict(result,status='face_limit',reason='作业面或可施工天数限制，单纯增员不足')
    lo,hi=0,faces*crew
    while lo<hi:
        k=(lo+hi)//2
        if capacity(k)>=n:
            hi=k
        else:
            lo=k+1
    return dict(result,status='achieved' if lo==0 else 'trade_gap',extra=lo)


def _day_plan(case,workers,target_days):
    look=_calendar(case,workers)
    n,crew,faces=len(case['orders']),case['crew'],case['faces']
    assignments,counts=[],[]
    lower=None
    cumulative=0
    for day in range(1,case['horizon']+1):
        roster=[k for k,w in look.items() if _eligible(case,w,day)]
        counts.append(len(roster))
        slots=min(faces,len(roster)//crew)
        cumulative+=slots
        if cumulative>=n and lower is None:
            lower=day
        for i in range(min(slots,n-len(assignments))):
            assignments.append(dict(order=case['orders'][len(assignments)],day=day,
                                    crew=roster[i*crew:(i+1)*crew],face=i+1))
    gap=_window_gap(case,counts,target_days)
    if lower is None:
        return None,gap,None
    plan=verify_days(case,workers,assignments)
    _check(plan['days']==lower,'整日见证未达到容量下界')
    return lower,gap,plan


def day_curve(case, workers_by_tier, target_days, *, proposals=None):
    """Whole rosters per tier. Optional measured proposals demonstrate anytime-search replay."""
    _check(_int(target_days),'目标工作日数错误')
    _check(isinstance(workers_by_tier,list) and workers_by_tier,'至少提供一档人员')
    if proposals is not None:
        _check(len(proposals)==len(workers_by_tier),'实测方案与档位数不符')
    trials=[]
    last=None
    prior_map=None
    for idx, roster in enumerate(workers_by_tier):
        look=_calendar(case,roster)
        if prior_map is not None:
            _check(all(look.get(k)==w for k,w in prior_map.items()) and len(look)>len(prior_map),
                   '上一档人员失效或条件改变，不能自动沿用')
        bound,gap,exact=_day_plan(case,roster,target_days)
        raw=exact
        if proposals is not None and proposals[idx] is not None:
            raw=verify_days(case,roster,proposals[idx])
        current=raw
        replayed=False
        marginal=None
        if last and raw:
            prior=verify_days(case,roster,last['rows'])
            if prior['days']<raw['days']:
                current,replayed=prior,True
            marginal=(last['days']-current['days'])/(len(look)-len(prior_map))
        trials.append(dict(available=len(look),workers=deepcopy(roster),lower_days=bound,
                           status='verified' if current else 'horizon_exceeded',
                           fixed_window=gap,measured=raw,effective=current,
                           optimal=bool(current and current['days']==bound),
                           search_fluctuation=replayed,marginal_days_per_person=marginal))
        last,prior_map=current,look
    witnessed=[(r['effective']['days'],r['available']) for r in trials if r['effective']]
    meets=[n for t,n in witnessed if t<=target_days]
    return dict(case=deepcopy(case),tiers=trials,target_days=target_days,scope='independent_whole_days',
                fastest_days=min((t for t,_ in witnessed),default=None),
                minimum_tested=min(meets,default=None),production_writes=0,simulation_only=True)


def _fixture(resource_count=1):
    pools=['作业面','行车'][:resource_count]
    plan=dict(plan='P1',unit='U1',plant='合成厂',begin=480,window=480,delivery=0,restart=0,orders=[])
    workers=[]
    for k,n,trade in [('A',240,'钳工'),('B',210,'焊工')]:
        plan['orders'].append(dict(id=k,standard='S'+k,equipment='E'+k,priority='P0',
            steps=[dict(id='1',start=1,end=2,minutes=n,crew={trade:1},
                        resource_needs=[dict(pool=p) for p in pools])]))
        workers.append(dict(id='W'+k,main=trade,trades={trade:2},normal=[[480,960]],available=[[480,960]]))
    return dict(plans=[plan],tick=30,min_segment=30,workers=workers,resource_mode='joint',
                resources=[dict(id=p+'-1',pool=p,units=['U1'],available=[[480,960]]) for p in pools],
                rules=dict(max_work=480,rest=480,rolling=480,transfer=[10,20,30],night=[]))


def _workers(n,trade='钳工'):
    return [dict(id=f'模拟-{k:02d}',trades={trade:2}) for k in range(1,n+1)]


def _daily(n,trade,crew,faces):
    return dict(orders=[f'合成-{k:03d}' for k in range(n)],crew=crew,trade=trade,grade=2,
                faces=faces,horizon=100,day_minutes=480)


def _trial_example(pools):
    d=_fixture(pools)
    w=adaptive.solve(d,fixed=True,seconds=2,seed=113,keep_memory=False)
    _check(w['business_verified'],'合成基准缺合格班表')
    options={x['pool']:[dict(x,id=x['pool']+'-2')] for x in d['resources']}
    if len(options)>1:
        options['组合']=[x for group in options.values() for x in group]
    sealed={k:w['primary'][k] for k in ('rows','briefings','selected')}
    result=analyze(d,sealed,options=dict(resource_cases=options,synthetic=True,seconds=2))
    _check(result['status']=='verified','未验证全部合成设备档')
    summary=dict(data=d,baseline=result['original'],source_sha=result['source_sha'],
                 unchanged=result['source_sha']==result['final_sha'],production_writes=result['production_writes'],
                 scenarios=options,records=[])
    for row in result['resources']:
        summary['records'].append({k:row[k] for k in
            ('label','seed','saved_minutes','bound','measured','proved')})
    if pools==1:
        narrow=deepcopy(d)
        narrow['plans'][0]['window']=420
        # With zero reserves and a single exclusive face, this is a capacity proof.
        short=_attempt(narrow,['A','B'],113,2,'company')
        summary['hard_window']={k:short[k] for k in ('status','bound','saved_minutes','measured')}
    return summary


def _case5c():
    d=_fixture()
    d['plans'][0]['orders'][1]['requires']=[dict(at=1,order='A',node=2)]
    baseline=adaptive.solve(d,seconds=2,seed=113)
    _check(baseline['business_verified'],'合成搭接例缺合法班表')
    q={k:baseline['primary'][k] for k in ('rows','briefings','selected')}
    options=dict(resource_cases={'作业面':[dict(d['resources'][0],id='加面')]},seed=113,
                 synthetic=True,seconds=2)
    inputs=[d,q,options,baseline['memory']]
    before=list(map(fingerprint,inputs))
    replaced=deepcopy(q)
    replaced['rows'][0]['order']='C'
    missing=dict(q,rows=[r for r in q['rows'] if r['order']!='A'],selected=['B'])
    conflict=deepcopy(q)
    conflict['rows'][1].update(begin=480,finish=690)
    reasons={}
    for key,bad in [('changed',replaced),('missing',missing),('conflict',conflict)]:
        out=analyze(d,bad,options=options)
        _check(out['status']=='not_comparable' and out['saved_minutes'] is None,key)
        reasons[key]=out['reason']
    timeout=analyze(d,q,options=dict(options,seconds=1e-10))
    _check(timeout['status']=='partial' and timeout['resources'][0]['saved_minutes'] is None,
           '未验证记录不允许输出节时')
    good=analyze(d,q,options=options)
    _check(good['status']=='verified' and good['resources'][0]['saved_minutes']==0,'搭接仍需等待')
    return dict(rejected=reasons,timeout=timeout['resources'][0]['status'],before=before,
                after=list(map(fingerprint,inputs)),production_writes=good['production_writes'],
                witness=good['resources'][0]['effective'])


def _case6a():
    return day_curve(_daily(200,'钳工',2,10),[_workers(n) for n in (10,20,30,40)],20)


def _case6b():
    case=_daily(56,'焊工',1,56)
    initial=_workers(2,'焊工')
    return {k:day_curve(case,[initial,initial+[dict(id='增援',trades={t:2})]],19)
            for k,t in [('unqualified','钳工'),('qualified','焊工')]}


def _case6c():
    d=_daily(4,'钳工',1,2)
    staff=[_workers(2),_workers(3)]
    initial=day_curve(d,staff,2)
    rows=initial['tiers'][1]['measured']['rows']
    slower=[dict(r,day=r['day']+1) for r in rows]
    recovery=day_curve(d,staff,2,proposals=[None,slower])
    changed=day_curve(dict(d,setup_days=1),[staff[1]],2)
    return dict(same_conditions=recovery,changed_conditions=changed,
                excluded='新增必需的全组准备工作日，单独测算，不与老条件作节时比较')


def cases():
    """JSON-serializable case evidence. Each proof includes the concrete assignments."""
    return {'5A':_trial_example(1),'5B':_trial_example(2),'5C':_case5c(),
            '6A':_case6a(),'6B':_case6b(),'6C':_case6c()}
