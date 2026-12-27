"""V8.8 施工中动态建议。冻结原实绩，按工种岗位同步调整日修及关联委托。
V8.7 的执行快照与候选搜索协议沿用，日修改用同步岗位和先后图，并单独回放。
"""
from collections import defaultdict,Counter
from copy import deepcopy
from graphlib import TopologicalSorter
from itertools import product,islice
from time import perf_counter
from bridge88 import e,v
import live87
from live87 import (key,check,stamp,legs,index,prefix,choices,permitted,Remaining,dropping,extensions)
from planner.external import normalize_external,audit_external
from planner.protection import _locked_steps,partial_locks,execution_snapshot,eligible_deferrals,lock_modes


def isday(r):
    return r.get('category')=='日修' and r.get('kind')=='work'


def named(r):
    return '/'.join(key(r))


def within(a,b,c,d):
    return a<d and c<b


def integer(n):
    return type(n)==int and n>=0


def prior_key(k,link,jobs):
    """An order-only reference requires all its steps. A node reference requires all inbound steps."""
    if isinstance(link,str):
        link={'order':link}
    check(isinstance(link,dict) and not set(link)-{'order','step','node','lag','at'},'搭接字段不完整')
    oid=link.get('order',k[0])
    subset=[j for j in jobs if j[0]==oid]
    if 'step' in link:
        subset=[j for j in subset if j[1]==link['step']]
    if 'node' in link:
        subset=[j for j in subset if jobs[j][0].get('end')==link['node']]
    check(subset,f'{k} 前置或关联工序不存在 {link}')
    return subset


def graph(d,now,staff):
    jobs=defaultdict(list)
    ids={o['id'] for p in d['plans'] for o in p['orders']}
    check(integer(d['tick']) and d['tick'] and integer(d['min_segment']) and d['min_segment']>0,'日修时间参数异常')
    for r in d.get('events',[]):
        check(r.get('category')!='日修' or r.get('kind')=='work','日修记录需声明施工类型')
        if not isday(r):continue
        check(all(isinstance(r[k],str) and r[k] for k in ['worker','trade','order','step','plant','unit','equipment']),'日修岗位需提供计划位置与工号')
        check(r['order'] not in ids and r['worker'] in staff,'日修工号不存在或委托号与定年修重叠')
        jobs[key(r)].append(r)
    pred={k:{} for k in jobs}
    mutex=defaultdict(set)
    def link(a,b,gap=0):
        check(a in jobs and b in jobs and a!=b and integer(gap),'日修搭接指向不存在、自身或延迟无效')
        pred[b][a]=max(pred[b].get(a,0),gap)
    for k,slots in jobs.items():
        r=slots[0]
        before=sorted(s['worker'] for s in slots)
        check(len(set(before))==len(before),f'{k} 同时占用同一个人')
        a,b=r['begin'],r['finish']
        check(integer(a) and integer(b) and a<b and a%d['tick']==b%d['tick']==0,f'{k} 日修时间不符合网格')
        same=['begin','finish','plant','unit','equipment','start','end','split','change']
        for s in slots:
            check(all(s.get(f)==r.get(f) for f in same),f'{k} 同步工序的地点、属性、时间或节点不一致')
            check(sorted(s.get('joint_crew',[s['worker']]))==before,f'{k} 多人岗位名单缺失、重复或缺员')
            for flag in ('split','change','locked','movable','started','scanned','completed'):
                check(flag not in s or type(s[flag])==bool,'日修属性应为布尔值')
            check(not s.get('completed') or b<=now,'日修完工状态与时刻冲突')
            if a<now<b:
                check(s.get('actual_through')==now,f'{k} 在施日修未逐人确认到当前时刻')
            check(integer(s.get('latest_finish',b)) and s.get('latest_finish',b)>=b and
                  integer(s.get('earliest',a)) and s.get('earliest',a)<=a,'原日修超出工序时间窗')
            ids=s.get('eligible',[])
            check(isinstance(ids,list) and set(ids)<=staff.keys(),f'{k} 接替名单含未知人员')
            check('crew' not in s or s['crew']==dict(Counter(x['trade'] for x in slots)),f'{k} 岗位与维标不符')
            check('minutes' not in s or s['minutes']==b-a,f'{k} 岗位基准历时与维标不符')
            check(permitted(staff[s['worker']],s['trade'],s) and not staff[s['worker']].get('reserve'),f'{k} 原日修人员资质不符')
            for item in s.get('requires',[]):
                dest=[k]
                if isinstance(item,dict) and 'at' in item:
                    dest=[j for j in jobs if j[0]==k[0] and jobs[j][0].get('start')==item['at']]
                    check(dest,'日修目标节点缺失')
                for j in prior_key(k,item,jobs):
                    for z in dest:link(j,z,item.get('lag',0) if isinstance(item,dict) else 0)
            for item in s.get('successors',[]):
                for j in prior_key(k,item,jobs):
                    link(k,j,item.get('lag',0) if isinstance(item,dict) else 0)
            for item in s.get('mutex',[]):
                for j in prior_key(k,item,jobs):
                    check(j!=k,'日修工序不能与自身互斥')
                    mutex[k].add(j)
                    mutex[j].add(k)
        if 'start' in r or 'end' in r:
            check(r.get('start') is not None and r.get('end') is not None and r['start']!=r['end'],'维标节点缺失或重合')
            for j in jobs:
                if j[0]==k[0] and jobs[j][0].get('end')==r['start']:
                    link(j,k)
    for edge in d.get('daily_edges',[]):
        check(not set(edge)-{'from','end','to','start','lag'},'日修临时搭接字段错误')
        link((edge['from'],edge['end']),(edge['to'],edge['start']),edge.get('lag',0))
    topo=list(TopologicalSorter(pred).static_order())
    # A legacy order with several operations must have maintained nodes or explicit links.
    for k in jobs:
        if sum(x[0]==k[0] for x in jobs)>1:
            check('start' in jobs[k][0] or any(j[0]==k[0] for j in pred[k]) or
                  any(j[0]==k[0] and k in pred[j] for j in pred),f'{k} 多工序日修缺维标节点或先后关系')
        check(all(jobs[j][0]['finish']+lag<=jobs[k][0]['begin'] for j,lag in pred[k].items()),f'{k} 原排日修搭接已冲突')
        for j in mutex[k]:
            x,y=jobs[j][0],jobs[k][0]
            check(not within(x['begin'],x['finish'],y['begin'],y['finish']),'日修原排互斥已冲突')
    return jobs,pred,mutex,topo


