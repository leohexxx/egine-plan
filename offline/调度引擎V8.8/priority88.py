"""Priority certificates. Only a verified dispatch can close a relaxed count bound."""
from collections import Counter,defaultdict
from copy import deepcopy
from math import isfinite
from time import perf_counter
from bridge88 import HOME,OLD,E,e,v
from ortools.sat.python import cp_model
import exact87
import csv

DIR=E/'分层'
def baseline(n):
    d=e.base.sample(n)
    data=v.read(OLD.parent/'调度引擎V8.6/evidence/扩量'/f'{n}.json.gz')
    target=next(t for t in data['options'] if t['id']=='S27')
    return d,dict(rows=target['rows'],briefings=target['briefings'])


def relax(case,seconds=5,prefer=()):
    """All valid schedules map to this superset. Incomplete stage => never certify next stage."""
    if type(seconds) not in (float,int) or not isfinite(seconds) or seconds<0:raise ValueError('时间预算错误')
    d,o,p,steps,required,pred=exact87._shape(case)
    if not seconds:return dict(status='unknown',stages=[])
    start=perf_counter()
    model=cp_model.CpModel()
    keep={oid:model.new_bool_var(oid) for oid in sorted(o)}
    for oid in required:model.add(keep[oid]==1)
    for oid,order in o.items():
        for dep in order.get('requires',[]):
            model.add(keep[oid]<=keep[dep['order']])
    # Do not propagate optional successors' deadlines to their predecessors.
    demand=defaultdict(list)
    for k,s in steps.items():
        oid=k[0];plan=p[oid]
        left=max(plan['begin']+plan['delivery'],s.get('earliest',0))
        right=min(plan['begin']+plan['window']-plan['restart'],s.get('latest_finish',10**10))
        if right-left<s['minutes']:model.add(keep[oid]==0)
        for trade,n in s['crew'].items():
            demand[trade].append((oid,left,right,n*s['minutes']))
    constraints=[]
    for trade,jobs in sorted(demand.items()):
        staff=[w for w in d['workers'] if exact87._usable(w) and trade in w['trades']]
        def available(w):
            slots=exact87._slots(w)
            if trade in w.get('validity',{}):
                valid=e._merge(w['validity'][trade],'资格')
                slots=[(max(x,a),min(y,b)) for x,y in slots for a,b in valid if max(x,a)<min(y,b)]
            return tuple(map(tuple,slots))
        calendars=Counter(available(w) for w in staff)
        starts=sorted(set(z[1] for z in jobs))
        ends=sorted(set(z[2] for z in jobs))
        # Only necessary conditions. Omitting windows weakens the bound, never excludes a feasible schedule.
        pairs={(a,b) for _,a,b,_ in jobs}
        if len(starts)*len(ends)<=512:pairs.update((a,b) for a in starts for b in ends if b>a)
        for a,b in sorted(pairs)[:1024]:
            if b<=a:continue
            cap=0
            for slots,num in calendars.items():
                window=sum(max(0,min(y,b)-max(x,a)) for x,y in slots)
                if b-a<=1440:window=min(window,exact87._workcap(d,a,b))
                cap+=num*window
            amounts=Counter()
            for oid,x,y,load in jobs:
                if a<=x and y<=b:amounts[oid]+=load
            if sum(amounts.values())<=cap:continue
            model.add(sum(m*keep[i] for i,m in amounts.items())<=cap)
            constraints.append(dict(trade=trade,begin=a,finish=b,capacity=cap,amounts=dict(amounts)))
    levels=[sum(keep[k] for k,x in o.items() if x['priority']==tier) for tier in ('P0','P1','P2')]
    result=dict(status='unknown',source=v.stamp(case),required=sorted(required),cuts=constraints,
                stages=[],selected=[],scope='工种工时与依赖必要条件，松弛模型本身不构成班表')
    solver=cp_model.CpSolver()
    solver.parameters.num_search_workers=1
    solver.parameters.random_seed=113
    for idx in [1,2]:
        remaining=seconds-(perf_counter()-start)
        if remaining<=0:break
        solver.parameters.max_time_in_seconds=remaining
        model.maximize(levels[idx])
        status=solver.solve(model)
        if status==cp_model.INFEASIBLE:
            if idx==1:result['status']='capacity_conflict'
            break
        if status!=cp_model.OPTIMAL:break
        best=solver.value(levels[idx])
        model.add(levels[idx]==best)
        result['stages'].append(dict(tier='P'+str(idx),upper=best))
        result['selected']=sorted(k for k,a in keep.items() if solver.value(a))
    if len(result['stages'])==2:
        result['status']='relaxed'
        if prefer and perf_counter()-start<seconds:
            model.maximize(sum(keep[i] for i in sorted(set(prefer)&keep.keys())))
            solver.parameters.max_time_in_seconds=max(.001,seconds-(perf_counter()-start))
            if solver.solve(model) in (cp_model.OPTIMAL,cp_model.FEASIBLE):
                result['selected']=sorted(k for k,a in keep.items() if solver.value(a))
    return result


