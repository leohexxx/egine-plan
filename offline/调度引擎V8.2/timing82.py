"""Fixed selection, fixed deadline. Relaxed time-indexed scheduling and crew realisation."""
from collections import Counter,defaultdict
from math import ceil
from time import perf_counter as clock
from random import Random
from graphlib import TopologicalSorter
import base82
from ortools.linear_solver import pywraplp
from release82 import fixed,roles,profiles,checked,people


def network(d,base,restrict):
    rows={(r['order'],r['step']):r for r in base['rows']}
    q=d['tick']
    incoming=defaultdict(set)
    by=defaultdict(list)
    tasks={}
    duration={}
    pred={}
    for o in d['orders']:
        for s in o['steps']:
            key=o['id'],s['id']
            if key not in rows:continue
            tasks[key]=s
            by[key[0]].append(key)
            duration[key]=s['minutes']//q
            incoming[key[0],s['end']].add(key)
            incoming[key[0],'final'].add(key)
    for o in d['orders']:
        for key in by[o['id']]:
            t=tasks[key]['start']
            links={(o['id'],t)}|{(a['order'],a['node']) for a in o.get('requires',[]) if a['at']==t}
            pred[key]=set().union(*(incoming[k] for k in links))
    pairs=[(by[a],by[b]) for a,b in d.get('mutex',[]) if by[a] and by[b]]
    external={p for k,vals in pred.items() for p in vals if p[0]!=k[0]}|{k for k,vals in pred.items() if any(p[0]!=k[0] for p in vals)}
    if restrict:
        for left,right in pairs:
            if restrict=='stagger':
                x,y=sorted((left,right),key=lambda g:min(rows[k]['begin'] for k in g))
                if x[-1] not in external and len(x)>1 and len(y)>1:
                    def path(group):
                        ends=defaultdict(int)
                        for k in sorted(group,key=lambda k:rows[k]['begin']):
                            ends[k]=duration[k]+max([ends[p] for p in pred[k] if p in group]+[0])
                        return max(ends.values())
                    limit=(base['resume']-d['restart'])//q-(d['delivery']+q-1)//q
                    if path(x)+path(y)-duration[y[-1]]<limit-1:
                        for j in y[:-1]:pred[j].update(x[:-1])
                        pred[x[-1]].update(y[:-1])
                        pred[y[-1]].update(x)
                        continue
            for a in left:
                for b in right:
                    i,j=(a,b) if rows[a]['finish']<=rows[b]['begin'] else (b,a)
                    pred[j].add(i)
    order=list(TopologicalSorter({k:sorted(v) for k,v in pred.items()}).static_order())
    first=(d['delivery']+q-1)//q
    last=(base['resume']-d['restart'])//q
    lo,hi={},{}
    succ=defaultdict(list)
    for k in order:
        lo[k]=max((lo[p]+duration[p] for p in pred[k]),default=first)
        for p in pred[k]:succ[p].append(k)
    for k in reversed(order):
        hi[k]=min((hi[p] for p in succ[k]),default=last)-duration[k]
    return order,tasks,pred,succ,duration,lo,hi,first,last,pairs


def relax(d,base,roster,until,restrict):
    order,tasks,pred,succ,l,lo,hi,first,last,pairs=net=network(d,base,restrict)
    if any(lo[k]>hi[k] for k in order):return None
    m=pywraplp.Solver.CreateSolver('GLOP')
    groups=profiles(d,roster)
    staff=[m.NumVar(0,len(g),'') for g in groups]
    pattern={}
    flow=defaultdict(list)
    usage=defaultdict(list)
    fractions={}
    for k in order:
        for tr,grade in roles(tasks[k]):
            pattern[tr,grade]=tuple(i for i,g in enumerate(groups) if g[0]['trades'].get(tr,-1)>=grade)
    for k in order:
        # CDF of each step's start. Fractional solutions can be rounded using
        # the same uniform quantile for every member of a precedence component.
        cdf=[0]*lo[k]+[m.NumVar(0,1,'') for t in range(lo[k],hi[k])]+[1]*(last-hi[k]+1)
        for t in range(lo[k],hi[k]-1):m.Add(cdf[t]<=cdf[t+1])
        for p in sorted(pred[k]):
            for t in range(lo[k],min(hi[k]+1,hi[p]+l[p])):
                m.Add(cdf[t]<=fractions[p][t-l[p]])
        fractions[k]=cdf
        demand=Counter(pattern[tr,g] for tr,g in roles(tasks[k]))
        for t in range(lo[k],hi[k]+l[k]):
            on=cdf[t]-(cdf[t-l[k]] if t>=l[k] else 0)
            usage[k,t]=on
            for elig,n in demand.items():flow[t,elig].append(n*on)
    if not restrict:
        # Relax interference without freezing yesterday's relative order.
        for a,b in pairs:
            for t in range(first,last):
                left=[usage[k,t] for k in a if (k,t) in usage]
                right=[usage[k,t] for k in b if (k,t) in usage]
                if not (left and right):continue
                y=m.NumVar(0,1,'')
                for x in left:m.Add(x<=y)
                for x in right:m.Add(x<=1-y)
    cap=defaultdict(list)
    for (t,elig),terms in flow.items():
        xs=[]
        for i in elig:
            x=m.NumVar(0,len(groups[i]),'')
            xs.append(x)
            cap[t,i].append(x)
        m.Add(m.Sum(xs)==m.Sum(terms))
    for (t,i),terms in cap.items():m.Add(m.Sum(terms)<=staff[i])
    m.Minimize(m.Sum(staff))
    if clock()>=until:return None
    m.SetTimeLimit(max(1,int((until-clock())*1000)))
    if m.Solve()!=pywraplp.Solver.OPTIMAL:return None
    f={k:[x if isinstance(x,int) else x.solution_value() for x in hist] for k,hist in fractions.items()}
    return net,f,m.Objective().Value(),[x.solution_value() for x in staff]


