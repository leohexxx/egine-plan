"""Pack interval demands using main-trade capacities, then find actual named staff."""
import v81base
from collections import Counter,defaultdict
from time import perf_counter as now
from ortools.sat.python import cp_model
from random import Random
from planner.qualification import qualified


def selection(net,rows):
    # Do not replace a higher-priority choice to simplify the capacity search.
    known={r["order"] for r in rows}
    active=known|{k for k,x in net.orders.items() if x['priority']=='P2' and not net.mutex[k]}
    while True:
        drop={k for k in active if net.ancestors[k]-active}
        if not drop:return active
        active-=drop


def graph(net,rows):
    active=selection(net,rows)
    keys=[k for k in net.steps if k[0] in active]
    pred={k:set(net.pred[k]) for k in keys}
    by_id=defaultdict(list)
    for r in rows:by_id[r["order"]].append(r)
    for a,b in net.data.get('mutex',[]):
        for x in by_id[a]:
            for y in by_id[b]:
                i,j=(x,y) if x["begin"]<y["begin"] else (y,x)
                pred[j['order'],j['step']].add((i['order'],i['step']))
    order=[k for k in keys if not pred[k]]
    degree={k:len(pred[k]) for k in keys}
    suc=defaultdict(list)
    for k,parents in pred.items():
        for p in parents:suc[p].append(k)
    lo,hi={},{}
    for k in order:
        lo[k]=max((lo[p]+net.duration[p] for p in pred[k]),default=net.first)
        for a in suc[k]:
            degree[a]-=1
            if not degree[a]:order.append(a)
    if len(order)!=len(keys):return None
    for k in reversed(order):
        hi[k]=min((hi[p] for p in suc[k]),default=net.end)-net.duration[k]
        if hi[k]<lo[k]:return None
    return order,pred,lo,hi


def capacities(net,levels):
    cap=Counter()
    out=Counter()
    for w in net.workers.values():
        tr=w.get("main")
        if not tr or tr not in w["trades"]:continue
        buckets=[(tr,lev) for lev in levels[tr] if w['trades'][tr]>=lev]
        for k in buckets:cap[k]+=1
        for i in range(net.first,net.end):
            a,b=net.tick*i,net.tick*(i+1)
            if not any(l<=a and b<=r for l,r in w["available"]) or not qualified(w,tr,a,b):
                for k in buckets:out[k,i]+=1
    return cap,out


def solve_intervals(net,rows,seed,until,stats,shuffle=False):
    g=graph(net,rows)
    if g is None:
        stats["status"]="precedence_window"
        return
    order,pred,lo,hi=g
    levels=defaultdict(lambda:{0})
    for k in order:
        for tr,(l,count) in net.steps[k].get("grades",{}).items():
            if count:levels[tr].add(l)
    cap,outs=capacities(net,levels)
    model=cp_model.CpModel()
    intervals=defaultdict(list)
    demand=defaultdict(list)
    var={}
    if shuffle:
        order=order.copy()
        Random(seed).shuffle(order)
    var={k:model.new_int_var(lo[k],hi[k],"") for k in order}
    for k in order:
        if now()>=until:return
        x=var[k]
        for p in sorted(pred[k]):model.add(x>=var[p]+net.duration[p])
        block=model.new_fixed_size_interval_var(x,net.duration[k],"")
        for tr,n in net.steps[k].get("crew",{}).items():
            l,count=net.steps[k].get('grades',{}).get(tr,(0,0))
            for cut in sorted(levels[tr]):
                if cut>l:continue
                intervals[tr,cut].append(block)
                demand[tr,cut].append(n if cut==0 else count)
    for (tr,t),n in outs.items():
        intervals[tr].append(model.new_fixed_size_interval_var(t,1,""))
        demand[tr].append(n)
    for tr,blocks in intervals.items():model.add_cumulative(blocks,demand[tr],cap[tr])
    if until-now()<.025:return
    solver=cp_model.CpSolver()
    cfg=solver.parameters
    cfg.num_search_workers=1
    cfg.random_seed=seed%2147483647
    cfg.max_time_in_seconds=until-now()
    cfg.cp_model_presolve=False
    status=solver.solve(model)
    stats.update(status=solver.status_name(status),steps=len(var),branches=solver.num_branches)
    if status in (cp_model.FEASIBLE,cp_model.OPTIMAL):
        return {k:solver.value(x) for k,x in var.items()}


