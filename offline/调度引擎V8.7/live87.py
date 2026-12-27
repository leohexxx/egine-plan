"""Live, read-only dispatch. Rebuild work from verified actual fragments, never from QR times."""
from collections import defaultdict, Counter
from copy import deepcopy
from itertools import product, combinations, islice
from time import perf_counter
import bridge87
from bridge87 import engine86 as e, v
from planner.protection import _locked_steps,partial_locks,execution_snapshot,eligible_deferrals
from planner.qualification import qualified,certified
from planner.external import normalize_external,audit_external

def key(r):
    return r['order'],r['step']

def workers(r):
    return {w for ids in r['crew'].values() for w in ids}

def index(rows):
    out=defaultdict(list)
    for r in sorted(rows,key=lambda r:r['begin']):
        out[key(r)].append(r)
    return out

def legs(clock,cutoff):
    return Counter((x['worker'],x.get('order'),x['begin'],x['finish'],x.get('equipment'))
        for x in clock['events'] if x['kind']=='transfer' and x['begin']<cutoff)

def stamp(rows):
    return sorted((r['order'],r['step'],r['begin'],r['finish'],
                   sorted((t,tuple(sorted(ids))) for t,ids in r['crew'].items())) for r in rows)

def prefix(rows,now):
    return [dict(r,finish=min(r['finish'],now)) for r in rows if r['begin']<now]

def events(row,plan,order,previous=()):
    for tr,ids in row['crew'].items():
        for w in ids:
            yield dict(worker=w,trade=tr,kind='work',begin=row['begin'],finish=row['finish'],
                       order=row['order'],step=row['step'],plant=plan['plant'],unit=plan['unit'],
                       equipment=order['equipment'],allow_night=plan.get('allow_night',False),
                       handover=bool(previous) and w not in previous,
                       **({'overtime':plan['overtime']} if 'overtime' in plan else {}))

def check(ok,msg):
    if not ok:
        raise ValueError(msg)