def pinned(slots,now,stuck):
    if slots[0]['finish']<=now or slots[0]['order'] in stuck:return True
    return any(not s.get('movable') or s.get('locked') or lock_modes(s) or s.get('completed') or
               (s['begin']>=now and (s.get('started') or s.get('scanned'))) for s in slots)


def variants(slots,now,ready,stuck,tick,minimum,staff,until):
    """All roles in an operation share their cut, restart, and duration."""
    r=slots[0]
    a,b=r['begin'],r['finish']
    if a>=ready:yield [(s,s,None) for s in slots]
    if pinned(slots,now,stuck) or (a<now and a<ready):return
    max_end=min(s.get('latest_finish',b) for s in slots)
    active=a<now
    ids=[s['worker'] for s in slots]
    choices=[]
    for s in slots:
        pool=[s['worker']]
        if r.get('change',False):
            pool.extend(w for w in s.get('eligible',[]) if w not in ids)
        choices.append(list(dict.fromkeys(pool)))
    # No more than one additional pause/replacement per operation at this decision point.
    cuts=range(now,b,tick) if active else [a]
    if active and (not r.get('change') and not r.get('split')):return
    for cut in cuts:
        if perf_counter()>=until:return
        if active and cut>max(now,a+minimum) and not r.get('change'):break
        for delay in range(0,max_end-b+1,tick):
            if perf_counter()>=until:return
            if cut+delay<ready:continue
            if active and delay and (not r.get('split') or cut-a<minimum):break
            for selected in islice(product(*choices),300):
                if perf_counter()>=until:return
                if len(set(selected))!=len(slots) or (not delay and list(selected)==ids):continue
                candidate=[]
                for w,s in zip(selected,slots):
                    row=dict(s,begin=cut+delay,finish=b+delay,worker=w)
                    if active:
                        row['handover']=w!=s['worker']
                    if 'joint_crew' in row:row['joint_crew']=list(selected)
                    if not permitted(staff[w],row['trade'],row) or staff[w].get('reserve'):break
                    candidate.append((s,row,dict(s,finish=cut) if active else None))
                else:yield candidate


def flatten(pairs):
    return [z for _,new,head in pairs for z in (head,new) if z is not None]