def timeline(net,f,quantile):
    order,tasks,pred,succ,l,lo,hi,first,last,pairs=net
    starts={}
    for k in order:
        q=quantile(k)
        t=next(i for i in range(lo[k],hi[k]+1) if f[k][i]>=q)
        starts[k]=max([t]+[starts[p]+l[p] for p in pred[k]])
    return starts


def rows_at(start,net,q):
    return [dict(order=k[0],step=k[1],begin=t*q,finish=(t+net[4][k])*q,crew={}) for k,t in start.items()]


def refine(d,base,net,f,roster,target,until,seed,ratio=0.,flex_pairs=False):
    """Open fractional starts and neighbours, restore integral role flows by shift and duration."""
    from ortools.sat.python import cp_model
    order,tasks,pred,succ,l,lo,hi,first,last,pairs=net
    m=cp_model.CpModel()
    groups=profiles(d,roster)
    staff=[m.new_int_var(0,len(g),'') for g in groups]
    m.add(sum(staff)<=target)
    start={}
    single={}
    busy=defaultdict(list)
    rng=Random(seed)
    rngs={}
    for k in order:
        vals=[i for i in range(lo[k],hi[k]+1) if f[k][i]-(f[k][i-1] if i>0 else 0)>1e-6]
        rngs[k]=vals
    open_set={k for k in order if len(rngs[k])!=1 or rng.random()<ratio}
    if ratio>0:
        open_set |= {j for k in list(open_set) if len(rngs[k])>1 for j in list(pred[k])+succ[k]}
    if flex_pairs:
        open_set|={i for left,right in pairs for i in left+right}
    for k in order:
        opts=list(range(lo[k],hi[k]+1)) if k in open_set else rngs[k]
        if not opts:return None,'no_start'
        if len(opts)==1:
            assignment={opts[0]:1}
            start[k]=opts[0]
        else:
            assignment={t:m.new_bool_var('') for t in opts}
            m.add_exactly_one(assignment.values())
            start[k]=sum(t*x for t,x in assignment.items())
        single[k]=assignment
        for p in sorted(pred[k]):
            if min(opts)<max(single[p])+l[p]:
                m.add(start[k]>=start[p]+l[p])
        demand=Counter(roles(tasks[k]))
        for (tr,level),n in demand.items():
            for t,x in assignment.items():
                busy[tr,level,t,l[k]].append(x*n)
    if flex_pairs:
        for left,right in pairs:
            for a in left:
                for b in right:
                    if max(single[a])+l[a]<=min(single[b]) or max(single[b])+l[b]<=min(single[a]):continue
                    v=m.new_bool_var('')
                    m.add(start[a]+l[a]<=start[b]).only_enforce_if(v)
                    m.add(start[b]+l[b]<=start[a]).only_enforce_if(~v)
    usage=defaultdict(list)
    per_t=defaultdict(list)
    for (tr,level,t,dur),terms in busy.items():
        handles=[]
        for j,g in enumerate(groups):
            if g[0]['trades'].get(tr,-1)<level:continue
            x=m.new_int_var(0,len(g),'')
            for i in range(t,t+dur):usage[j,i].append(x)
            handles.append(x)
        m.add(sum(handles)==sum(terms))
        for i in range(t,t+dur):per_t[i].extend(terms)
    for (j,t),terms in usage.items():m.add(sum(terms)<=staff[j])
    for i,terms in per_t.items():m.add(sum(terms)<=target)
    s=cp_model.CpSolver()
    p=s.parameters
    p.random_seed=seed
    p.num_search_workers=1
    p.linearization_level=2
    if until-clock()<.01:return None,'deadline'
    p.max_time_in_seconds=until-clock()
    status=s.solve(m)
    if status not in (cp_model.FEASIBLE,cp_model.OPTIMAL):return None,s.status_name(status)
    return {k:s.value(v) for k,v in start.items()},s.status_name(status)