class Remaining(e.ShiftSearch):
    """Seed all historical/locked work and reserve its exact time before dispatching the remainder."""
    def __init__(self,d,now,history,locks,meetings,edges,maxloan,deadline,mode,old_legs):
        super().__init__(deepcopy(d),maxloan,edges,deadline,113,mode,False)
        check(not self.defects,'原计划或依赖异常')
        self.required.update(self.orders)
        self.now=now
        self.actual=index(history)
        self.hold=locks
        self.old_legs=old_legs
        self.from_crew=None
        self.open_groups=set()
        for b in meetings:
            g=b['plan'],b['team']
            if b['begin']>=now:
                self.briefing_at[g]=b['begin']
                continue
            check(g not in self.briefings,'同一组多次交底需逐人确认')
            self.briefings[g]=b
            p=next(p for p in d['plans'] if p['plan']==g[0])
            for w in b['workers']:
                self.history[w].append(dict(kind='briefing',worker=w,begin=b['begin'],finish=b['finish'],
                    order=f'交底-{g[0]}-{g[1]}',step='交底',plant=p['plant'],unit=p['unit'],equipment='*',
                    allow_night=p.get('allow_night',False)))
        self.recorded={}
        for k,rows in {**self.actual,**locks}.items():
            check(k in self.steps,'已发生或锁定的工序不允许删除')
            o=self.orders[k[0]]
            p=self.plans[k[0]]
            prior=set()
            for row in rows:
                self.rows.append(row)
                self.by_order[k[0]].append((row['begin'],row['finish']))
                for event in events(row,p,o,prior):
                    w=event['worker']
                    self.history[w].append(event)
                    self.worked[w]+=event['finish']-event['begin']
                    if self.staff[w]['company']!=o['company']:
                        self.loans.add(w)
                prior=workers(row)
            self.recorded[k]=sum(x['finish']-x['begin'] for x in rows)
            check(self.recorded[k]<=self.steps[k]['minutes'],'实绩工时超过标准，需核实剩余量')
        # All labor already occupying the clock is known before the first unstarted operation.
        for oid,order in self.orders.items():
            g=self.plans[oid]['plan'],order.get('team')
            if order.get('briefing') and g not in self.briefings:
                check(not any(k[0]==oid for k in self.actual),'已施工项目缺已完成交底记录')
                self.open_groups.add(g)
                self.briefing_at[g]=max(self.now,self.briefing_at.get(g,self.now))

    def _cal(self,wid,new):
        # Newly assigned replacements must be able to travel before the resumed segment.
        if self.from_crew and wid not in self.from_crew:
            new=[dict(x) for x in new]
            job=next((x for x in new if x['kind']=='work'),None)
            if job is not None:
                job['handover']=True
        c=super()._cal(wid,new)
        if c['ok'] and legs(c,self.now)-self.old_legs:
            c['ok']=False
        return c

    def _try_step(self,k,ready):
        s=self.steps[k]
        prev=self.actual.get(k,[])
        worked=self.recorded.get(k,0)
        if worked==s['minutes']:
            self.end[k]=(self.hold.get(k) or prev)[-1]['finish']
            return True
        p,o=self.plans[k[0]],self.orders[k[0]]
        g=p['plan'],o.get('team')
        ends=prev[-1]['finish'] if prev else None
        self.from_crew=workers(prev[-1]) if prev else None
        earliest=max(self.now,ready)
        if g in self.open_groups and o.get('briefing'):
            earliest=max(earliest,self.now+o['briefing'])
        if prev:
            streak=0
            end=ends
            for r in reversed(prev):
                if r['finish']!=end:
                    break
                streak+=r['finish']-r['begin']
                end=r['begin']
            if not s.get('split',True) or s.get('kind')=='wait' or streak<self.minimum:
                if earliest!=ends:
                    return False
                # Suppress an illegal pause at an active boundary.
                s['latest_finish']=min(s.get('latest_finish',10**12),earliest+s['minutes']-worked)
            s['minutes']-=worked
        saved=self.pool
        self.pool={}
        meeting=self.briefings.get(g) if o.get('briefing') else None
        for tr,ids in saved.items():
            allowed=ids
            if meeting and meeting['begin']<self.now:
                allowed=[w for w in allowed if w in meeting['workers']]
            if prev and not s.get('change',True):
                allowed=[w for w in allowed if w in prev[-1]['crew'].get(tr,[])]
            self.pool[tr]=allowed
        before=len(self.rows)
        try:
            ok=super()._try_step(k,earliest)
            if ok and self.from_crew:
                first=self.rows[before]
                for w in workers(first)-self.from_crew:
                    for fact in self.history[w]:
                        if fact.get('order')==k[0] and fact.get('step')==k[1] and fact['begin']==first['begin']:
                            fact['handover']=True
            return ok
        finally:
            self.pool=saved
            self.from_crew=None


def choices(d,request,staff,orders,old,protected,scans,now):
    """Urgent assignments are ranked by the best release source, with certified eligibility."""
    q=request.get('demand')
    fixed=request.get('assignment',[])
    check(not(q and fixed),'不能同时指定人员和请求推荐')
    if q:
        check(not set(q)&{'worker','trade','kind'},'岗位请求不可直接指定工号')
        check(q.get('finish') is not None,'时长未知，转只读询问，不能自动占用')
        check(q.get('crew') and all(type(n)==int and n>0 for n in q['crew'].values()),'缺少岗位需求')
        groups=[]
        for tr,n in q['crew'].items():
            ranked=[]
            for wid,w in staff.items():
                if not permitted(w,tr,q):
                    continue
                relevant=[r['order'] for r in old if wid in workers(r) and r['begin']<q['finish'] and q['begin']<r['finish']]
                tier=max((3 if oid in protected or oid not in scans else 2 if scans[oid] else 1 for oid in relevant),default=0)
                ranked.append((tier,int(q.get('standard') not in w.get('history',[])),wid))
            ranked.sort()
            groups.append(list(islice(combinations(ranked,n),40)))
        combos=[]
        for picks in islice(product(*groups),300):
            slots=[(tr,t,h,w) for tr,ws in zip(q['crew'],picks) for t,h,w in ws]
            if len({x[-1] for x in slots})!=len(slots):
                continue
            events=[dict(worker=w,trade=tr,**{k:v for k,v in q.items() if k!='crew'}) for tr,t,h,w in slots]
            combos.append(((max(t for tr,t,h,w in slots),sum(t for tr,t,h,w in slots),sum(h for tr,t,h,w in slots)),events))
        fixedsets=[(k[0],ev) for k,ev in sorted(combos,key=lambda x:x[0])[:40]]
    else:
        fixedsets=[(None,deepcopy(fixed))]
    approved=[]
    for tier,assignment in fixedsets:
        for r in assignment:
            check(all(r.get(k) for k in ('plant','unit','equipment','order','step')),'抢修占用缺少地点或单号')
            check(r['order'] not in orders and type(r['begin'])==type(r['finish'])==int and now<=r['begin']<r['finish'],'抢修占用时段或单号不合法')
            check(permitted(staff[r['worker']],r['trade'],r),'抢修人员资格、证书或许可不符')
            r.update(kind='work',locked=True,category='抢修',allow_night=r.get('allow_night',False))
        approved.append((tier,assignment))
    return approved

