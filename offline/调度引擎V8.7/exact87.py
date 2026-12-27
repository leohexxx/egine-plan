"""Exact grid search with independent replay, plus integer resource certificates for large fixed lists."""
from __future__ import annotations
from collections import Counter,defaultdict
from graphlib import TopologicalSorter
from math import ceil,isfinite
from time import perf_counter
import csv,sys
import bridge87
from bridge87 import engine86 as en,v,HOME,OLD
from planner.qualification import qualified,certified
from planner.timeline import _calendars
from ortools.sat.python import cp_model

E=HOME/'evidence/精确'

def _shape(case):
    d=en.normalize(case)
    done=[]
    orders,plans,steps,required,defects,pred,_=en.prepare(d,completed=done)
    if defects or done or not steps or not orders:
        raise ValueError('需完整、已清洗的非空清单，提前完工项目须先剔除')
    if any(o.get('_briefing_node') for o in orders.values()):
        raise ValueError('显式交底节点未接入本模型')
    if any(d.get(k) for k in ('external','external_before','locks','published_rows','actual_rows','temporary_transfers')):
        raise ValueError('外部条件、锁定和临时调入交由原入口核验')
    return d,orders,plans,steps,required,pred


def _slots(w):
    return en._merge([(a+dt,b+dt) for _,norm,_,dt in _calendars(w) for a,b in norm]+
                     list(w.get('overtime',[])),'人员可用时段')

def _usable(w):
    return not w.get('reserve') and not w.get('simulated') and w.get('dispatchable',True)

def _ranges(plans,steps,pred,finish):
    low,high={},{}
    keys=list(TopologicalSorter({k:sorted(pred[k]) for k in steps}).static_order())
    for k in keys:
        s,p=steps[k],plans[k[0]]
        ready=p['begin']+p['delivery']
        low[k]=max([ready,s.get('earliest',ready)]+[low[h]+steps[h]['minutes'] for h in pred[k]])
        stop=finish[p['plan']]-p['restart']
        high[k]=min(stop,s.get('latest_finish',stop))
    for k in reversed(keys):
        for h in pred[k]:
            high[h]=min(high[h],high[k]-steps[k]['minutes'])
    return low,high

def _horizon(d,requested):
    full={p['plan']:p['begin']+p['window'] for p in d['plans']}
    if requested is None:
        return full
    if not isinstance(requested,dict) or set(requested)!=set(full) or any(
            type(b)!=int or b>full[k] for k,b in requested.items()):
        raise ValueError('复机限制需完整给定，且不得晚于原停机上限')
    return dict(requested)

def _workcap(d,a,b):
    if b-a>1440:
        raise ValueError('本证据仅适用于总作业跨度不超过24小时')
    # Without a qualifying rest one work-round cap applies. Otherwise at least rest minutes are lost.
    r=d['rules']
    return min(b-a,r['rolling'],max(r['max_work'],b-a-r['rest']))

def _market(d,plans,steps,pred,finish):
    """A support function for each person. Dropping travel, locked work & briefing RELAXES the problem."""
    lo,hi=_ranges(plans,steps,pred,finish)
    demand=Counter()
    for j,s in steps.items():
        if lo[j]+s['minutes']>hi[j]:
            raise ValueError('工艺路径已超窗口')
        for tr,n in s['crew'].items():
            g,count=s.get('grades',{}).get(tr,(0,n))
            for level,num in [(g,count),(0,n-count)]:
                if num:
                    demand[(tr,level),lo[j],hi[j],s['minutes']]+=num
    if not demand:
        raise ValueError('无人工工序')
    times=sorted({t for (_,a,b,_) in demand for t in (a,b)})
    periods=list(zip(times,times[1:]))
    cap=_workcap(d,times[0],times[-1])
    roles=sorted({k[0] for k in demand})
    index={r:i for i,r in enumerate(roles)}
    supply=Counter()
    for w in d['workers']:
        if not _usable(w):continue
        calendar=_slots(w)
        valid=tuple(i for i,r in enumerate(roles) if w['trades'].get(r[0],-1)>=r[1])
        minutes=tuple(sum(max(0,min(b,y)-max(a,x)) for x,y in calendar) for a,b in periods)
        if sum(minutes) and valid:
            supply[(valid,minutes)]+=1
    tasks=[(index[role],a,b,duration,n) for (role,a,b,duration),n in sorted(demand.items())]
    return roles,periods,supply,tasks,cap