def assess(case,roster,seconds=5,cap=None):
    m,_,_=e.audit(case,roster['rows'],roster['briefings'],cap,fixed=False)
    totals=Counter(o['priority'] for p in case['plans'] for o in p['orders'])
    target=[totals[t] for t in ('P0','P1','P2')]
    done=m['levels']
    v.require(done[0]==target[0],'缺必做')
    report=dict(source=v.stamp(case),input_levels=target,levels=done,people=m['people'],
                deferred=m['postponed'],roster=roster,cap=cap,read_only=True,optimal_people_proven=False)
    if done==target:
        report.update(status='counts_proven',basis='达全部原单数量上限',bounds=target)
        return report
    r=relax(case,seconds)
    upper=[target[0],None,None]
    # P2 upper is conditional on proven P1 equality with this dispatch.
    for idx,stage in enumerate(r['stages'],1):
        upper[idx]=stage['upper']
        v.require(done[idx]<=upper[idx],'计数上界与真实班表矛盾')
        if done[idx]<upper[idx]:break
    report.update(status='counts_proven' if done==upper else 'bounded',
                  basis='全班表复核及逐级必要条件',bounds=upper,relaxation=r)
    return report


def run(case,request):
    if set(request)-{'roster','seconds','cap'}:raise ValueError('未知分层选单参数')
    if 'roster' in request:return assess(case,**request)
    r=relax(case,request.get('seconds',5))
    if r['status']!='relaxed':return r
    result=e.solve(case,mode='shift',fixed=False,cap=request.get('cap'),seconds=request.get('seconds',5))
    if not result['options']:return dict(status='unknown',relaxation=r)
    w=max(result['options'],key=lambda z:(z['m']['levels'],-z['m']['people']))
    return assess(case,w,request.get('seconds',5),request.get('cap'))