def daily_options(d,spec,staff,now,stuck,assignment,until,info):
    jobs,pred,mutex,topo=spec
    external=[r for r in d['events'] if not isday(r)]
    calendar=defaultdict(list)
    for r in external+assignment:
        if r['kind'] in ('busy','work','briefing','transfer'):
            calendar[r['worker']].append((r['begin'],r['finish']))
    blocks={}
    ends={}
    def explore(i):
        if info['branches']>=30000 or perf_counter()>=until:
            info['bounded']=True
            return
        if i==len(topo):
            pairs=[row for k in topo for row in blocks[k]]
            edits=[dict(before=x,after=y,retained=z) for x,y,z in pairs if x!=y]
            yield external+flatten(pairs),edits
            return
        k=topo[i]
        ready=max((ends[j]+lag for j,lag in pred[k].items()),default=0)
        for picks in variants(jobs[k],now,ready,stuck,d['tick'],d['min_segment'],staff,until):
            info['branches']+=1
            if info['branches']>30000 or perf_counter()>=until:
                info['bounded']=True
                return
            pieces=flatten(picks)
            if any(within(x['begin'],x['finish'],a,b) for x in pieces for a,b in calendar[x['worker']]):continue
            if any(within(x['begin'],x['finish'],y['begin'],y['finish']) for x in pieces
                   for j in mutex[k] if j in blocks for y in flatten(blocks[j])):continue
            for x in pieces:calendar[x['worker']].append((x['begin'],x['finish']))
            ends[k]=picks[0][1]['finish']
            blocks[k]=picks
            yield from explore(i+1)
            del blocks[k]
            for x in pieces:calendar[x['worker']].pop()
    choices=list(islice(explore(0),201))
    if len(choices)>200:info['bounded']=True
    def score(item):
        changes=item[1]
        return (sum(x['after']['finish']-x['before']['finish'] for x in changes),
                sum(x['after']['worker']!=x['before']['worker'] for x in changes),len(changes))
    return sorted(choices[:200],key=score)


def original_clock(d,old,talks,edges,now):
    """If a newly registered daily booking already clashes, compare against frozen dispatch.
    Never remove work in progress or any trip that could have started by the decision time.
    """
    count=len(d['workers'])
    try:
        m,clock,_=e._metrics(d,old,talks,count,edges)
        return m,clock,[]
    except ValueError:
        rules=d['rules']
        advance=max([*rules['transfer'],rules.get('handover',0)])
        mutable=[x for x in d['events'] if isday(x) and x['begin']>=now+advance and not lock_modes(x) and
                 x.get('movable') is True and not any(x.get(k) for k in ('locked','scanned','started','completed'))]
        if not mutable:raise
        clean=dict(d,events=[x for x in d['events'] if x not in mutable])
        m,clock,_=e._metrics(clean,old,talks,count,edges)
        return m,clock,sorted(set(named(x) for x in mutable))


