"""Small-instance route swaps and bipartite crew matching for user-supplied inputs."""
from pathlib import Path
import sys
import random
import copy
from collections import defaultdict
from time import perf_counter

HERE=Path(__file__).resolve().parent
BASE=HERE.parent/'调度引擎V8.4'
sys.path.insert(0,str(BASE))
import views84 as v
import joint84 as j
from planner.qualification import certificate_needs,certified


def run(data,solution,deadline, *, mode='balanced', cap=None, seed=113, passes=None, verbose=True):
    """Replace workers only. Returns a fully checked witness, or None if cap unmet.
    The cap gates acceptance. Once satisfied, moves remain below this bound.
    With cap=None the rank is unique loans first, then weighted overtime,
    transfer, staffing and briefing groups. With cap supplied the ranking
    prioritizes this weighted resource objective among compliant snapshots.
    """
    def log(*args,**kw):
        if verbose:
            print(*args,**kw)
    if cap is not None and (type(cap) is not int or cap<0):
        raise ValueError('借调人数上限应为非负整数')
    P1,P2,cnt,wide={'lean':(15,16,4,False),'balanced':(64,64,6,True),'labor':(145,145,8,True)}[mode]
    if passes is None:
        passes=cnt
    if type(passes) is not int or passes<0:
        raise ValueError('passes should be a non-negative integer')
    started=perf_counter()
    if solution.get('source') and len(str(solution['source']))==64:
        v.require(solution['source']==v.stamp(data),'input changed')
    v.check_joint(data,solution,'company')
    model=j.Schedule(data,'company',[])
    rows=solution['rows']
    talks=solution['briefings']
    briefing={(b['plan'],b['team']):(b['begin'],b['finish'],*model.brief[b['plan'],b['team']][3:]) for b in talks}
    who={w:p['company'] for w,p in model.ws.items()}
    need={}
    group={}
    jobs={w:set() for w in who}
    blocks={}
    eligible={}
    for n,r in enumerate(rows):
        step=r['order'],r['step']
        for tr,ids in r['crew'].items():
            item=n,tr
            group[item]=model.groups.get(step[0])
            need[item]=model.orders[step[0]]['company']
            blocks[item]=(r['begin'],r['finish'],*model.events[step])
            for w in ids:
                jobs[w].add(item)
            certs=certificate_needs(model.orders[step[0]],model.steps[step]).get(tr,[])
            eligible[item]={w for w in model.pool[step,tr]
                            if not model.ws[w].get('reserve') and not model.ws[w].get('simulated')
                            and model.ws[w].get('dispatchable',True)
                            and j.qualified(model.ws[w],tr,r['begin'],r['finish'])
                            and certified(model.ws[w],certs,r['begin'],r['finish'])
                            and model.covers(w,r['begin'],r['finish'])}
    from functools import lru_cache
    @lru_cache(maxsize=200000)
    def bill(w,items):
        a=model.history[w]+[blocks[k] for k in items]
        g={group[k] for k in items if group[k]}
        a.extend(briefing[k] for k in g)
        c=model.bill(w,a)
        if c is None:
            return None
        n=sum(who[w]!=need[k] for k in items)
        return (int(n>0),n,c[0]+c[1],int(bool(items)),len(g))
    def evaluate(w,items):
        return bill(w,tuple(sorted(items)))
    def quality():
        q=[evaluate(w,a) for w,a in jobs.items()]
        return tuple(sum(vs) for vs in zip(*q))
    initial=quality()
    log('start',initial,flush=True)
    if cap==0 and initial[0]==0:
        eligible={k:{w for w in pool if need[k]==who[w]} for k,pool in eligible.items()}
    rng=random.Random(seed)
    def moves(P,Q,exchange):
        def cost(w,items):
            z=evaluate(w,items)
            return 10**9 if z is None else P*z[0]+Q*z[1]+z[2]+P1*z[3]+8*z[4]
        budget={w:cost(w,a) for w,a in jobs.items()}
        candidates=[(w,k) for w,a in jobs.items() for k in sorted(a)]
        rng.shuffle(candidates)
        candidates.sort(key=lambda pair:who[pair[0]]==need[pair[1]])
        edits=0
        count=quality()[0]
        def loans(w,items):
            return int(any(who[w]!=need[k] for k in items))
        def allowed(w,a,i,b):
            return (cap is None or count>cap or
                    count+loans(w,a)+loans(i,b)-loans(w,jobs[w])-loans(i,jobs[i])<=cap)
        for w,k in candidates:
            if perf_counter()>=deadline: raise TimeoutError
            if k not in jobs[w]:
                continue
            current=jobs[w]-{k}
            floor=cost(w,current)
            best=0
            action=None
            for other in sorted(eligible[k]):
                if other==w or k in jobs[other]:
                    continue
                new=jobs[other]|{k}
                old=budget[w]+budget[other]
                value=floor+cost(other,new)-old
                if value<best and allowed(w,current,other,new):
                    best,action=value,(other,current,new)
                if exchange and who[w]!=need[k]:
                    for h in sorted(jobs[other]):
                        if w not in eligible[h] or h in current:
                            continue
                        if cost(w,current|{h})>old:
                            continue
                        delta=cost(w,current|{h})+cost(other,new-{h})-old
                        if delta<best and allowed(w,current|{h},other,new-{h}):
                            best,action=delta,(other,current|{h},new-{h})
            if action:
                other=action[0]
                count-=loans(w,jobs[w])+loans(other,jobs[other])
                other,jobs[w],jobs[other]=action
                count+=loans(w,jobs[w])+loans(other,jobs[other])
                budget[w]=cost(w,jobs[w])
                budget[other]=cost(other,jobs[other])
                edits+=1
        return edits

    def matching(keys,P=3500,Q=18):
        if perf_counter()>=deadline: raise TimeoutError
        if cap is not None and initial[0]<=cap:
            P,Q=30,4
        from scipy.optimize import linear_sum_assignment
        def cost(w,items):
            z=evaluate(w,items)
            return 10**9 if z is None else P*z[0]+Q*z[1]+z[2]+P2*z[3]+10*z[4]
        parts={w:a&keys for w,a in jobs.items()}
        active=[w for w in jobs if parts[w]]
        rest={w:a-keys for w,a in jobs.items()}
        base={w:cost(w,rest[w]) for w in jobs}
        matrix=[]
        roster=sorted(jobs)
        for w in active:
            candidates=set.intersection(*(eligible[item] for item in parts[w]))
            matrix.append([cost(i,rest[i]|parts[w])-base[i] if i in candidates else 10**9 for i in roster])
        ri,ci=linear_sum_assignment(matrix)
        before=sum(cost(w,a) for w,a in jobs.items())
        proposed={w:set(a) for w,a in rest.items()}
        for r,c in zip(ri,ci):
            proposed[roster[c]].update(parts[active[r]])
        after=sum(cost(w,a) for w,a in proposed.items())
        if cap is not None and quality()[0]<=cap:
            if sum(any(who[w]!=need[k] for k in items) for w,items in proposed.items())>cap:
                return 0
        if after<before:
            jobs.update(proposed)
            return before-after
        return 0

    def group_pass():
        first=min(r[0] for r in blocks.values()) if blocks else 0
        last=max(r[1] for r in blocks.values()) if blocks else 0
        attempts=[set(blocks)]
        unit={k:blocks[k][3] for k in blocks}
        attempts.extend({k for k in blocks if unit[k]==u} for u in sorted(set(unit.values())))
        attempts.extend({k for k in blocks if k[1]==tr} for tr in sorted({k[1] for k in blocks}))
        attempts.extend({k for k in blocks if need[k]==f} for f in sorted(set(need.values())))
        if wide:
            attempts.extend({k for k in blocks if a<=blocks[k][0]<b} for a in range(first+model.q*rng.randrange(2),last,model.q*2)
                            for b in (a+30,a+90,a+180,a+270))
        else:
            attempts.extend({k for k in blocks if a<=blocks[k][0]<b} for a in range(first,last,model.q*2) for b in (a+60,a+180))
        rng.shuffle(attempts)
        return sum(matching(a) for a in attempts if a)

    def export():
        result=copy.deepcopy({k:solution[k] for k in ('rows','briefings')})
        result['source']=v.stamp(data)
        new=result['rows']
        for r in new:
            r['crew']={t:[] for t in r['crew']}
        members=defaultdict(set)
        for w,items in jobs.items():
            for n,tr in sorted(items):
                new[n]['crew'][tr].append(w)
                if group[n,tr]:
                    members[group[n,tr]].add(w)
        for b in result['briefings']:
            b['workers']=sorted(members[b['plan'],b['team']])
        v.require(all(a['begin']==b['begin'] and a['finish']==b['finish'] for key in ('rows','briefings')
                      for a,b in zip(solution[key],result[key],strict=True)),'changed interval')
        v.check_joint(data,result,'company')
        j.audit(model,result['rows'],result['briefings'])
        obj=v.compute(v.fixture(data),v.convert(data,result,'company'),'company')
        m=obj['metrics']
        v.require(m['loans']==quality()[0] and obj['executable'],'bill mismatch')
        result.update(loan_ids=m['borrowed'],scope='company',seed=seed,mode=mode,cap=cap,passes=passes,optimality_proven=False,elapsed=round(perf_counter()-started,4),
                      message='保留工序和交底时刻，重配人员',status='feasible')
        log('checked', {key:m[key] for key in ('people','loans','stop','finish','peak','overtime','travel','work','cross')},result['elapsed'],flush=True)
        return result

    best=None
    rank=None
    def consider():
        nonlocal best,rank
        if cap is not None and quality()[0]>cap:
            return
        q=quality()
        key=(q[0],q[2]+P2*q[3]+10*q[4],q[1]) if cap is None else (q[2]+P2*q[3]+10*q[4],q[0],q[1])
        if rank is None or key<rank:
            best=export()
            rank=key
    consider()
    capped=cap is not None and initial[0]<=cap
    stages=((300,45,3,False),(1200,36,5,True),(2200,3,5,True),(2200,0,2,True))
    if capped:
        stages=((90,12,2,False),(36,8,3,True),(10,0,2,True))
    for p,q,n,swaps in stages:
        for _ in range(n):
            changes=moves(p,q,swaps)
            if not changes:
                break
            log('edits',changes,quality(),round(perf_counter()-started,2),flush=True)
        consider()
    for _ in range(passes):
        if not group_pass():break
        moves(14 if capped else 2200,4 if capped else 12,True)
        consider()
    if best:
        best['elapsed']=round(perf_counter()-started,4)
    bill.cache_clear()
    return best