def allocate(net,starts,seed,until,stats):
    # Split by actual role eligibility, not just the displayed trade or grade.
    # Members of one class are interchangeable for hard role coverage at
    # every used interval, including certificate validity and availability.
    buckets=defaultdict(list)
    main=defaultdict(int)
    for wid,w in net.workers.items():main[w.get("main")]|=net.bit[wid]
    for k,t in starts.items():
        for j,(_,tr,fit,pref) in enumerate(net.roles[k]):
            mask=main[tr]&fit[t]
            if not mask:return
            buckets[tr,t,net.duration[k],mask].append((k,j))
    groups={k:[v] for k,v in main.items()}
    for tr,t,l,mask in buckets:
        parts=groups[tr]
        groups[tr]=[x for group in parts for x in (group&mask,group&~mask) if x]
        if len(groups[tr])>60 or now()>=until:return
    m=cp_model.CpModel()
    constraints=defaultdict(list)
    var=defaultdict(dict)
    for key,roles in buckets.items():
        tr,t,l,mask=key
        for group in groups[tr]:
            if not group&mask:continue
            a=m.new_int_var(0,min(group.bit_count(),len(roles)),"")
            var[key][group]=a
            for i in range(t,t+l):constraints[group,i].append(a)
        m.add(sum(var[key].values())==len(roles))
    for (group,t),terms in constraints.items():
        m.add(sum(terms)<=group.bit_count())
    s=cp_model.CpSolver()
    s.parameters.num_search_workers=1
    s.parameters.random_seed=seed%2147483647
    left=until-now()
    if left<.03:return
    s.parameters.max_time_in_seconds=left
    code=s.solve(m)
    stats['assignment']=s.status_name(code)
    if code not in (cp_model.FEASIBLE,cp_model.OPTIMAL):return
    assigned={}
    busy=[0]*net.end
    for key in sorted(buckets,key=lambda x:(x[1],x[3].bit_count(),-x[2],x[0])):
        if now()>=until:return
        tr,t,l,mask=key
        quota={g:s.value(v) for g,v in var[key].items() if s.value(v)}
        for k,j in buckets[key]:
            assert quota
            free=sum(quota)&~busy[t]
            for tier in net.roles[k][j][3]:
                ids=tier&free
                if ids:break
            if not ids:return
            bit=ids&-ids
            group=next(g for g in quota if bit&g)
            quota[group]-=1
            if not quota[group]:del quota[group]
            for i in range(t,t+l):busy[i]|=bit
            assigned[k,j]=bit
    stats['staff_changes']=improve_staff(net,starts,assigned,busy,main,seed,until)
    crews=defaultdict(lambda:defaultdict(list))
    for (k,j),bit in assigned.items():
        crews[k][net.roles[k][j][1]].append(net.names[bit.bit_length()-1])
    return [dict(order=k[0],step=k[1],crew=dict(crews[k]),begin=t*net.tick,
                 finish=(t+net.duration[k])*net.tick) for k,t in starts.items()]



def improve_staff(net,starts,worker,busy,main,seed,until):
    """Try better history matches by repairing each displaced role, never dropping a role."""
    owner={}
    possible={}
    def set_worker(job,bit):
        worker[job]=bit
        for t in coverage[job]:
            busy[t]|=bit
            owner[t,bit]=job
    coverage={}
    for job,bit in worker.items():
        k,j=job
        _,tr,fit,tiers=net.roles[k][j]
        coverage[job]=range(starts[k],starts[k]+net.duration[k])
        possible[job]=tuple(x&main[tr]&fit[starts[k]] for x in tiers)
        set_worker(job,bit)
    def remove(job):
        bit=worker[job]
        for t in coverage[job]:
            busy[t]&=~bit
            del owner[t,bit]
    seq=list(worker)
    rng=Random(seed)
    moves=0
    for _ in range(4):
        last=moves
        rng.shuffle(seq)
        for job in seq:
            if now()>=until:return moves
            prior=worker[job]
            improved=False
            for group in possible[job]:
                if improved or group&prior:break
                options=group
                for _ in range(12):
                    if not options:break
                    b=options&-options
                    options^=b
                    impacted={owner[t,b] for t in coverage[job] if busy[t]&b}
                    replacements={}
                    for other in sorted(impacted):
                        occupied=b
                        for i in coverage[other]:
                            taken=busy[i]
                            if i in coverage[job]:taken&=~prior
                            occupied|=taken
                        for mask in possible[other]:
                            available=mask&~occupied
                            if available:
                                replacements[other]=available&-available
                                break
                            if mask&b:break
                        if other not in replacements:break
                    if len(replacements)<len(impacted):continue
                    remove(job)
                    for other,new in replacements.items():
                        remove(other)
                        set_worker(other,new)
                    set_worker(job,b)
                    improved=True
                    moves+=1
                    break
        if last==moves:break
    return moves
