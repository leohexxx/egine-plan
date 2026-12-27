"""One entry point for short-window V8.5 and shift-aware, multi-day rosters."""
from collections import defaultdict,Counter
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from math import isfinite
from graphlib import TopologicalSorter
import sys, random

HOME=Path(__file__).resolve().parent
sys.path.insert(0,str(HOME.parent/'调度引擎V8.5'))
import engine85 as base
from engine85 import v
from planner.dispatch import Builder,prepare,validate_dispatch,SearchDeadline
from planner.protection import _policy_errors, _executing
from planner.timeline import _merge,_calendars
from planner.calendar_policy import apply_calendars
from planner.intake import inspect_plan
from planner import timeline as tl

DAY=1440

def windows(slots,first,days):
    """Each pair is minutes from midnight. e.g. 20:00..04:00 ends on the next day."""
    out=[]
    for a,b in slots:
        if not (type(a)==type(b)==int and 0<=a<DAY and 0<=b<=DAY and a!=b):
            raise ValueError('班次时段必须提供有效的分钟数')
        for day in range(first,first+days):
            out.append([day*DAY+a,day*DAY+b+(DAY if b<a else 0)])
    return sorted(out)


def normalize(raw):
    data=deepcopy(raw)
    if _executing(data):
        raise ValueError('已开工，仅允许核实，禁止自动重排')
    if data.get('patches') or data.get('decisions'):
        raise ValueError('请使用 review86 的确认流程生成试算副本')
    if data.get('shift_templates86'):
        templates=data['shift_templates86']
        start=min(p['begin'] for p in data['plans'])//DAY
        end=max((p['begin']+p['window']-1)//DAY for p in data['plans'])
        for w in data['workers']:
            opts=w.pop('roster86',None)
            if opts is None:
                continue
            if 'shifts' in w or 'normal' in w or not opts:
                raise ValueError('重复或空白班次来源')
            w['shifts']={}
            for name in opts:
                if name not in templates:
                    raise ValueError('无对应班次模板 '+str(name))
                w['shifts'][name]=windows(templates[name],start-1,end-start+2)
    for w in data['workers']:
        if w.get('simulated'):
            raise ValueError('模拟人员不得用于实排')
    ids=[w['id'] for w in data['workers']]
    if len(ids)!=len(set(ids)) or not ids:
        raise ValueError('工号缺失或重复')
    return v.adaptive.context(data)


def edge_keys(edges,steps):
    links=[]
    for e in edges:
        k=(e['from'],e['end'])
        j=(e['to'],e['start'])
        if j not in steps or k not in steps:
            raise ValueError('追加工序依赖不存在')
        links.append((k,j))
    return links


def return_trips(clock,staff,rules):
    """An incoming worker returning to the same task after rest also needs time to arrive.
    Preserve the normal same-site exemption for consecutive work. Never charge a trip twice.
    """
    if not clock['ok']:
        return clock
    previous={}
    existing={(e['worker'],e['finish']) for e in clock['events'] if e['kind']=='transfer'}
    additions=defaultdict(list)
    for e in clock['events']:
        wid=e['worker']
        if (e['kind']=='work' and e.get('handover') and (wid,e['begin']) not in existing
                and e['begin']-previous.get(wid,e['begin'])>=rules['rest']):
            mins=rules.get('handover',rules['transfer'][0])
            if mins<=0:
                raise ValueError('接班提前量未提供')
            additions[wid].append(dict(e,begin=e['begin']-mins,finish=e['begin'],tier='handover',
                                       kind='transfer',from_order=None))
        previous[wid]=e['finish']
    if not additions:
        return clock
    night=tl._check_rules(rules)
    for e in clock['events']:
        if e['worker'] in additions:
            additions[e['worker']].append(e)
    for wid,events in additions.items():
        events.sort(key=lambda e:e['begin'])
        old=clock['workers'][wid]
        new=tl._worker_report(staff[wid],events,rules,night,clock['errors'])
        for k in tl.KEYS:
            clock['totals'][k]+=new['totals'][k]-old['totals'][k]
        clock['workers'][wid]=new
    clock['events']=[e for e in clock['events'] if e['worker'] not in additions]
    clock['events'].extend(e for events in additions.values() for e in events)
    clock['events'].sort(key=lambda e:(e['begin'],e['worker']))
    clock['curves']=list(tl._curves(clock['events']))
    clock['ok']=not clock['errors']
    return clock


class ShiftSearch(Builder):
    """Build an entire roster on one continuous clock, with a real support pool."""
    def __init__(self,d,limit,edges,until,seed,mode,grouped):
        super().__init__(d,'unit' if not limit else 'company',deadline=until)
        self.limit=limit
        self.loans=set()
        self.split_groups=grouped
        self.mode=mode
        self.reason=None
        self.seed=seed
        self.rng=random.Random(seed)
        for k,j in edge_keys(edges,self.steps):
            self.pred[j].add(k)
        self.topo=list(TopologicalSorter({k:sorted(self.pred[k]) for k in self.steps}).static_order())
        for w,x in self.staff.items():
            if w not in self.calendars:
                slots=[(a+shift,b+shift) for _,norm,ot,shift in _calendars(x) for a,b in norm]
                self.calendars[w]=_merge(slots+list(x.get('overtime',[])),'班次')
        self.pool={t:[w for w in people if self.staff[w].get('dispatchable',True)]
                   for t,people in self.by_trade.items()}
        if mode=='逆序':
            self.sequence={k:-i for k,i in self.sequence.items()}
        if mode=='轮换':
            ids=list(self.orders)
            self.rng.shuffle(ids)
            self.sequence=dict(zip(ids,range(len(ids))))

    def _cal(self,wid,new):
        # Merge only contiguous slices of the same tentative job. Retain its first handover.
        chunks=[]
        for r in new:
            if (chunks and r['kind']=='work' and chunks[-1]['kind']=='work'
                    and not r.get('handover') and r['begin']==chunks[-1]['finish']
                    and (r['order'],r['step'])==(chunks[-1]['order'],chunks[-1]['step'])):
                chunks[-1]['finish']=r['finish']
            else:
                chunks.append(dict(r))
        return return_trips(super()._cal(wid,chunks),self.staff,self.case['rules'])

    def _try_orders(self,group):
        previous=set(self.loans)
        if super()._try_orders(group):
            return True
        self.loans=previous
        return False

    def _try_step(self,key,ready):
        step=self.steps[key]
        order=self.orders[key[0]]
        target=order['company']
        first=max(ready,step.get('earliest',ready),self.plans[key[0]]['begin']+self.plans[key[0]]['delivery']+order.get('briefing',0))
        remaining=self.limit-len(self.loans)
        start=len(self.rows)
        self.by_trade=defaultdict(list)
        p=self.plans[key[0]]
        close=min(step.get('latest_finish',10**12),p['begin']+p['window']-p['restart'])
        strict=not step.get('change',True) and not step.get('split',True)
        for tr in step['crew']:
            pool=self.pool.get(tr,[])
            eligible=[]
            for wid in pool:
                person=self.staff[wid]
                if person['company']!=target and not remaining and wid not in self.loans:
                    continue
                if strict:
                    if not any(min(close,y)-max(first,x)>=step['minutes'] for x,y in self.calendars[wid]):
                        continue
                    if close-first==step['minutes'] and self._blocked(wid,first,close):
                        continue
                eligible.append(wid)
            if self.mode=='轮换':
                self.rng.shuffle(eligible)
            if self.mode=='均衡':
                eligible.sort(key=lambda w:(self.worked[w],w))
            elif self.mode=='精简':
                eligible.sort(key=lambda w:(not self.worked[w],-self.worked[w]))
            eligible.sort(key=lambda w:w not in self.loans and self.staff[w]['company']!=target)
            self.by_trade[tr]=eligible
        ok=super()._try_step(key,ready)
        if not ok:
            self.reason='/'.join(key)+' 未在可用时段内配齐合格人手'
            return False
        new={w for r in self.rows[start:] for ids in r['crew'].values() for w in ids
             if self.staff[w]['company']!=target}
        self.loans.update(new)
        if len(self.loans)>self.limit:
            self.reason='/'.join(key)+' 借调人数超过本档上限'
            return False
        return True


def _metrics(d,rows,briefings,limit,edges=(),fixed=True):
    complete=[]
    orders,plans,steps,required,defects,_,_=prepare(d,completed=complete)
    v.require(not defects,str(defects))
    done=defaultdict(list)
    for row in rows:
        done[row['order'],row['step']].append(row)
    actual={k[0] for k in done}
    v.require((set(steps)==set(done) if fixed else required<=actual<=set(orders)),'固定清单或必做项不完整')
    for k,j in edge_keys(edges,steps):
        if j in done:
            v.require(done[k] and max(t['finish'] for t in done[k])<=min(t['begin'] for t in done[j]),'追加搭接错误')
    checked=validate_dispatch(d,rows,briefings,'unit' if limit==0 else 'company')
    errors=checked['errors']+checked['defects']+checked['timeline']['warnings']+_policy_errors(d,rows,briefings)
    v.require(not errors,str(errors[:4]))
    v.require(checked.get('constraints_verified',True),'外部或设备条件待确认')
    team={w['id']:w for w in d['workers']}
    clock=return_trips(checked['timeline'],team,d['rules'])
    v.require(clock['ok'],str(clock['errors'][:3]))
    jobs=[e for e in clock['events'] if e['kind']=='work' and e.get('order') in orders and not e.get('locked')]
    people={e['worker'] for e in jobs}
    v.require(all(team[w].get('dispatchable',True) and not team[w].get('reserve') for w in people),'禁用人员')
    loanjobs=[e for e in jobs if team[e['worker']]['company']!=orders[e['order']]['company']]
    loans={e['worker'] for e in loanjobs}
    v.require(len(loans)<=limit,'借调超限')
    amount=lambda events:sum(e['finish']-e['begin'] for e in events)
    v.require(amount(jobs)==sum(s['minutes']*sum(s['crew'].values()) for k,s in steps.items() if k[0] in actual),'施工人分不守恒')
    resume={p['plan']:p['begin']+p['delivery']+p['restart'] for p in d['plans']}
    for r in rows:
        p=plans[r['order']]
        resume[p['plan']]=max(resume[p['plan']],r['finish']+p['restart'])
    for p in d['plans']:
        v.require(resume[p['plan']]<=p['begin']+p['window'],'超停机窗口')
    active=[e for e in clock['events'] if (not e.get('locked') or e['kind']=='transfer') and e['kind']!='busy']
    trips=[e for e in active if e['kind']=='transfer']
    by_trade=defaultdict(list)
    for e in jobs:
        by_trade[e['trade']].append(e)
    m=dict(loans=len(loans),borrowed=sorted(loans),loanPeak=v.peak(loanjobs),loanWork=amount(loanjobs),
           people=len(people),peak=v.peak(jobs),work=amount(jobs),count=len(actual),travel=clock['totals']['transfer'],
           brief=clock['totals']['briefing'],overtime=sum(e['overtime_minutes'] for e in active),
           stop=sum(resume[p['plan']]-p['begin'] for p in d['plans']),finish=max(resume.values()),resume=resume,
           night=sum(e['night_minutes'] for e in active),wait=clock['totals']['wait'],
           splits=checked['splits'],changes=checked['replacements'],handover=amount(e for e in trips if e.get('handover')),
           tradePeak={k:v.peak(events) for k,events in by_trade.items()},
           shifts={w:r['shift'] for w,r in clock['workers'].items() if w in people},
           levels=[sum(orders[o]['priority']==lvl for o in actual) for lvl in ('P0','P1','P2')])
    previous=d.get('published_rows',[])
    def stamped(items):
        index=defaultdict(list)
        for row in items:
            index[row['order'],row['step']].append((row['begin'],row['finish'],
                sorted((t,sorted(ids)) for t,ids in row['crew'].items())))
        return {k:sorted(x) for k,x in index.items()}
    old=stamped(previous)
    new=stamped(rows)
    m['revised']=sum(new.get(k)!=val for k,val in old.items())
    m['postponed']=sorted(set(orders)-actual)
    return m,clock,complete


def audit(raw,rows,briefings,limit=None,edges=(),fixed=True):
    return _metrics(normalize(raw),rows,briefings,len(raw['workers']) if limit is None else limit,edges,fixed)


def _advanced(d):
    if any(k in d for k in ['shift_templates86','external','locks','published_rows','issued','stage','company_calendars']):
        return True
    if any(any(k in w for k in ('shifts','shift_flex','available','busy','rest_periods')) for w in d['workers']):
        return True
    if any(e.get('kind')=='wait' for e in d.get('events',())):
        return True
    for p in d['plans']:
        if (p['begin']//DAY!=(p['begin']+p['window']-1)//DAY or p.get('mutex') or p.get('allow_split_briefing')
                or p.get('key_unit') or p.get('allow_night') is False and (p['begin']%DAY<360 or p['begin']%DAY+p['window']>1320)):
            return True
        for o in p['orders']:
            if o.get('pre_completed') or o.get('has_briefing') or any(
                    s.get('pre_completed') or s.get('kind')=='briefing' or s.get('minutes',0)>d['rules']['max_work']
                    for s in o['steps']):
                return True
    return False


def solve(data,seconds=60,seed=113,cap=None,edges=(),prices=None,history=None,
          mode='auto',fixed=True,tolerance=0,weights=None):
    """Ordinary short cases can use the V8.5 accelerator. All other jobs share a continuous timeline."""
    if (type(seconds) not in (int,float) or not isfinite(seconds) or seconds<=0 or type(seed)!=int
            or type(tolerance)!=int or tolerance<0 or mode not in ('auto','shift')
            or cap is not None and (type(cap)!=int or cap<0)):
        raise ValueError('预算、种子、容差、模式或借调上限错误')
    penalty={'changes':30,'splits':30,'travel':1,'overtime':1,'loans':30,'people':15,'revised':60}
    if weights is not None:
        if not isinstance(weights,dict) or set(weights)-penalty.keys() or any(type(x) not in (int,float) or not isfinite(x) or x<0 for x in weights.values()):
            raise ValueError('无效权重')
        penalty.update(weights)
    start=perf_counter()
    until=start+seconds
    d=normalize(data)
    limit=min(len(d['workers']),cap if cap is not None else len(d['workers']))
    if mode=='auto' and fixed and not weights and not tolerance and not _advanced(data) and all(e.get('locked') and e['finish']<=min(p['begin'] for p in data['plans']) for e in data.get('events',[])) and sum(len(p['orders']) for p in data['plans'])>=80:
        quick=base.solve(data,seconds=seconds*.8,cap=cap,seed=seed,edges=edges,prices=prices,history=history)
        if quick['options']:
            quick.update(route='V8.5 整段加速',version='8.6')
            return quick
    meta=dict(version='8.6',route='连续时间轴',source=v.stamp(data),fixed=fixed,limit=limit,
              choices={},options=[],trace=[],status='unknown',budget=seconds,first=None,
              begins={p['plan']:p['begin'] for p in d['plans']},seed=seed,edges=list(edges),
              tolerance=tolerance,weights=penalty,minimum_borrowers_proven=False)
    seen=set()
    def log(tag,n,state,reason=''):
        meta['trace'].append(dict(phase=tag,cap=n,status=state,reason=reason,at=round(perf_counter()-start,4)))
    def keep(rows,talks,n,phase):
        code=v.stamp([rows,talks])
        if code in seen:
            log(phase,n,'duplicate')
            return
        m,clock,completed=_metrics(d,rows,talks,n,edges,fixed)
        if perf_counter()>until:
            raise SearchDeadline()
        seen.add(code)
        now=round(perf_counter()-start,4)
        if meta['first'] is None:
            meta['first']=now
        item=dict(id='M%02d'%(1+len(meta['options'])),m=m,phase=phase,cap=n,at=now,rows=rows,
                  briefings=talks,prepared=completed)
        meta['options'].append(item)
        log(phase,n,'verified',item['id'])
        return item

    def single(n,policy,grouped=False):
        if perf_counter()>=until:
            raise SearchDeadline()
        phase=policy+(' · 分批交底' if grouped else '')
        b=ShiftSearch(d,n,edges,until,seed,policy,grouped)
        if b.defects:
            meta['issues']=b.defects
            log(phase,n,'invalid',str(b.defects[:3]))
            return
        if fixed:
            b.required.update(b.orders)
        elif edges:
            raise ValueError('选单模式请将硬依赖写入 requires 以便递归保护')
        if not b.orders:
            meta['issues']=['无待排工序']
            return
        result=b.run()
        if not result:
            log(phase,n,'unfilled',b.reason or '未完成全部必做项')
            return
        try:
            return keep(result[0],result[1],n,phase)
        except ValueError as exc:
            log(phase,n,'rejected',str(exc)[:300])

    batch=any(p.get('allow_split_briefing') for p in d['plans'])
    def attempt(n,policy):
        r=single(n,policy)
        if not r and batch and any(o.get('briefing') or o.get('has_briefing') for p in d['plans'] for o in p['orders']):
            r=single(n,policy,True)
        return r
    try:
        for h in history or []:
            if perf_counter()>=until:
                raise SearchDeadline()
            if h.get('source') and h['source']!=meta['source']:
                log('历史复验',limit,'rejected','输入指纹不同')
                continue
            try:
                keep(h['rows'],h['briefings'],limit,'历史复验')
            except (ValueError,KeyError,TypeError,IndexError) as exc:
                log('历史复验',limit,'rejected',str(exc)[:160])
        unit=attempt(0,'单位自排')
        multiple=len({w['company'] for w in d['workers']}|{o['company'] for p in d['plans'] for o in p['orders']})>1
        if not meta.get('issues'):
            top=limit if multiple else 0
            if top:
                open_trial=attempt(top,'开放支援')
                observed=max([r['m']['loans'] for r in meta['options']]+[0])
                lvl=1
                while lvl<observed:
                    attempt(lvl,'实借分档')
                    lvl*=2
                if 0<observed<top and observed>=3:
                    attempt(observed-1,'临界分档')
            for choice in ['均衡','精简','逆序','轮换']:
                attempt(top,choice)
                if top and unit and choice in ('逆序','精简'):
                    attempt(0,choice)
    except SearchDeadline:
        log('预算',limit,'timeout')
    if meta['options']:
        levels=max(r['m']['levels'] for r in meta['options'])
        pool=[r for r in meta['options'] if r['m']['levels']==levels]
        selected=base.choose(pool,meta['begins'],prices,limit)
        primary=min(r['m']['stop'] for r in pool)
        def tie(r):
            m=r['m']
            return (sum(m[k]*w for k,w in penalty.items()),m['stop'],m['finish'],m['loans'])
        balance=min((r for r in pool if r['m']['stop']<=primary+tolerance),key=tie)
        selected['choices']['balanced']=balance['id']
        selected['choices']['overtime']=min(pool,key=lambda x:(x['m']['overtime'],x['m']['stop'],tie(x)))['id']
        meta.update(status='feasible',**selected)
    elif meta.get('issues'):
        meta['status']='review'
    meta['elapsed']=round(perf_counter()-start,4)
    return meta