def _solve(case,request,out):
    now=request.get('now',case.get('now'))
    seconds=request.get('seconds',10)
    check(not set(request)-{'now','seconds','snapshot_confirmed','cap','edges','scanned','assignment','demand','allow_deferrals','max_extension','locked'},'未识别的临时调度字段')
    check(type(seconds) in (float,int) and 0<seconds<=300,'需明确1至300秒内的正预算')
    until=perf_counter()+seconds
    check(type(now)==int and now==case.get('now',now) and now%case['tick']==0,'当前时刻缺失、冲突或未对齐网格')
    check(request.get('snapshot_confirmed') is True,'请由管理人员确认快照，不能用扫码推算已完成工时')
    check('actual_rows' in case and case.get('published_rows'),'缺少实际施工片段或原班表')
    check(not any(case.get(k) for k in ['started','completed','executed','actual_begin','actual_finish']),'实绩需统一到 actual_rows')
    # Materialize versions before removing execution metadata for the read-only simulation.
    # normalize_external's _Anchors must survive every deepcopy, never rebase to a trial.
    check(type(case.get('_external_baseline')) is not dict,'请提供原始计划与外部快照，请勿复用序列化后的试算副本')
    case=normalize_external(case)
    baseline=audit_external(case)
    out['external_before']=baseline
    check(baseline['ok'],str(baseline['errors'][:3]))
    check('external' not in case or baseline['ready'],'外部条件未齐、过期或仅供参考，需厂部确认')
    actual=case.pop('actual_rows')
    meetings=case.pop('actual_briefings',[])
    check(isinstance(actual,list) and isinstance(meetings,list),'实绩须为清单')
    case.pop('now',None)
    case.pop('stage',None)
    old=case['published_rows']
    talks=case.get('published_briefings',[])
    edges=request.get('edges',[])
    same=lambda bs:sorted((b['plan'],b['team'],b['begin'],b['finish'],sorted(b['workers'])) for b in bs)
    check(same(meetings)==same([b for b in talks if b['begin']<now]),'已交底时间或名单未核实')
    check(not any(b['begin']<now<b['finish'] for b in talks),'进行中的交底需待完成后再确认')
    d=e.normalize(case)
    staff={w['id']:w for w in d['workers']}
    cap=request.get('cap',len(staff))
    check(type(cap)==int and cap>=0,'借调上限无效')
    prev,clock,staged=original_clock(d,old,talks,edges,now)
    out['staged_daily']=staged
    orders,plans,steps,required,defects,_,_=e.prepare(d)
    check(not defects,'原计划有数据缺陷')
    check(not d.get('temporary_transfers') and not any(p.get('allow_split_briefing') for p in d['plans']),
          '临时补交底或分批交底须先确认每人到岗')
    oldidx=index(old)
    hist=index(actual)
    scans=request.get('scanned',{})
    check(isinstance(scans,dict) and set(scans)<=orders.keys() and all(type(x)==bool for x in scans.values()),'扫码记录无效')
    check(all(scans.get(k[0],True) for k in hist),'实绩与未扫码声明冲突')
    snapshot=execution_snapshot(dict(d,now=now,actual_rows=actual))
    check(not snapshot['errors'],str(snapshot['errors'][:3]))
    # Roster shifts already in use must not change to hide overtime.
    for w in d['workers']:
        wid=w['id']
        if 'shifts' in w or w.get('shift_flex'):
            info=clock['workers'][wid]
            w['normal']=info['actual_normal'] if 'actual_normal' in info else w['shifts'][info['shift']]
            for field in ('shifts','shift','shift_flex'):
                w.pop(field,None)
    d['stage']='issued'
    old_legs=legs(clock,now)
    stuck={x[1] for x in old_legs if x[3]>=now}
    locked=_locked_steps(d)|set(partial_locks(d))
    spec=graph(d,now,staff)
    day_ids={k[0] for k in spec[0]}
    pins=set(request.get('locked',[]))
    day_locked=stuck|(pins&day_ids)|{x['order'] for x in d['events'] if isday(x) and 'order' in lock_modes(x)}
    pins-=day_ids
    check(pins<=orders.keys(),'临时锁定单号不存在')
    locked.update(k for k in oldidx if k[0] in stuck|pins)
    holds={k:oldidx[k] for k in locked}
    for k,rows in holds.items():
        check(stamp(prefix(rows,now))==stamp(hist.get(k,[])),f'{k} 锁定安排与实绩不符')
    for k in hist:
        check(k in oldidx and all(r['begin']%d['tick']==r['finish']%d['tick']==0 for r in hist[k]),'未知实绩或时间粒度错误')
    elapsed=set(k[0] for k in hist)
    protected=set(orders)-set(eligible_deferrals(d,orders,required))
    protected.update(o for o,_ in holds)
    for edge in edges:
        protected.update((edge['from'],edge['to']))
    # A started P2 is eligible for a pause, but its actual labor is never discarded.
    # A free qualified worker ranks ahead of someone already on daily work.
    occupied=[dict(order=r['order'],begin=r['begin'],finish=r['finish'],crew={r['trade']:[r['worker']]})
              for r in d['events'] if isday(r)]
    target=choices(d,request,staff,orders,old+occupied,protected,dict(scans,**dict.fromkeys(day_ids,False)),now)
    protected.update(elapsed)
    daily_cache={}
    info=dict(branches=0,bounded=False)
    out['daily_search']=info
    out.update(now=now,original=prev,confirmed=deepcopy(actual),protected=sorted(protected),attempts=0)
    drops=list(dropping(d,orders,protected,elapsed,scans)) if request.get('allow_deferrals',True) else [[]]
    if not target:
        out.update(status='unknown',reason='指定抢修时间没有合格候选')
        return
    out.update(status='unknown',reason='限时或给定范围内未找到可执行的剩余班表，不能据此推断无解')
    # Delay only after exhausting the fixed-window suggestions. Daily changes preserve their work.
    failures=Counter()
    for delta in extensions(d,request.get('max_extension',0)):
        if perf_counter()>=until:
            out['timed_out']=True
            return
        # Only lengthen the tail in a management scenario. The actual start stays fixed.
        window_case=dict(d,plans=[dict(p,window=p['window']+delta[p['plan']]) for p in d['plans']])
        if any((p['plant'],p['unit'])==(q['plant'],q['unit']) and
               p['begin']<q['begin']+q['window'] and q['begin']<p['begin']+p['window']
               for i,p in enumerate(window_case['plans']) for q in window_case['plans'][:i]):
            failures['同一机组两次停机相互重叠']+=1
            continue
        report=audit_external(window_case)
        if not report['ok'] or ('external' in d and not report['ready']):
            failures[str(report['errors'][:2])]+=1
            continue
        if any(p['begin']<b and a<p['begin']+p['window']
               for p in window_case['plans'] for a,b in p.get('forbidden_windows',[])):
            failures['超出本地禁止停机区间限制']+=1
            continue
        # Protect more important work even if borrowing a P0 worker looks faster.
        ranked=((tier,drop) for tier in dict.fromkeys(t for t,_ in target) for drop in drops)
        for tier,drop in ranked:
            for assignment in (a for level,a in target if level==tier):
                check(not day_ids.intersection(a['order'] for a in assignment),'紧急单号与日修重复')
                label=v.stamp(assignment)
                if label not in daily_cache:
                    daily_cache[label]=daily_options(d,spec,staff,now,day_locked,assignment,until,info)
                if not daily_cache[label]:
                    failures['日修名单、时窗或前后关系不允许调整']+=1
                for revised,changes in daily_cache[label]:
                    if perf_counter()>=until:
                        out['timed_out']=True
                        return
                    trial=deepcopy(window_case)
                    trial['events']=deepcopy(revised+assignment)
                    for p in trial['plans']:
                        p['orders']=[o for o in p['orders'] if o['id'] not in drop]
                        p['mutex']=[[a,b] for a,b in p.get('mutex',[]) if a not in drop and b not in drop]
                    trial['published_rows']=[r for r in old if r['order'] not in drop]
                    exact=stamp(prefix(old,now))==stamp(actual) and not drop
                    for policy in (['保留原排','均衡','逆序'] if exact else ['均衡','逆序']):
                        out['attempts']+=1
                        try:
                            if policy=='保留原排':
                                rows,briefings=old,talks
                            else:
                                b=Remaining(trial,now,actual,holds,talks,edges,cap,until,policy,old_legs)
                                result=b.run()
                                if not result:
                                    failures[b.reason or '无法配齐']+=1
                                    continue
                                rows,briefings,_=result
                            check(same(meetings)==same([r for r in briefings if r['begin']<now]),'重算变动已完成交底')
                            archived=[r for r in rows if r['begin']<now]
                            check(stamp(prefix(archived,now))==stamp(actual),'更改实绩')
                            check(audit_external(trial)==report,'候选与已验证的外部约束不一致')
                            m,t,_=e._metrics(trial,rows,briefings,cap,edges)
                            steps,summary=verify_daily(d,trial,spec,now,day_locked,changes,assignment,staff)
                            check(legs(t,now)==old_legs,'改变已发起转场或接班赶路')
                            check({r['order'] for r in rows}==set(orders)-set(drop),'原单遗漏')
                            check(not set(drop)&protected,'必做或已开始的项目不可删除')
                            check(not any(e['begin']<now and e['order'] in {a['order'] for a in assignment}
                                          for e in t['events'] if e['kind']=='transfer'),'通知前提前派人')
                        except ValueError as err:
                            failures[str(err)[:130]]+=1
                            continue
                        except e.SearchDeadline:
                            out['timed_out']=True
                            return
                        future=[dict(r,begin=max(now,r['begin'])) for r in rows if r['finish']>now]
                        out.update(status='proposal',verified=True,reason='整份候选已重建复核，需由现场管理人员决定',
                                   strategy=policy,rows=rows,briefings=briefings,remaining=future,metrics=m,
                                   extension=delta,finish_delta={k:m['resume'][k]-prev['resume'][k] for k in delta},
                                   transfer=[x for x in t['events'] if x['kind']=='transfer'],
                                   daily_steps=steps,daily_summary=summary,
                                   required=sorted(required),daily_changes=changes,release=drop,
                                   assignment=assignment,assignment_tier=tier,
                                   shadow_input=trial,edges=edges,cap=cap,external_after=report)
                        return
    out['blocked']=failures.most_common(3)


