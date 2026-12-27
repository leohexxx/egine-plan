"""Bidirectional insertion on calendar masks; every candidate is rescored by the original shift auditor."""
import v81base
from collections import defaultdict
from time import perf_counter as now
from random import Random
from heapq import heappush,heappop
import short_hybrid as sh
import loadplan
from planner.scoring import metrics,rank


def protected(net,rows):
    orders={r["order"] for r in rows if net.orders[r["order"]]['priority']!='P2'}
    todo=list(orders)
    while todo:
        add=net.ancestors[todo.pop()]-orders
        todo.extend(sorted(add))
        orders.update(add)
    return [r for r in rows if r["order"] in orders]


def backward(space,net,rows,rng,turn,until):
    q=net.tick
    pins=protected(net,rows)
    if turn>=3:
        must={r['order'] for r in pins}
        optional=sorted({r['order'] for r in rows} - must)
        count=int(len(optional)*(.2+(.22*((turn//3-1)%4))))
        chosen=set(rng.sample(optional,count))
        todo=list(chosen)
        while todo:
            add=net.ancestors[todo.pop()]-must-chosen
            chosen.update(add)
            todo.extend(sorted(add))
        pins.extend(r for r in rows if r["order"] in chosen)
    chosen={r['order'] for r in pins}
    # Protect starts and finishes already fixed. Optional components are scheduled
    # from the restoration deadline backwards, including every linked order.
    active=defaultdict(int)
    busy=[0]*net.end
    assigned={}
    for r in pins:
        k=r["order"]
        a,z=r['begin']//q,r['finish']//q
        mask=sum(net.bit[w] for team in r['crew'].values() for w in team)
        for t in range(a,z):busy[t]|=mask
        active[k]|=((1<<(z-a))-1)<<a
        assigned[k,r["step"]]=a
    pending={o for o in net.orders if o not in chosen and net.orders[o]["priority"]=="P2"}
    groups=[]
    for o in sorted(pending):
        if o not in pending:continue
        group={o}
        todo=[o]
        pending.remove(o)
        while todo:
            p=todo.pop()
            add=(space.children[p]|net.ancestors[p])&pending
            group.update(add)
            todo.extend(sorted(add))
            pending-=add
        if any(net.ancestors[x]-chosen-group for x in group):continue
        work=sum(space.work[x] for x in group)
        groups.append((work/len(group),sorted(group)))
    rng.shuffle(groups)
    if turn%3!=2:groups.sort(key=lambda g:g[0],reverse=turn%3==1)
    for _,group in groups:
        if now()>until:return None
        need={}
        ready=[]
        for o in group:
            for s in net.orders[o]["steps"]:
                k=o,s["id"]
                need[k]=sum(c[0] in group for c in net.succ[k])
                if not need[k]:heappush(ready,(rng.random(),k))
        save=len(pins)
        while ready:
            _,k=heappop(ready)
            oid,sid=k
            end=min((assigned[c] for c in net.succ[k] if c in assigned),default=net.end)
            length=net.duration[k]
            slots=net.roles[k]
            avoid=0
            for other in net.mutex[oid]:avoid|=active[other]
            rotate=rng.randrange(max(1,len(net.names)))
            for a in range(end-length,net.first-1,-1):
                span=((1<<length)-1)<<a
                if span&avoid:continue
                taken=0
                for i in range(a,a+length):taken|=busy[i]
                if any(not (fit[a]&~taken) for _,_,fit,_ in slots):continue
                match=net._match(slots,a,taken,rotate)
                if match is None:continue
                mask,crew=match
                for i in range(a,a+length):busy[i]|=mask
                active[oid]|=span
                assigned[k]=a
                pins.append(dict(order=oid,step=sid,begin=a*q,finish=(a+length)*q,crew=crew))
                break
            else:break
            del need[k]
            for x in sorted(net.pred[k]):
                if x in need:
                    need[x]-=1
                    if need[x]==0:heappush(ready,(rng.random(),x))
        if need:
            for r in pins[save:]:
                mask=sum(net.bit[w] for team in r['crew'].values() for w in team)
                for t in range(r["begin"]//q,r['finish']//q):busy[t]^=mask
                assigned.pop((r["order"],r["step"]))
                active[r["order"]]=0
            del pins[save:]
    genes=space.start(1)
    return net.decode(genes,pinned=pins)



def run(d,seed,deadline,emit,history=None,objective="time"):
    if history or objective!="time":return sh.run(d,seed,deadline,emit,history,objective)
    start=now()
    sess=sh._Session(d,seed,deadline,emit,objective)
    sess.start=start
    sess.budget=max(0.,deadline-start)
    sess.d=d
    stats=sess.stats
    stats.update(memory_final=0,memory_reason="冷启或已放弃旧解",budget=sess.budget,
                 status="unknown",backward_attempts=0,backward_improvements=0)
    sess.space=space=sh.Space(d,seed)
    sh._night_filter(space.net)
    n=len(d['orders'])
    sess.search_end=start+.72*sess.budget
    sess.initial()
    def phase(k,t):
        stats["phase_seconds"][k]=now()-t
        return now()
    t=phase("initial",start)
    rng=Random(seed)
    stats["capacity_runs"]=[]
    pack_end=min(sess.search_end,start+.57*sess.budget)
    upper=(stats.get('p1_upper_bound'),sum(o["priority"]=="P2" for o in d["orders"]))
    def upper_met():
        return sess.best and tuple(-v for v in sess.best[0][:2])==upper
    # Rebuild a few topological orders with different interchangeable pairs.
    # Use a dedicated RNG, independent of the later GA and the timing of CP.
    saved=space.rng
    space.rng=Random(seed)
    good=0
    for turn in range(9):
        if now()>=pack_end or not sess.best:break
        genes,_=sh._paired(space)
        base=sess.neutral.decode(genes)
        if not base:continue
        if metrics(d,base)["p1"] < -sess.best[0][0]:base=sess.best[1]
        before=now()
        report=dict(attempt=turn+1)
        stats["capacity_runs"].append(report)
        cut=min(pack_end,before+max(.19,.0035*n))
        starts=loadplan.solve_intervals(sess.neutral,base,seed+turn,cut,report,bool(turn%2))
        stats['exact_calls']+=int('branches' in report)
        if starts and now()<pack_end:
            candidate=loadplan.allocate(sess.neutral,starts,seed+turn,pack_end,report)
            stats['exact_calls']+=int("assignment" in report)
            if candidate and now()<pack_end:
                prior=sess.best[0]
                key=sess.offer(candidate,"capacity_cp")
                if key and key<prior and sess.best[0]==key:
                    sess.pool.append((key,sh._hint(space,candidate),candidate))
                    sess.pool.sort(key=lambda y:y[0])
                    stats["exact_improved"]+=1
                    report.update(improved=True,rank=list(key))
                if upper_met():good+=1
        report['seconds']=now()-before
        if good>=3:break
    space.rng=saved
    stats["both_quantity_bounds"]=bool(upper_met())
    t=phase("capacity",t)
    end=min(sess.search_end,now()+.18*sess.budget)
    for i in range(36):
        if upper_met() or not sess.best or now()>end:break
        prev=sess.best
        x=backward(space,sess.neutral,prev[1],rng,i,end)
        if not x:break
        stats["backward_attempts"]+=1
        key=sess.offer(x,"reverse_fill")
        if key is not None and key<=prev[0]:
            sess.pool.append((key,sh._hint(space,x),x))
            sess.pool.sort(key=lambda y:y[0])
            stats["backward_improvements"]+=int(key<prev[0])
    t=phase("reverse_fill",t)
    if not upper_met():sess.evolve()
    t=phase("ga_alns",t)
    sess.refine()
    phase("exact",t)
    if sess.best:stats.update(status="feasible",final_rank=list(sess.best[0]),
                              both_quantity_bounds=bool(upper_met()))
    stats["elapsed"]=now()-start
    return stats