def _price(market,seconds):
    # LP proposes prices only. The integer check below is authoritative even if the LP is interrupted.
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.optimize import linprog
    roles,periods,supply,tasks,cap=market
    q=len(periods)
    c=[0.]*(q*len(roles))
    ii=[];jj=[];values=[];rhs=[]
    def variable(cost):
        c.append(cost)
        return len(c)-1
    def le(terms,b=0):
        for j,value in terms:
            ii.append(len(rhs));jj.append(j);values.append(value)
        rhs.append(b)
    for role,a,b,duration,n in tasks:
        z=variable(-n*duration)
        for t,(x,y) in enumerate(periods):
            if a<=x<y<=b:
                slack=variable((y-x)*n)
                le([(z,1),(role*q+t,-1),(slack,-1)])
    for (qualified,mins),n in supply.items():
        h=variable(0)
        total=[(h,cap),(variable(n),-1)]
        for t,dur in enumerate(mins):
            if not dur:continue
            slack=variable(0)
            total.append((slack,dur))
            for role in qualified:
                le([(role*q+t,1),(h,-1),(slack,-1)])
        le(total,1)
    sol=linprog(c,A_ub=coo_matrix((values,(ii,jj)),shape=(len(rhs),len(c))).tocsr(),
                b_ub=rhs,bounds=(0.,1.),method='highs',options={'time_limit':float(seconds)})
    if sol.success:
        prices=np.maximum(0,np.rint(sol.x[:q*len(roles)]*10**9)).astype('int64').reshape(-1,q).tolist()
        if any(map(sum,prices)):
            return prices,'LP 建议，整数复核'
    return [[1]*q for _ in roles],'等权保底'


def _integer_bound(market,prices):
    """No floating-point proof. Lower charge on mandatory work and upper capacities on every worker."""
    roles,periods,supply,tasks,cap=market
    if len(prices)!=len(roles) or any(len(row)!=len(periods) or
            any(type(x)!=int or x<0 for x in row) for row in prices):
        raise ValueError('价格维度或取值错误')
    def spend(parts,maximum):
        value=0
        for price,amount in parts:
            minutes=min(amount,maximum)
            value+=price*minutes
            maximum-=minutes
            if maximum==0:break
        return value
    cost=0
    for role,a,b,duration,n in tasks:
        minima=sorted((prices[role][t],y-x) for t,(x,y) in enumerate(periods) if a<=x<y<=b)
        cost+=n*spend(minima,duration)
    limits=[]
    for (eligible,minutes),n in supply.items():
        maxima=sorted(((max(prices[k][t] for k in eligible),count) for t,count in enumerate(minutes)),reverse=True)
        limits.extend([spend(maxima,cap)]*n)
    limits.sort(reverse=True)
    if not cost:
        return dict(lower=0,demand=0,prior=0,enough=0)
    covered=0
    for i,value in enumerate(limits,1):
        if covered+value>=cost:
            return dict(lower=i,demand=cost,prior=covered,enough=covered+value)
        covered+=value
    raise ValueError('全部名册理论容量仍不足以覆盖该范围')