def verify_daily(d,trial,spec,now,stuck,changes,assignment,staff):
    """Rebuild each staffed interval from the original slots and declared changes, without search."""
    jobs,pred,mutex,topo=spec
    byslot={(*key(s),s['worker']):s for slots in jobs.values() for s in slots}
    edits={}
    for edit in changes:
        s=edit['before']
        uid=(*key(s),s['worker'])
        check(uid not in edits and byslot.get(uid)==s,'日修变更来源不存在、重复或有改动')
        edits[uid]=edit
    expected=[s for s in d['events'] if not isday(s)]+assignment
    spans={}
    result=[]
    total_swaps=0
    total_labor=0
    confirmed=0
    for k in topo:
        slots=jobs[k]
        r=slots[0]
        a,b=r['begin'],r['finish']
        touched=[edits.get((*k,s['worker'])) for s in slots]
        changed=any(touched)
        retained=[]
        if changed:
            check(all(touched) and not pinned(slots,now,stuck),'日修须所有岗位同步或整组锁定')
            after=[z['after'] for z in touched]
            if a<now:
                cut=touched[0]['retained']['finish']
                check(now<=cut<b and cut%d['tick']==0,'日修实绩被缩短或切点错误')
                retained=[dict(s,finish=cut) for s in slots]
                check([x['retained'] for x in touched]==retained,'日修更改了已发生的施工记录')
            else:
                cut=a
                check(not any(x['retained'] is not None for x in touched),'未开工的日修不允许伪造实绩')
        else:
            after=slots
            cut=a
        t=after[0]['begin']
        f=after[0]['finish']
        newcrew=[s['worker'] for s in after]
        check(t>=cut and t%d['tick']==0 and f==b+t-cut,'日修时长不一致或提前开工')
        check(len(set(newcrew))==len(slots),'一人多岗')
        if retained and t>cut:
            check(r.get('split') is True and cut-a>=d['min_segment'],'违法中断或切分过短')
        swaps=0
        for orig,end in zip(slots,after):
            w=end['worker']
            switch=w!=orig['worker']
            swaps+=int(switch)
            if switch:
                check(orig.get('change') and w in orig.get('eligible',[]) and w not in {s['worker'] for s in slots},
                      '接替人不在授权范围')
            allowed=dict(orig,worker=w,begin=t,finish=f)
            if changed and 'joint_crew' in allowed:allowed['joint_crew']=newcrew
            if retained:allowed['handover']=switch
            check(end==allowed,'工序时段、岗位或其他日修字段被改写')
            check(f<=orig.get('latest_finish',b),'日修超出截止')
            check(not staff[w].get('reserve') and permitted(staff[w],end['trade'],end),'日修接替人员资质异常')
        parts=retained+after
        intervals=[(a,cut),(t,f)] if retained else [(t,f)]
        for lo,hi in intervals:
            present=[s for s in parts if s['begin']<=lo and s['finish']>=hi]
            check(Counter(x['trade'] for x in present)==Counter(x['trade'] for x in slots),'岗位需求不守恒')
        for j,gap in pred[k].items():
            check(spans[j][-1][1]+gap<=intervals[0][0],'日修前置未结束')
        for j in mutex[k]:
            check(not any(within(a1,b1,a2,b2) for a1,b1 in intervals for a2,b2 in spans.get(j,[])),'日修互斥冲突')
        spans[k]=intervals
        expected.extend(parts)
        done=max(0,min(b,now)-a)
        labor=sum(x['finish']-x['begin'] for x in parts)
        check(labor==(b-a)*len(slots),'日修总人分变化')
        total_labor+=labor
        total_swaps+=swaps
        confirmed+=done*len(slots)
        result.append(dict(order=k[0],step=k[1],before=[a,b],planned=[list(z) for z in intervals],
                           crew=[x['worker'] for x in slots],after=newcrew,done=done,remaining=b-a-done,
                           trades=[s['trade'] for s in slots],replaced=swaps,delay=f-b,labor=labor,
                           depends=[dict(order=j[0],step=j[1],lag=lag) for j,lag in pred[k].items()]))
    check(Counter(map(v.stamp,expected))==Counter(map(v.stamp,trial['events'])),'日修、紧急作业或其他占用被改动')
    totals=dict(orders=len({k[0] for k in jobs}),steps=len(jobs),
                adjusted=sum(1 for r in result if r['delay'] or r['replaced']),
                replacements=total_swaps,confirmed=confirmed,remaining=total_labor-confirmed,labor=total_labor,
                original_finish=max((x['before'][1] for x in result),default=None),
                finish=max((x['planned'][-1][1] for x in result),default=None))
    return result,totals


