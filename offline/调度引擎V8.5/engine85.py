"""V8.5. Search adaptive loan limits, certify actual people and compare feasible rosters."""
from collections import Counter,defaultdict
from copy import deepcopy
from pathlib import Path
from math import isfinite,ceil
from time import perf_counter as now
import sys
from allocator85 import Allocator, HOME, v, sample


def audit(raw,sol,limit=None,edges=()):
    """Replay every candidate on original contracts. Do not accept the optimizer's totals."""
    z=v.check_joint(raw,sol,'unit' if limit==0 else 'company',edges)
    firms={w['id']:w['company'] for w in raw['workers']}
    assigned={o['id']:o['company'] for p in raw['plans'] for o in p['orders']}
    daily=lambda events:Counter((e['worker'],e['order'],e['begin'],e['finish']) for e in events if e.get('locked'))
    events=z['timeline']['events']
    v.require(daily(events)==daily(raw.get('events',[])),'日修占用变更')
    active=[e for e in events if not e.get('locked') and e['kind']!='busy']
    jobs=[e for e in active if e['kind']=='work' and e['order'] in assigned]
    blocked={w['id'] for w in raw['workers'] if w.get('reserve') or w.get('simulated') or not w.get('dispatchable',True)}
    v.require(all(e['worker'] not in blocked for e in jobs),'派入保驾、模拟或停用人员')
    loans=[e for e in jobs if firms[e['worker']]!=assigned[e['order']]]
    people={e['worker'] for e in jobs}
    who=sorted({e['worker'] for e in loans})
    v.require(limit is None or len(who)<=limit,'超过跨单位人员上限')
    v.require(len(people)==z['people'] and set(z['selected'])==set(assigned),'人或单量不符')
    duration=lambda events:sum(e['finish']-e['begin'] for e in events)
    labor=sum(s['minutes']*sum(s['crew'].values()) for p in raw['plans'] for o in p['orders'] for s in o['steps'])
    v.require(duration(jobs)==labor,'施工人分不符')
    totals=z['timeline']['totals']
    return dict(loans=len(who),borrowed=who,loanPeak=v.peak(loans),loanWork=duration(loans),
                people=len(people),peak=v.peak(jobs),work=labor,count=len(assigned),
                travel=totals['transfer'],brief=totals['briefing'],
                overtime=sum(e['overtime_minutes'] for e in active),
                stop=z['stop_minutes'],finish=max(z['resume'].values()),resume=z['resume'])


def cost(m,prices,begins):
    if not prices:
        return None
    if not isinstance(prices,dict) or set(prices)-{'person','loan','overtime','travel','stop'}:
        raise ValueError('费用字段应为 person loan overtime travel stop')
    stops=prices.get('stop',{})
    if not isinstance(stops,dict) or set(stops)-set(begins):
        raise ValueError('停机价格按计划号填写')
    values=[v for k,v in prices.items() if k!='stop']+list(stops.values())
    if any(type(x) not in (int,float) or not isfinite(x) or x<0 for x in values):
        raise ValueError('须提供非负的有限单价')
    if not any(values):
        return None
    charge=sum((m['resume'][p]-begins[p])*fee for p,fee in stops.items())
    return round((charge+m['travel']*prices.get('travel',0)+m['overtime']*prices.get('overtime',0))/60+
                 m['people']*prices.get('person',0)+m['loans']*prices.get('loan',0),2)