def pressure(d,w):
    # Controlled experiment only. Add one shared inspection role to selected optional acceptance tests.
    # Cohorts follow actual test intervals in the archived solution. Staff are synthetic.
    d=deepcopy(d)
    o={t['id']:t for p in d['plans'] for t in p['orders']}
    sources={x['order'] for t in o.values() for x in t.get('requires',[])}
    changes=[]
    for j,t in enumerate([750,930]):
        cohort=sorted(x['order'] for x in w['rows'] if x['step']=='试验' and x['begin']==t and
                      x['order'] not in sources and o[x['order']]['priority']!='P0')
        p1=sum(o[k]['priority']=='P1' for k in cohort)
        cap=(p1*3//4 if not j else p1+(len(cohort)-p1)//2)
        assert 0<cap<len(cohort)
        trade='联调验收员'
        for oid in cohort:
            s=next(s for s in o[oid]['steps'] if s['id']=='试验')
            s.update(earliest=t,latest_finish=t+30)
            s['crew'][trade]=1
        changes.append(dict(trade=trade,begin=t,finish=t+30,ids=cohort,p1=p1,capacity=cap))
        for k in range(cap):
            d['workers'].append(dict(id=f'QA-{t}-{k:03d}',company='联调组',main=trade,trades={trade:1},
                normal=[[480,1080]],validity={trade:[[t,t+30]]},history=[]))
    return d,changes


def adjust(case,w,take):
    o={t['id']:t for p in case['plans'] for t in p['orders']}
    plans={t['id']:p['plan'] for p in case['plans'] for t in p['orders']}
    tasks={(t['id'],s['id']):s for t in o.values() for s in t['steps']}
    rows=deepcopy([r for r in w['rows'] if r['order'] in take])
    pools=defaultdict(list)
    for z in case['workers']:
        if z['main']=='联调验收员':pools[z['validity'][z['main']][0][0]].append(z)
    required=defaultdict(set)
    for row in rows:
        k=row['order'];step=tasks[k,row['step']]
        if '联调验收员' in step['crew']:
            z=pools[row['begin']].pop()
            row['crew']['联调验收员']=[z['id']]
        if o[k].get('briefing'):
            for ids in row['crew'].values():required[plans[k],o[k]['team']].update(ids)
    meetings=[]
    for old in w['briefings']:
        names=sorted(required[old['plan'],old['team']])
        if names:
            meetings.append(dict(old,workers=names))
    return dict(rows=rows,briefings=meetings)


def verify_cut(case,cohorts,report):
    # Independent counting proof for this stress test. It doesn't assume S27 test times stay fixed
    # for jobs outside the two deliberately restricted acceptance windows.
    orders={o['id']:o for p in case['plans'] for o in p['orders']}
    used=set()
    expected=list(report['input_levels'])
    for cut in cohorts:
        a,b,tr=cut['begin'],cut['finish'],cut['trade']
        ids=set(cut['ids'])
        v.require(len(ids)==len(cut['ids'])>0 and not ids&used and a<b,'验收时段分组不独立')
        used|=ids
        for oid in ids:
            st=next(x for x in orders[oid]['steps'] if x['id']=='试验')
            v.require((st['earliest'],st['latest_finish'],st['minutes'],st['crew'][tr])==(a,b,b-a,1)
                      and orders[oid]['priority'] in ('P1','P2'),'工序时段不支持独立计数')
        count=sum(tr in w['trades'] and any(s<b and t>a for s,t in w.get('validity',{}).get(tr,[(a,b)]))
                  for w in case['workers'])
        k1=sum(orders[k]['priority']=='P1' for k in ids)
        k2=len(ids)-k1
        v.require(k1==cut['p1'] and count==cut['capacity'],'可用资格容量变化')
        expected[1]-=max(0,k1-count)
        expected[2]-=max(0,k2-max(0,count-k1))
    # Reaching the P1 upper bound requires attaining every group cap simultaneously.
    v.require(expected==report['levels']==report['bounds'],'分层分组计数未闭合')


def build_one(n,stress):
    start=perf_counter()
    case,w=baseline(n)
    changes=[]
    if stress:
        case,changes=pressure(case,w)
        r=relax(case)
        v.require(r['status']=='relaxed','未完成分层求解')
        w=adjust(case,w,set(r['selected']))
    report=assess(case,w)
    v.require(report['status']=='counts_proven','未能证明最优选单数量')
    if stress:verify_cut(case,changes,report)
    tag='资格限额' if stress else '原窗口'
    blob=dict(case=case,changes=changes,result=report,seconds=round(perf_counter()-start,4))
    v.save(DIR/f'{n}-{tag}.json.gz',blob)
    return [n,tag,*report['input_levels'],*report['levels'],len(report['deferred']),report['status'],blob['seconds']]


def verify_saved():
    for n in (500,1000):
        for stress in (False,True):
            name='资格限额' if stress else '原窗口'
            blob=v.read(DIR/f'{n}-{name}.json.gz')
            case,base=baseline(n)
            d,cuts=pressure(case,base) if stress else (case,[])
            r=blob['result']
            v.require(v.stamp(d)==v.stamp(blob['case'])==r['source'] and cuts==blob['changes'],'样例身份改变')
            fresh=assess(d,r['roster'])
            for key in ['levels','people','bounds','status','input_levels','deferred']:
                v.require(r[key]==fresh[key],key+' 与重算不一致')
            v.require(fresh['status']=='counts_proven','数量未证明')
            verify_cut(d,cuts,fresh)
    return True


if __name__=='__main__':
    DIR.mkdir(parents=True,exist_ok=True)
    rows=[build_one(n,x) for n in (500,1000) for x in (False,True)]
    print(rows)
    with (DIR/'逐级选单.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['单数','场景','原P0','原P1','原P2','必做完成','优先完成','允许延期中完成','暂缓建议','数量证明','含读档与核验秒'])
        w.writerows(rows)