def audit(case,request,res):
    """Independent replay. Invalid candidates always fail closed."""
    check(res['status']=='proposal' and res['read_only'] and not res['write_back'] and res['management_confirmation'],'仅复验只读建议')
    check(res['source']==v.stamp(case) and res['request_hash']==v.stamp(request),'请求或原计划已变更')
    now=res['now']
    check(now==request.get('now',case.get('now')) and request.get('snapshot_confirmed') is True,'未确认或错误的实绩时点')
    raw=deepcopy(case)
    check(stamp(prefix(res['rows'],now))==stamp(raw['actual_rows']),'在施工序实绩不一致')
    for f in ('actual_rows','actual_briefings','stage','now'):raw.pop(f,None)
    before=normalize_external(raw)
    baseline=e.normalize(before)
    m,base,staged=original_clock(baseline,before['published_rows'],before.get('published_briefings',[]),request.get('edges',[]),now)
    check(m==res['original'] and res.get('staged_daily',[])==staged,'原计划指标错误')
    trial=deepcopy(res['shadow_input'])
    # Restore the original anchor after serializing a trial.
    if '_external_baseline' in before:
        trial['_external_baseline']=deepcopy(before['_external_baseline'])
    check(audit_external(trial)==res['external_after'],'外部窗口快照错误')
    check(request.get('edges',[])==res['edges'] and request.get('cap',len(baseline['workers']))==res['cap'],'搭接或借调参数变动')
    expected=deepcopy(baseline)
    for w in expected['workers']:
        if 'shifts' in w or w.get('shift_flex'):
            work=base['workers'][w['id']]
            w['normal']=work['actual_normal'] if 'actual_normal' in work else w['shifts'][work['shift']]
            for field in ('shifts','shift','shift_flex'):
                w.pop(field,None)
    expected['stage']='issued'
    released=set(res['release'])
    all_orders,_,_,p0,_,_,_=e.prepare(expected)
    check(not released or (request.get('allow_deferrals',True) and
          released<=set(eligible_deferrals(expected,all_orders,p0)) & request.get('scanned',{}).keys()
          and not released & {x['order'] for x in case['actual_rows']}),'实际施工、未确认扫码或必做项目不得隐藏')
    old_rows=expected['published_rows']
    protect=_locked_steps(expected)|set(partial_locks(expected))
    locks=set(request.get('locked',[]))|{t[1] for t in legs(base,now) if t[3]>=now}
    protect.update(key(x) for x in old_rows if x['order'] in locks)
    check(stamp([r for r in old_rows if key(r) in protect])==stamp([r for r in res['rows'] if key(r) in protect]),'锁定工序变化')
    expected['published_rows']=[x for x in old_rows if x['order'] not in released]
    for plan in expected['plans']:
        pid=plan['plan']
        maximum=request.get('max_extension',0)
        upper=maximum if type(maximum)==int else maximum.get(pid,0)
        if plan.get('immovable') or plan.get('locked') or plan.get('no_extend'):upper=0
        inc=res['extension'][pid]
        check(integer(inc) and inc%expected['tick']==0 and inc<=min(upper,plan.get('max_extend',upper)),'延长超限')
        plan['window']+=inc
        plan['orders']=[o for o in plan['orders'] if o['id'] not in released]
        plan['mutex']=[[a,b] for a,b in plan.get('mutex',[]) if a not in released and b not in released]
    expected['events']=trial['events']
    check(v.stamp(expected)==v.stamp(trial),'人员、规则、原班次或任务在试算中被篡改')
    assignment=res['assignment']
    demand=request.get('demand')
    if demand:
        check(Counter(x['trade'] for x in assignment)==Counter(demand['crew']) and
              len({s['worker'] for s in assignment})==len(assignment),'抢修岗位人数不符合要求')
        planned=[dict({k:v for k,v in demand.items() if k!='crew'},worker=x['worker'],trade=x['trade'])
                 for x in assignment]
    else:
        planned=request.get('assignment',[])
    check(assignment==[dict(r,kind='work',locked=True,category='抢修',allow_night=r.get('allow_night',False)) for r in planned],
          '抢修占用与原需求不一致')
    people={w['id']:w for w in baseline['workers']}
    check(all(permitted(people[s['worker']],s['trade'],s) for s in assignment),'抢修人员无资格')
    metrics,clock,_=e.audit(trial,res['rows'],res['briefings'],res['cap'],res['edges'])
    check(metrics==res['metrics'] and legs(base,now)==legs(clock,now),'结果指标或已出发的转场变化')
    fixed={x[1] for x in legs(base,now) if x[3]>=now}|set(request.get('locked',[]))
    check(res['transfer']==[x for x in clock['events'] if x['kind']=='transfer'],'转场清单变化')
    check(stamp(res['confirmed'])==stamp(case['actual_rows']) and
          stamp(res['remaining'])==stamp([dict(x,begin=max(now,x['begin'])) for x in res['rows'] if x['finish']>now]),'实绩或余量异常')
    check(res['finish_delta']=={pid:metrics['resume'][pid]-m['resume'][pid] for pid in m['resume']},'复机差值有误')
    check(not any(isday(r) for r in before.get('events',[])) or 'daily_summary' in res,'日修核验缺失')
    if 'daily_summary' in res:
        fixed.update(x['order'] for x in before.get('events',[]) if isday(x) and 'order' in lock_modes(x))
        staff={w['id']:w for w in before['workers']}
        facts=graph(before,now,staff)
        st,tt=verify_daily(before,trial,facts,now,fixed,res['daily_changes'],res['assignment'],staff)
        check(st==res['daily_steps'] and tt==res['daily_summary'],'日修明细或统计被改写')
    return True