def choose(options,begins,prices=None,limit=None):
    """Find the least cooperation for the shortest stoppage; also retain the curve's knee."""
    if limit is not None and (type(limit)!=int or limit<0):
        raise ValueError('借调上限须为非负整数')
    rows=[r for r in options if limit is None or r['m']['loans']<=limit]
    if not rows:
        return dict(choices={},curve=[],frontier=[],estimates={})
    def speed(r):
        m=r['m']
        return (m['stop'],m['finish'],m['loans'],m['overtime']+m['travel']+m['people']*30,m['people'])
    def key(r):
        m=r['m']
        return tuple(m[k] for k in ('stop','finish','loans','people','overtime','travel','peak'))
    keys=[key(x) for x in rows]
    front=[r for r,k in zip(rows,keys) if not any(v!=k and all(a<=b for a,b in zip(v,k)) for v in keys)]
    fastest=min(front,key=speed)
    tight=[r for r in front if speed(r)[:2]==speed(fastest)[:2]]
    nomination={'fast':fastest, 'staff':min(tight,key=lambda r:(r['m']['people'],speed(r))),
                'hours':min(tight,key=lambda r:(r['m']['overtime']+r['m']['travel'],speed(r)))}
    curve=[]
    for n in sorted({r['m']['loans'] for r in front}):
        best=min((r for r in front if r['m']['loans']<=n),key=speed)
        if not curve or best['id']!=curve[-1]['id']:
            curve.append(best)
    if curve[0]['m']['loans']==0:
        nomination['unit']=curve[0]
    lo,hi=curve[0]['m'],curve[-1]['m']
    def gain(r):
        m=r['m']
        return ((lo['stop']-m['stop'])/max(1,lo['stop']-hi['stop'])-
                (m['loans']-lo['loans'])/max(1,hi['loans']-lo['loans']))
    nomination['bend']=max(curve,key=lambda r:(gain(r),-r['m']['loans']))
    estimates={r['id']:cost(r['m'],prices,begins) for r in rows}
    if estimates[fastest['id']] is not None:
        # Unit-specific stop prices can reverse a dominance based on the sum.
        nomination['cost']=min(rows,key=lambda r:(estimates[r['id']],speed(r)))
    return dict(choices={k:r['id'] for k,r in nomination.items()},
                curve=[r['id'] for r in curve],frontier=[r['id'] for r in front],estimates=estimates)