def permitted(w,tr,r):
    return (w.get('dispatchable',True) and not w.get('simulated') and
            w['trades'].get(tr,0)>=r.get('minimum_grade',{}).get(tr,1) and
            qualified(w,tr,r['begin'],r['finish']) and
            certified(w,r.get('certificates',{}).get(tr,[]),r['begin'],r['finish']))

def daily_options(d,staff,now,stuck):
    # An in-progress single-worker daily task can only pause at an attested cutoff.
    groups=[]
    all_events=d.get('events',[])
    grouped=set()
    for event in all_events:
        code=event.get('order')
        if code in grouped:continue
        if event.get('joint_crew') is not None:
            # A roster attests that these parallel records form the entire standalone job.
            part=[x for x in all_events if x.get('order')==code]
            crew=sorted(x['worker'] for x in part)
            same=('order','step','unit','plant','equipment','begin','finish')
            check(code and len(set(crew))==len(crew) and all(
                sorted(x.get('joint_crew',[]))==crew and all(x[k]==event[k] for k in same)
                and x.get('category')=='日修' and x.get('kind')=='work' for x in part),
                '日修整组名单、工序或时段不完整')
            grouped.add(code)
            variants=[[(x,x,None) for x in part]]
            if event['begin']>=now and code not in stuck and all(x.get('movable') is True and
                    not any(x.get(k) for k in ('started','locked','completed','scanned','requires','successors','mutex'))
                    for x in part):
                extra=min(x.get('latest_finish',x['finish'])-x['finish'] for x in part)
                for shift in range(d['tick'],extra+1,d['tick']):
                    new=[dict(x,begin=x['begin']+shift,finish=x['finish']+shift) for x in part]
                    if all(permitted(staff[y['worker']],y['trade'],y) for y in new):
                        variants.append([(x,y,None) for x,y in zip(part,new)])
                    if len(variants)>=25:break
            groups.append(variants)
            continue
        trial=[(event,None)]
        upcoming=event['begin']>=now and not any(event.get(k) for k in ('started','scanned'))
        underway=(event['begin']<now<event['finish'] and event.get('actual_through')==now
                  and event.get('split') is True and now-event['begin']>=d['min_segment'])
        if (event.get('category')=='日修' and event.get('kind')=='work' and
                (upcoming or underway) and event.get('movable') is True and
                event['order'] not in stuck and not any(event.get(k) for k in ('locked','completed','requires','successors','mutex'))
                and sum(x.get('order')==event['order'] for x in d['events'])==1):
            workers=event.get('eligible',[event['worker']])
            if underway and not event.get('change',False):
                workers=[event['worker']]
            latest=event.get('latest_finish',event['finish'])
            start=max(now,event['begin'])
            length=event['finish']-start
            frozen=dict(event,finish=now) if underway else None
            for t in range(start,latest-length+1,d['tick']):
                for w in workers:
                    r=dict(event,worker=w,begin=t,finish=t+length)
                    if underway:
                        r['handover']=w!=event['worker']
                    if (t!=start or w!=event['worker']) and not staff[w].get('reserve') and permitted(staff[w],r['trade'],r):
                        trial.append((r,frozen))
                    if len(trial)>=25:
                        break
                if len(trial)>=25:
                    break
        groups.append([[(event,y,z)] for y,z in trial])
    outputs=[]
    for cfg in islice(product(*groups),80):
        picks=[item for sub in cfg for item in sub]
        diffs=[dict(before=x,after=y,retained=z) for x,y,z in picks if x!=y]
        outputs.append(([e for x,r,z in picks for e in (z,r) if e is not None],diffs))
    return sorted(outputs,key=lambda x:(len(x[1]),sum(r['after']['begin']-r['before']['begin'] for r in x[1])))