def run(case,request):
    """In-progress or released multi-person repair support. Read-only."""
    out=dict(status='review',source=v.stamp(case),request_hash=v.stamp(request),read_only=True,
             write_back=False,management_confirmation=True,verified=False)
    try:
        if not case.get('daily_edges') and not any(x.get('category')=='日修' for x in case.get('events',[])):
            return live87.run(case,request)
        _solve(deepcopy(case),deepcopy(request),out)
        if out['status']=='proposal':audit(case,request,out)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ZeroDivisionError,RecursionError) as err:
        return dict(status='review',reason=str(err),source=out['source'],request_hash=out['request_hash'],
                    read_only=True,write_back=False,management_confirmation=True,verified=False)
    return out


def demo():
    from samples86 import worker,case,order,step
    roster=[worker('M01',[[420,1140]],trade='电工'),
            worker('F01',[[420,1140]]),worker('F02',[[420,1140]]),
            worker('F03',[[420,1140]]),worker('H01',[[420,1140]],trade='焊工')]
    d=case([order('A',[step('定修电气检查',180,{'电工':1},change=False)])],roster,window=210)
    def item(oid,label,w,a,b,**kw):
        return dict(worker=w,order=oid,step=label,kind='work',category='日修',movable=True,
                    trade='焊工' if w=='H01' else '钳工',plant='热轧',unit='精轧',equipment='设备-D',
                    begin=a,finish=b,**kw)
    crew=['F01','F02','H01']
    d['events']=[item('D1','对中焊接',w,480,660,split=True,change=True,eligible=['F03'] if w=='F01' else [],
                    start=1,end=2,actual_through=570,joint_crew=crew,latest_finish=720,
                    crew={'钳工':2,'焊工':1},minutes=180) for w in crew]
    d['events'].extend([
        item('D1','尺寸复测','F02',660,720,start=2,end=3,latest_finish=780),
        item('D2','焊缝检查','H01',660,690,latest_finish=750,requires=[dict(order='D1',node=2)]),
        item('D3','校准交验','F02',720,750,latest_finish=810,requires=[dict(order='D1',node=3),dict(order='D2',step='焊缝检查',lag=30)])])
    base=e.solve(d,seconds=3,mode='shift')['options'][0]
    d.update(now=570,stage='executing',published_rows=base['rows'],published_briefings=[],
             actual_rows=prefix(base['rows'],570))
    task=dict(worker='F01',trade='钳工',order='R',step='抢修',plant='热轧',unit='精轧',
              equipment='设备-D',begin=570,finish=690)
    return d,dict(snapshot_confirmed=True,assignment=[task])