def bound(case,roster,finish=None,seconds=10,prices=None):
    d,o,p,s,_,pred=_shape(case)
    limits=_horizon(d,finish)
    m,_,_=en.audit(case,roster['rows'],roster['briefings'],fixed=True)
    if any(m['resume'][k]>t for k,t in limits.items()):
        raise ValueError('上界班表超过指定截止')
    market=_market(d,p,s,pred,limits)
    if prices is None:
        prices,method=_price(market,seconds)
    else:
        method='给定价格整数重算'
    proof=_integer_bound(market,prices)
    # The required members of a briefing cannot work for more than the remaining window.
    groups=defaultdict(int)
    direct=0
    for k,op in s.items():
        oid=k[0]
        duration=op['minutes']*sum(op['crew'].values())
        direct+=duration
        if o[oid].get('briefing'):
            g=(p[oid]['plan'],o[oid]['team'],o[oid]['briefing'])
            groups[g]+=duration
    plans={x['plan']:x for x in d['plans']}
    bounds=[]
    for (pid,team,b),amount in sorted(groups.items()):
        pl=plans[pid]
        maxspan=limits[pid]-pl['begin']-pl['delivery']-b-pl['restart']
        if maxspan<=0:raise ValueError('无交底后作业窗口')
        bounds.append([pid,team,amount,maxspan,b,(amount+maxspan-1)//maxspan])
    minimum_brief=sum(b*n for _,_,_,_,b,n in bounds)
    a=min(pl['begin']+pl['delivery'] for pl in plans.values())
    last=max(limits[pid]-pl['restart'] for pid,pl in plans.items())
    worker_cap=_workcap(d,a,last)
    if worker_cap<=0 or minimum_brief>m['brief']:
        raise RuntimeError('交底下界错误')
    energy=(direct+minimum_brief+worker_cap-1)//worker_cap
    proof['priced_lower']=proof['lower']
    proof.update(lower=max(proof['lower'],energy),energy_lower=energy,direct=direct,
                 minimum_brief=minimum_brief,worker_cap=worker_cap,groups=bounds)
    if proof['lower']>m['people']:
        raise RuntimeError('上下界矛盾')
    return dict(status='optimal' if proof['lower']==m['people'] else 'bounded',fixed=True,
                source=v.stamp(case),witness=roster.get('id'),upper=m['people'],lower=proof['lower'],
                gap_people=m['people']-proof['lower'],certificate=proof,method=method,
                people_only=True,finish=limits,roles=market[0],periods=market[1],cap_minutes=market[-1],
                prices=prices,levels=m['levels'])


def _exact(case,*,seconds=10,cap=None,fixed=False,seed=113,finish=None,max_literals=100000):
    """Prove a lexicographic optimum by CP bounds plus an independently replayed witness.
    Unmodeled constraints can only relax the problem. An invalid dispatch is excluded in its entirety.
    """
    start=perf_counter()
    if (type(seconds) not in (int,float) or not isfinite(seconds) or seconds<0 or type(seed)!=int
            or type(fixed)!=bool or type(max_literals)!=int or not 1<=max_literals<=500000
            or cap is not None and (type(cap)!=int or cap<0)):
        raise ValueError('精确试算参数错误')
    d,o,p,s,required,pred=_shape(case)
    if any(z.get('briefing') or z.get('has_briefing') for z in o.values()):
        raise ValueError('网格证书不支持交底安排，不能忽略交底直接求解')
    if d.get('resource_mode','off')!='off' or d.get('events'):
        raise ValueError('网格证书不支持设备台账和既有占用')
    full=_horizon(d,finish)
    q=d['tick']
    first=min(a['begin'] for a in d['plans'])
    last=max(full.values())
    wc=_workcap(d,first,last)
    if wc<=0:raise ValueError('截止早于开工')
    ws={w['id']:w for w in d['workers'] if _usable(w)}
    calendar={k:_slots(w) for k,w in ws.items()}
    if any(not w.get('company') for w in ws.values()):
        raise ValueError('缺人员单位')
    info=dict(status='unknown',fixed=fixed,scope='输入 tick 网格，项目可跳过仅限分层模式',
              tick=q,cap=cap,finish=full,stages=[],source=v.stamp(case),witness=None,excluded=0)
    until=start+seconds
    def finish_result(status):
        return dict(info,status=status,elapsed=round(perf_counter()-start,4))
    if seconds==0:return finish_result('unknown')
    model=cp_model.CpModel()
    literals=[]
    def flag():
        if len(literals)>=max_literals:raise ValueError('超过精确网格规模，请改用大样例上下界')
        x=model.new_bool_var('')
        literals.append(x)
        return x
    selected={k:flag() for k in o}
    startvar={k:model.new_int_var(first,last,'') for k in s}
    endvar={k:model.new_int_var(first,last,'') for k in s}
    for k,r in o.items():
        if fixed or k in required:model.add(selected[k]==1)
        for link in r.get('requires',[]):
            model.add(selected[k]<=selected[link['order']])
    working=defaultdict(list)
    people=defaultdict(list)
    loans=defaultdict(list)
    active={}
    assigned={}
    intervals=defaultdict(list)
    for k,op in s.items():
        if perf_counter()>=until:return finish_result('unknown')
        pid=k[0];pl=p[pid];task=o[pid]
        use=selected[pid]
        a=max(pl['begin']+pl['delivery'],op.get('earliest',first))
        b=min(full[pl['plan']]-pl['restart'],op.get('latest_finish',last))
        dur=op['minutes']
        if dur%q:raise ValueError('时长须整除时间步长')
        for h in pred[k]:
            model.add(startvar[k]>=endvar[h]).only_enforce_if(use)
        model.add(endvar[k]>=startvar[k]+dur).only_enforce_if(use)
        if not op.get('split',True) or dur<=d['min_segment'] or op.get('kind')=='wait':
            model.add(endvar[k]==startvar[k]+dur).only_enforce_if(use)
        occ=[];held=defaultdict(list)
        for t in range(ceil(a/q)*q,b-q+1,q):
            on=flag();occ.append(on);active[k,t]=on
            intervals[pid,t].append(on)
            model.add(startvar[k]<=t).only_enforce_if(on)
            model.add(endvar[k]>=t+q).only_enforce_if(on)
            for tr,n in op['crew'].items():
                slots={};assigned[k,t,tr]=slots
                for wid,worker in ws.items():
                    if not any(x<=t and t+q<=y for x,y in calendar[wid]):continue
                    if any(x<t+q and y>t for x,y in worker.get('unavailable',[])):continue
                    if not qualified(worker,tr,t,t+q) or not certified(worker,op.get('certificates',{}).get(tr,[]),t,t+q):continue
                    slot=slots[wid]=flag()
                    working[wid,t].append(slot)
                    people[wid].append(slot)
                    if worker['company']!=task['company']:loans[wid].append(slot)
                    held[wid,tr].append(slot)
                model.add(sum(slots.values())==n*on)
                if tr in op.get('grades',{}):
                    level,count=op['grades'][tr]
                    model.add(sum(x for wid,x in slots.items() if ws[wid]['trades'][tr]>=level)>=count*on)
        model.add(sum(occ)==(dur//q)*use)
        if not op.get('change',True):
            for key,parts in held.items():
                if dur>q:model.add(sum(parts)==(dur//q)*flag())
    for pl in d['plans']:
        for left,right in pl.get('mutex',[]):
            for t in range(ceil(first/q)*q,last,q):
                for one in intervals[left,t]:
                    for two in intervals[right,t]:
                        model.add(one+two<=1)
    for slots in working.values():model.add_at_most_one(slots)
    def unique(group):
        total=[]
        for w,parts in group.items():
            y=flag()
            model.add_max_equality(y,parts)
            total.append(y)
            model.add(q*sum(parts)<=wc*y)
        return sum(total)
    count=unique(people)
    # Redundant aggregated energy cut exposes a rigorous resource bound to the solver.
    demand=sum(op['minutes']*sum(op['crew'].values())*selected[k[0]] for k,op in s.items())
    avail=[min(wc,sum(max(0,min(last,y)-max(first,x)) for x,y in cal))
           for cal in calendar.values()]
    model.add(demand<=max(avail,default=0)*count)
    model.add(demand<=sum(avail))
    if cap is not None:model.add(unique(loans)<=cap)
    def roster(sol):
        out=[]
        rows={}
        for (k,t),bit in active.items():
            if not sol.value(bit):continue
            crew={tr:[w for w,x in assigned[k,t,tr].items() if sol.value(x)] for tr in s[k]['crew']}
            prior=rows.get(k)
            if prior and prior['finish']==t and prior['crew']==crew:
                prior['finish']=t+q
            else:
                r=dict(order=k[0],step=k[1],begin=t,finish=t+q,crew=crew)
                rows[k]=r
                out.append(r)
        return out
    targets=[]
    if not fixed:
        for tier in ('P1','P2'):
            targets.append((tier,sum(selected[k] for k,r in o.items() if r['priority']==tier),True))
    targets.append(('people',count,False))
    for name,objective,maximize in targets:
        if maximize:model.maximize(objective)
        else:model.minimize(objective)
        while True:
            remaining=until-perf_counter()
            if remaining<=0:
                return finish_result('feasible' if info['witness'] else 'unknown')
            solver=cp_model.CpSolver()
            solver.parameters.num_workers=1
            solver.parameters.random_seed=seed
            solver.parameters.max_time_in_seconds=remaining
            state=solver.solve(model)
            if state==cp_model.INFEASIBLE:
                if info['witness']:raise RuntimeError('已有班表与失败状态矛盾')
                return finish_result('infeasible_on_grid')
            if state==cp_model.MODEL_INVALID:raise RuntimeError(solver.response_stats())
            if state not in (cp_model.FEASIBLE,cp_model.OPTIMAL):
                return finish_result('feasible' if info['witness'] else 'unknown')
            rows=roster(solver)
            try:
                m,_,_=en.audit(case,rows,[],cap,fixed=fixed)
            except ValueError as exc:
                info['excluded']+=1
                info['last_rejection']=str(exc)[:200]
                model.add_bool_or([x.Not() if solver.value(x) else x for x in literals])
                continue
            witness=dict(rows=rows,briefings=[],m=m)
            value=int(solver.value(objective))
            if value!=(m['people'] if name=='people' else m['levels'][int(name[1])]):
                raise RuntimeError('证据目标不符')
            bound_value=solver.best_objective_bound
            if state==cp_model.OPTIMAL and abs(bound_value-value)>1e-7:raise RuntimeError('终止界未闭合')
            info['witness']=witness
            info['stages'].append(dict(goal=name,value=value,bound=bound_value,
                    direction='max' if maximize else 'min',proven=state==cp_model.OPTIMAL))
            if state!=cp_model.OPTIMAL:return finish_result('feasible')
            model.add(objective==value)
            break
    return finish_result('optimal_on_grid')


def run(case,request=None):
    opts=dict(request or {})
    mode=opts.pop('action','exact')
    if mode=='exact':return _exact(case,**opts)
    if mode=='bound':return bound(case,**opts)
    raise ValueError('不支持的请求')


def example(n=8):
    import samples86 as s
    d=s.case([], [s.worker('W%d'%i,[[480,720]]) for i in range(5)],window=240)
    for i in range(n):
        o=s.order('A%02d'%i,[s.step(duration=60)])
        o.update(equipment='共同设备',priority=('P0' if i==0 else 'P1' if i<=10 else 'P2'))
        d['plans'][0]['orders'].append(o)
    return d


def conflict():
    """P0 requires a P2 predecessor. Giving up one P1 would make room for four other P2."""
    import samples86 as s
    d=example(7)
    d['workers']=d['workers'][:1]
    os=d['plans'][0]['orders']
    for i,o in enumerate(os):
        o.update(priority='P0' if i==0 else 'P1' if i==2 else 'P2')
        o['steps'][0]['minutes']=120 if i==2 else 30
    os[0]['requires']=[dict(order=os[1]['id'],node=2,at=1)]
    return d


def main():
    E.mkdir(parents=True,exist_ok=True)
    rows=[]
    for name,case,fixed,expected in [('分层冲突',conflict(),False,(1,1,3,1)),
                                      ('五十单筛选',example(50),False,(1,10,9,5)),
                                      ('固定八单',example(8),True,(1,7,0,2))]:
        r=run(case,dict(seconds=20,fixed=fixed))
        if r['status']!='optimal_on_grid':raise RuntimeError(r['status'])
        w=r['witness']
        m,_,_=en.audit(case,w['rows'],w['briefings'],fixed=fixed)
        if tuple(m['levels']+[m['people']])!=expected:raise RuntimeError('独立容量校验不通过')
        v.save(E/(name+'.json'),dict(case=case,result=r))
        rows.append([name,len(case['plans'][0]['orders']),*m['levels'],m['people'],m['people'],0,r['elapsed'],r['status']])
    for n in (500,1000):
        batch=v.read(OLD/'evidence/扩量'/f'{n}.json.gz')
        d=en.base.sample(n)
        if batch['source']!=v.stamp(d):raise RuntimeError('输入指纹错误')
        best=min(batch['options'],key=lambda x:x['m']['people'])
        for label,finish in [('原窗口',None),('各机组提前复机上限',best['m']['resume'])]:
            t=perf_counter()
            z=bound(d,best,finish)
            if not _verify(d,best,z):raise RuntimeError('证据重算失败')
            name=f'{n}单{label}'
            v.save(E/(name+'.json'),z)
            rows.append([name,n,*z['levels'],z['lower'],z['upper'],z['gap_people'],round(perf_counter()-t,3),z['status']])
    with (E/'分层及人数界.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,lineterminator='\n')
        writer.writerow(['样例','候选单','入选P0','入选P1','入选P2','人数下界','已核人数上界','界差人数','求解或证据复核秒','状态'])
        writer.writerows(rows)
    print(*rows,sep='\n')


def _verify(data,roster,record):
    # Rebuild the integer argument without asking the LP solver to run again.
    verified=bound(data,roster,record['finish'],prices=record['prices'])
    return all(v.stamp(verified[k])==v.stamp(record[k]) for k in verified if k!='method')




def verify_saved():
    """Check the archived claims against fresh input and schedules, without an LP optimization."""
    for name in ['分层冲突','五十单筛选','固定八单']:
        blob=v.read(E/(name+'.json'))
        d,r=blob['case'],blob['result']
        w=r['witness']
        m,_,_=en.audit(d,w['rows'],w['briefings'],fixed=r['fixed'])
        if m!=w['m'] or r['source']!=v.stamp(d):
            raise ValueError('原始班表复核失败')
        # Re-solve to avoid trusting objective values copied from the archive.
        fresh=run(d,dict(seconds=20,fixed=r['fixed']))
        if fresh['status']!='optimal_on_grid' or fresh['stages']!=r['stages']:
            raise ValueError('逐层界未能重新闭合')
    for n in [500,1000]:
        d=en.base.sample(n)
        batch=v.read(OLD/'evidence/扩量'/f'{n}.json.gz')
        for label in ('原窗口','各机组提前复机上限'):
            r=v.read(E/f'{n}单{label}.json')
            best=next(y for y in batch['options'] if y['id']==r['witness'])
            limits=_horizon(d,None if label=='原窗口' else best['m']['resume'])
            if r['finish']!=limits or not _verify(d,best,r):
                raise ValueError('大例上下界重验失败')
    return True

if __name__=='__main__':
    if '--verify' in sys.argv:
        print('7 组证据重算',verify_saved())
    else:
        main()