def energy_bound(d,base,roster):
    """Integer necessary capacity. Each time cell has at most N distinct staff.
    Even optimistic staffing cannot exceed the ready steps or the trade roster.
    Disjoint mutex pairs remove at most one alternative from each cell.
    """
    q=d['tick']
    duration=base['resume']-d['delivery']-d['restart']
    load=sum((r['finish']-r['begin'])*sum(len(ws) for ws in r['crew'].values()) for r in base['rows'])
    raw=(load+duration-1)//duration
    proof=dict(work_minutes=load,window=duration,volume_bound=raw,tick=q)
    if (duration//q>140 or any((r['finish']-r['begin'])%q for r in base['rows'])):
        return raw,proof
    order,tasks,pred,succ,l,lo,hi,first,last,pairs=network(d,base,False)
    crew=[w for w in d['workers'] if w['id'] in roster]
    caps=[]
    audit=[]
    for t in range(first,last):
        trades=set()
        by=Counter()
        for k in order:
            if lo[k]<=t<hi[k]+l[k]:
                for tr,grade in roles(tasks[k]):
                    trades.add(tr)
                    by[k[0]]+=1
        combined=sum(by.values())
        used=set()
        discount=0
        for x,y in sorted(((a[0][0],b[0][0]) for a,b in pairs),key=lambda v:-min(by[v[0]],by[v[1]])):
            if x in used or y in used or min(by[x],by[y])<=0:continue
            discount+=min(by[x],by[y])
            used.update((x,y))
        eligible=sum(bool(trades.intersection(w['trades'])) for w in crew)
        ceiling=min(eligible,combined-discount)
        caps.append(ceiling)
        audit.append(dict(begin=t*q,finish=(t+1)*q,trades=sorted(trades),positions=combined,
                        disjoint_reduction=discount,available=eligible,capacity=ceiling))
    minimum=next((n for n in range(raw,len(roster)+1) if q*sum(min(n,v) for v in caps)>=load),None)
    if minimum is None:raise ValueError("工时与容量上限矛盾")
    proof.update(cells=audit,lower=minimum,below_people=minimum-1,
                 below_minutes=q*sum(min(minimum-1,v) for v in caps))
    return minimum,proof


def search(d,base,z,cap,seed,roster):
    q=d['tick']
    lb,log=energy_bound(d,base,roster)
    log.update(candidates=0,attempts=[],improvements=[])
    if ('cells' not in log or log['window']//q>70 or len(z['rows'])>9000 or
        len(profiles(d,roster))>120 or clock()>=cap or z['people']<=lb):
        log['mode']='keep_fixed'
        return z,lb,log
    for restriction in (True,'stagger'):
        if z['people']==lb or clock()>=cap:break
        trial=dict(mode='as_planned' if restriction is True else 'stagger',attempts=[])
        log['attempts'].append(trial)
        try:lp=relax(d,base,roster,cap,restriction)
        except ValueError:
            trial['status']='invalid_order'
            continue
        if not lp:
            trial['status']='no_relaxation'
            continue
        net,f,objective,alloc=lp
        trial['restricted_relaxation']=objective
        guess=max(lb,ceil(objective-.00001))
        if guess>=z['people']:continue
        for target in [guess,guess+1,guess+3]:
            if clock()>=cap or target>=z['people']:break
            st,status=refine(d,base,net,f,roster,target,min(cap,clock()+3.),seed)
            trial['attempts'].append([target,status])
            if not st:continue
            cand,info=fixed(d,base,rows_at(st,net,q),cap,seed,roster)
            log['candidates']+=1
            if cand and cand['people']<z['people']:
                z=cand
                log['improvements'].append(cand['people'])
                break
        if z['people']>guess and not trial.get('fallback') and clock()<cap:
            st=timeline(net,f,lambda k:.5)
            cand,info=fixed(d,base,rows_at(st,net,q),cap,seed,roster)
            trial['fallback']=info['status']
            log['candidates']+=1
            if cand and cand['people']<z['people']:
                z=cand
                log['improvements'].append(z['people'])
    return z,lb,log