def solve(data,seconds=60,seed=113,cap=None,edges=(),prices=None,history=None,progress=None):
    if type(seconds) not in (int,float) or not isfinite(seconds) or seconds<=0 or type(seed)!=int:
        raise ValueError('预算与随机种子不合法')
    start=now()
    end=start+seconds
    s=Allocator(data,seed,edges)
    if cap is not None and (type(cap)!=int or cap<0):
        raise ValueError('借调上限须为非负整数')
    maximum=min(cap,s.n) if cap is not None else s.n
    meta=dict(version='8.5',budget=seconds,seed=seed,limit=maximum,source=v.stamp(data),edges=list(edges),
              lower=s.lower,earliest=dict(s.minend),begins=s.starts,roster=s.n,orders=len(s.orders),
              steps=len(s.jobs),trace=[],first=None,options=[],status='unknown',minimum_borrowers_proven=False)
    records=meta['options']
    seen=set()
    def left():
        return end-now()
    def quick(sol):
        people=set()
        loans=set()
        resume=Counter()
        for r in sol['rows']:
            o=r['order']
            p=s.machines[o]
            resume[p['plan']]=max(resume[p['plan']],r['finish']+p['restart'])
            for ids in r['crew'].values():
                for w in ids:
                    people.add(w)
                    if s.workers[s.who[w]]['company']!=s.orders[o]['company']:
                        loans.add(w)
        return (sum(resume.values())-sum(s.starts.values()),max(resume.values()),len(loans),len(people))
    def log(phase,n,state,**more):
        meta['trace'].append(dict(phase=phase,limit=n,status=state,at=round(now()-start,3),**more))
        if progress:
            progress(meta['trace'][-1])
    def submit(sol,n,phase):
        if not sol or left()<=0:
            return None
        pair=dict(rows=sol['rows'],briefings=sol['briefings'])
        key=v.stamp(pair)
        if key in seen:
            log(phase,n,'duplicate')
            return None
        try:
            m=audit(data,pair,n,edges)
            v.require(m['stop']>=s.lower,'低于依赖链下界')
        except (ValueError,KeyError,TypeError,IndexError) as exc:
            log(phase,n,'rejected',why=str(exc)[:160])
            return None
        if left()<0:
            log(phase,n,'timeout')
            return None
        seen.add(key)
        t=round(now()-start,4)
        r=dict(id='S%02d'%(len(records)+1),m=m,cap=n,phase=phase,at=t,**pair)
        records.append(r)
        if meta['first'] is None:
            meta['first']=t
        log(phase,n,'verified',id=r['id'],stop=m['stop'],people=m['people'],loans=m['loans'])
        return r
    blockers=[]
    def attempt(n,phase,tries,delay=0):
        pool=[]
        for k in range(tries):
            if left()<=.12:
                break
            sol,why=s.build(n,k,seed+k,end-.05,delay)
            if sol:
                pool.append((quick(sol),k,sol))
            else:
                if n==0 and not delay:
                    oid=why.split('/')[0]
                    if oid in s.orders:
                        g=s.groups.get(oid)
                        if g is None:
                            pair=(s.machines[oid]['plan'],s.orders[oid]['team'])
                            g=pair if pair in s.talks else None
                        if g and g not in blockers:
                            blockers.append(g)
                log(phase,n,'unfilled',why=why)
        for _,_,sol in sorted(pool):
            r=submit(sol,n,phase)
            if r:
                return r
        return None
    def small(n,phase):
        # Compact CP booking of scarce grades when the fast route does not find a solution.
        if len(s.jobs)>900 or left()<.35:
            return None
        sys.path.insert(0,str(HOME.parent/'V84-借调测算'))
        from limited import Capped
        if any(len(t['crew'])>1 for t in s.jobs.values()):
            return None
        c=Capped(data,n)
        if edges:
            from joint84 import Schedule
            Schedule.__init__(c,data,'company' if n else 'unit',edges)
        candidates=[]
        for i,offset in enumerate(c.releases()):
            if left()<=.2:
                break
            reserve,st=c.reserve(seed+i,end-.12,delays=offset)
            if not reserve:
                continue
            for k in range(3):
                if left()<=.18:
                    break
                c.fee=(120,15,190)[k]
                z,reason=c.fill(reserve,seed-113+k,end-.14,k)
                if z:
                    sol=dict(rows=z[0],briefings=z[1])
                    candidates.append((quick(sol),len(candidates),sol))
            if candidates and (min(candidates)[0][0]==s.lower or i>=1):
                break
        for _,_,sol in sorted(candidates):
            r=submit(sol,n,phase+' · 稀缺岗')
            if r:
                return r
        return None
    def optimize():
        if history:
            for h in history:
                if left()<=0:
                    break
                try:
                    if quick(h)[2]<=maximum:
                        submit(h,maximum,'历史复核')
                except (ValueError,KeyError,TypeError,IndexError):
                    log('历史复核',maximum,'rejected')
        unit=attempt(0,'单位自排',4)
        if not unit or unit['m']['stop']>s.lower:
            for g in blockers:
                if left()<=.15:
                    break
                shifted=attempt(0,'交底错峰 '+str(g[0])+' '+str(g[1]),2,{g:1})
                if shifted and (not unit or shifted['m']['stop']<unit['m']['stop']):
                    unit=shifted
                if unit and unit['m']['stop']==s.lower:
                    break
        if not unit:
            unit=attempt(0,'班次错峰',3,1)
        if not unit:
            unit=small(0,'单位自排')
        if maximum==0:
            return
        wide=attempt(maximum,'开放试排',4)
        if not wide:
            wide=small(maximum,'开放试排')
        # Use the observed distinct loan pool, not a predetermined number.
        hi=wide['m']['loans'] if wide else min(maximum,max(1,ceil(len(s.orders)**.5)))
        observed=max([r['m']['loans'] for r in records]+[hi])
        top=min(maximum,max(1,observed))
        meta['pilot']=dict(actual=hi,search_ceiling=top)
        scarce=(len(s.jobs)<=900 and not wide) or (wide is not None and '稀缺岗' in wide['phase'])
        levels={1,top}
        k=1
        while k<top:
            levels.add(k)
            k*=2
        for n in sorted(levels):
            if left()<.12:
                break
            if n==maximum and wide:
                continue
            trial=attempt(n,'自动分档',2 if scarce else 3)
            if not trial and scarce:
                small(n,'自动分档')
        # Bisect around improvements, retaining all lower-cap witnesses.
        tested={a['limit'] for a in meta['trace']}
        for _ in range(4):
            if not records or left()<.2:
                break
            best=min(records,key=lambda r:(r['m']['stop'],r['m']['finish'],r['m']['loans']))
            high=best['m']['loans']
            bottom=max([a for a in tested if a<high]+[0])
            if high-bottom<=1:
                break
            n=(high+bottom)//2
            tested.add(n)
            trial=attempt(n,'临界细分',4)
            if not trial and scarce:
                small(n,'临界细分')
    def targeted():
        """Use graph bounds to coordinate scarce grades before improving assignments."""
        if len(s.jobs)>900 or not records or left()<2 or not maximum:
            return
        if any(len(t['crew'])>1 for t in s.jobs.values()):
            return
        from limited import Capped
        from joint84 import Schedule
        high=min(records,key=lambda x:(x['m']['stop'],x['m']['loans']))['m']['loans']
        if not high:
            return
        # Narrow the interval between no assistance and the best valid witness.
        low=0
        for round_no in range(4):
            if high-low<=1 or left()<2:
                break
            n=(low+high)//2
            c=Capped(data,n)
            if edges:
                Schedule.__init__(c,data,'company',edges)
            for j in c.topo:
                p=c.plans[j[0]]
                c.late[j]=min(c.late[j],s.minend[p['plan']]-p['restart']-c.length[j])
            for j in reversed(c.topo):
                for a in c.pred[j]:
                    c.late[a]=min(c.late[a],c.late[j]-c.length[a])
            found=None
            for i in range(3):
                if left()<=.3:
                    break
                reserve,state=c.reserve(seed+i,end-.22)
                if not reserve:
                    continue
                for k in range(10):
                    if left()<.2:
                        break
                    c.fee=(350,150,85,60)[(i+k)%4]
                    pair,reason=c.fill(reserve,seed+23*i+k,end-.14,k%3)
                    if pair:
                        found=submit(dict(rows=pair[0],briefings=pair[1]),n,'工期下界探测')
                        if found:
                            break
                if found:
                    break
            if not found:
                log('工期下界探测',n,'unknown')
                low=n
            else:
                high=found['m']['loans']

    try:
        if len(s.jobs)<=900 and str(HOME.parent/'V84-借调测算') not in sys.path:
            sys.path.insert(0,str(HOME.parent/'V84-借调测算'))
        optimize()
        targeted()
        original=list(records)
        ordered=sorted(original,key=lambda r:(r['m']['stop'],r['m']['loans']))
        if original:
            # Every feasible envelope may reuse a solution with fewer loans.
            baseline=min(original,key=lambda r:(r['m']['loans'],r['m']['stop']))
            if baseline not in ordered[:2]:
                ordered.insert(1,ordered.pop(ordered.index(baseline)))
        for mode,weights in [('平衡换人',(55,50,1,1)),('压减借调',(45,1200,1,1)),
                             ('精简投入',(240,65,1,1)),('降低加班转场',(12,12,2,1))]:
            for old in ordered:
                if left()<.3:
                    raise TimeoutError
                n=old['m']['loans']
                if mode=='压减借调' and n==0:
                    continue
                z=s.compact(old,n,weights,end-.12,seed)
                if z:
                    submit(z,n,mode)
        if len(s.jobs)<=900 and records and left()>1 and all(len(t['crew'])<=1 for t in s.jobs.values()):
            import pair85
            winners=sorted(original,key=lambda r:(r['m']['stop'],r['m']['loans'],r['m']['people']))
            for mode in ('balanced','labor','lean'):
                for old in winners[:2]:
                    if left()<1:
                        raise TimeoutError
                    try:
                        z=pair85.run(data,old,end-.2,seed=seed,mode=mode,passes=5,verbose=False)
                    except ValueError as exc:
                        log('固定时刻组合换人 '+mode,old['m']['loans'],'rejected',why=str(exc)[:160])
                        continue
                    if z:
                        submit(z,old['m']['loans'],'固定时刻组合换人 '+mode)
    except TimeoutError:
        log('限时',maximum,'timeout')
    finally:
        s.close()
    selected=choose(records,s.starts,prices,maximum)
    meta.update(**selected,elapsed=round(now()-start,4),status='feasible' if records else 'unknown',
                lower_attained=any(r['m']['stop']==s.lower for r in records))
    return meta