def dropping(d,orders,protected,actual,scans):
    """Already worked minutes cannot be erased. Preserve dependent projects and completed talks."""
    movable=[k for k in orders if k in scans and k not in protected and k not in actual and
             not orders[k].get('briefing')]
    movable.sort(key=lambda k:(scans[k],k))
    yield []
    disabled=set()
    for k in movable:
        drop={k}
        while True:
            old=len(drop)
            drop.update(o for o in orders if any(link['order'] in drop for link in orders[o].get('requires',[])))
            if len(drop)==old:
                break
        if drop<=set(movable):
            disabled|=drop
            yield sorted(disabled,key=lambda o:(scans[o],o))

def extensions(d,extra):
    plans=d['plans']
    check(type(extra)==int or isinstance(extra,dict),'试算延长上限必须是分钟数或计划号字典')
    if isinstance(extra,dict):
        check(not set(extra)-{p['plan'] for p in plans},'延长量计划号无效')
    levels=[]
    for p in plans:
        bound=extra if type(extra)==int else extra.get(p['plan'],0)
        check(type(bound)==int and 0<=bound<=1440,'自动试探支持0至1440分钟')
        if 'max_extend' in p:
            limit=p['max_extend']
            check(type(limit)==int and limit>=0,'计划延长上限无效')
            bound=min(bound,limit)
        if p.get('immovable') or p.get('locked') or p.get('no_extend'):
            bound=0
        levels.append(range(0,bound+1,d['tick']))
    # Best-first expansion of elapsed slack, without enumerating the Cartesian product.
    import heapq
    zero=tuple([0]*len(plans))
    heap=[(0,0,zero)]
    seen={zero}
    while heap:
        total,key,added=heapq.heappop(heap)
        yield dict(zip((p['plan'] for p in plans),added))
        for i,choices in enumerate(levels):
            v1=added[i]+d['tick']
            if v1 not in choices:continue
            vals=added[:i]+(v1,)+added[i+1:]
            if vals not in seen:
                seen.add(vals)
                heapq.heappush(heap,(total+d['tick'],key+d['tick']*bool(plans[i].get('key_unit')),vals))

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
    prev,clock,_=e._metrics(d,old,talks,len(staff),edges)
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
    pins=set(request.get('locked',[]))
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
    target=choices(d,request,staff,orders,old,protected,scans,now)
    protected.update(elapsed)
    daily=daily_options(d,staff,now,stuck)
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
                for revised,changes in daily:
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
                                   required=sorted(required),daily_changes=changes,release=drop,
                                   assignment=assignment,assignment_tier=tier,
                                   shadow_input=trial,edges=edges,cap=cap,external_after=report)
                        return
    out['blocked']=failures.most_common(3)


def run(case,request):
    """Never writes to a business system. Only a proposal on confirmed facts."""
    out=dict(status='review',read_only=True,write_back=False,management_confirmation=True,
             verified=False,source=v.stamp(case),request_hash=v.stamp(request))
    try:
        _solve(deepcopy(case),deepcopy(request),out)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ZeroDivisionError) as exc:
        out.update(status='review',reason=str(exc))
    return out


def demo():
    from samples86 import case,order,step,worker
    data=case([order('A',[step(duration=180,split=True,change=False)])],
              [worker('W1',[[420,1020]]),worker('W2',[[420,1020]])],window=180)
    p2=dict(data['plans'][0],plan='P2',unit='卷取',orders=[order('B',[step(duration=180,split=False,change=False)])])
    data['plans'].append(p2)
    original=e.solve(data,seconds=2,mode='shift')['options'][0]
    before=sorted(original['rows'],key=lambda r:r['order'])
    data.update(stage='executing',now=570,published_rows=before,published_briefings=[],
                actual_rows=prefix(before,570))
    task=dict(worker=before[0]['crew']['钳工'][0],order='R',step='抢修',trade='钳工',plant='热轧',unit='精轧',
              equipment='设备-A',begin=570,finish=630)
    return data,dict(snapshot_confirmed=True,assignment=[task],max_extension={'P1':90,'P2':0})
