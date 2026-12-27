"""Same V7 resource-constrained schedule generator for alternative search policies."""
from collections import Counter,defaultdict
from math import exp
from random import Random
from time import perf_counter as now
import boot
from planner.scoring import metrics,rank,penalty
from planner.rapid import MaskNetwork
from planner.memory_ga import solve as v7,validate

METHODS=('SGS','GA','SA','TS','ALNS','CP','MIP','GA_ALNS','ALNS_CP','GA_CP','ALNS_MIP')
DROPS=('random','cost','related','crowded','late')
REPAIR=('short','jitter','rotate','priority')


def choose(rng,w):
    return rng.choices(list(w),weights=list(w.values()))[0]


def loss(a,b,net):
    """Acceptance energy only. The reported best always uses the exact V7 tuple."""
    if a[0]!=b[0]:
        return (a[0]-b[0])*5
    if a[1]!=b[1]:
        return a[1]-b[1]
    if a[2]!=b[2]:
        return .35*(a[2]-b[2])/net.tick
    return .08*(a[3]-b[3])/max(1,len(net.orders)**.5)


class Space:
    def __init__(self,d,seed):
        self.rng=Random(seed)
        self.net=n=MaskNetwork(d)
        self.orders=list(n.orders)
        self.work={k:sum(s["minutes"]*sum(s["crew"].values()) for s in o["steps"]) for k,o in n.orders.items()}
        self.deduct={k:sorted({t for s in o["steps"] for t in s["crew"]}) for k,o in n.orders.items()}
        self.duration=max(self.work.values(),default=0)+1
        self.adj=defaultdict(set)
        self.children=defaultdict(set)
        self.fields={}
        for k in self.orders:
            self.fields[k]=[n.oid[k],n.tail+n.oid[k]]+[n.sid[k,s["id"]] for s in n.orders[k]["steps"]]
            for p in n.ancestors[k]:
                self.children[p].add(k)
                self.adj[p].add(k)
                self.adj[k].add(p)
            self.adj[k].update(n.mutex[k])
        self.destroy={k:1.0 for k in DROPS}
        self.repair={k:1.0 for k in REPAIR}
        self.stats=Counter()

    def start(self,i):
        n=self.net
        if i==0:
            return [0.0]*n.length
        g=[self.rng.random() for _ in range(n.length)]
        if i==1 or i%6==4:
            for k in self.orders:
                g[n.oid[k]]=(self.work[k]+self.rng.random())/self.duration
        if i%3==1:
            g[n.tail:]=[0.0]*len(self.orders)
        return g

    def neighbor(self,g):
        q=g.copy()
        x=self.rng
        k=x.choice(self.orders)
        op=x.randrange(4)
        if op==0:
            other=x.choice(self.orders)
            i,j=self.net.oid[k],self.net.oid[other]
            q[i],q[j]=q[j],q[i]
            return q,tuple(sorted((k,other)))
        for key in x.sample(self.orders,max(1,len(self.orders)//(15 if op==3 else 100)))+[k]:
            cols=self.fields[key] if op!=2 else self.fields[key][:2]
            for i in cols:q[i]=x.random()
        return q,(k,str(op))

    def cross(self,pool):
        def select():
            return min(self.rng.choices(pool,k=3),key=lambda v:v[0])[1]
        a,b=select(),select()
        child=[s if self.rng.random()<.68 else t for s,t in zip(a,b)]
        for _ in range(max(1,len(child)//self.rng.choice([25,65,180]))):
            child[self.rng.randrange(len(child))]=self.rng.random()
        self.stats["crossovers"]+=1
        return child

    def unlock(self,rows,drop,count):
        x=self.rng
        n=self.net
        active={r["order"] for r in rows}
        candidates=sorted(active)
        if not candidates:return set()
        if drop=="random":
            free=set(x.sample(candidates,min(len(candidates),count)))
        else:
            weights=defaultdict(float)
            if drop=="related":
                node=x.choice(candidates)
                others=self.adj[node]|{node}
                for k in candidates:
                    weights[k]=3*(k in others)+(self.deduct[k]==self.deduct[node])+x.random()
            elif drop=="late":
                for r in rows:
                    weights[r["order"]]=max(weights[r["order"]],r["finish"]+x.random()*n.tick)
            elif drop=="crowded":
                occupancy=Counter()
                for r in rows:
                    for t in range(r["begin"],r["finish"],n.tick):
                        occupancy[t]+=sum(map(len,r["crew"].values()))
                t=max(occupancy,key=lambda v:occupancy[v]+x.random())
                for r in rows:
                    if r["begin"]<=t<r["finish"]: weights[r["order"]]+=1+x.random()
            else:
                for r in rows:
                    oid=r["order"]
                    weights[oid]+=sum(penalty(n.data,n.orders[oid],n.workers[w],role)
                                      for role,ids in r["crew"].items() for w in ids)
                for oid in candidates:weights[oid]+=.4*self.work[oid]/self.duration
            free=set(sorted(candidates,key=lambda k:weights[k]+.3*x.random(),reverse=True)[:count])
        # Frozen successors must not depend on a predecessor that may move.
        todo=list(free)
        while todo:
            more=(self.children[todo.pop()] & active)-free
            todo.extend(sorted(more))
            free.update(more)
        return free

    def destroy_repair(self,p,genes,op,how):
        x=self.rng;n=self.net
        k=max(1,int(len(self.orders)*x.choice((.03,.09,.18,.32))))
        drop=self.unlock(p,op,k)
        locked=[r for r in p if r["order"] not in drop]
        q=genes.copy()
        active={r["order"] for r in locked}
        for oid in self.orders:
            if oid in active:continue
            i=n.oid[oid]
            if how=="short":q[i]=(self.work[oid]+x.random())/self.duration
            elif how=="priority":q[i]=(x.random()+(oid in drop))/2
            else:q[i]=x.random()
            if how!="rotate":
                for j in self.fields[oid][2:]:q[j]=x.random()
            q[n.tail+i]=0.0 if how=="short" else x.random()
        return q,locked

    def reward(self,op,how,value):
        for key,weights in ((op,self.destroy),(how,self.repair)):
            weights[key]=.85*weights[key]+.15*value
            self.stats[key]+=1

    def subproblem(self,rows,op,size):
        active={r["order"] for r in rows}
        miss=[k for k in self.orders if k not in active]
        self.rng.shuffle(miss)
        miss.sort(key=lambda k:self.net.orders[k]["priority"])
        free=self.unlock(rows,op,max(1,size//2) if miss else size)
        for k in miss:
            if len(free)>=size:break
            free.add(k)
        todo=list(free)
        while todo:
            more=self.net.ancestors[todo.pop()]-active-free
            todo.extend(sorted(more))
            free.update(more)
        return free

def run(d,method,seed,deadline,emit):
    if method in ("CP","MIP"):
        from short_exact import run as direct
        return direct(d,method,seed,deadline,emit)
    if method not in METHODS:raise ValueError(method)
    start=now()
    duration=deadline-start
    exact=method.split("_")[-1] if method in ("ALNS_CP","GA_CP","ALNS_MIP") else None
    base=method.split("_")[0] if exact else method
    stats=Counter()
    best=None
    def report(rows,briefings,meta):
        nonlocal best
        if now()>=deadline:return
        key=rank(metrics(d,rows))
        if best and key>=best[0]:return
        if validate(d,rows):
            stats["rejected"]+=1
            return
        best=(key,rows)
        emit(rows,[],meta)
        stats["improvements"]+=1
    if base=="GA":
        until=start+duration*(.45 if exact else 1)
        def receive(event,rows,score):
            report(rows,[],dict(phase="V7_GA",at=event["at"]))
        if now()<until:
            res=v7(d,seed=seed,seconds=max(.001,until-now()),evaluations=10000000,
                 on_improve=receive)
            stats.update(attempts=res["attempts"],crossovers=res["crossovers"])
        if not exact:return dict(stats)
    space=Space(d,seed)
    rng=space.rng
    n=space.net
    def candidate(g,lock=(),phase=None):
        if now()>=deadline:return None
        rows=n.decode(g,lock)
        stats["attempts"]+=1
        if rows is None:return None
        key=rank(metrics(d,rows))
        if best is None or key<best[0]:
            report(rows,[],dict(phase=phase or base,at=stats["attempts"]))
        # All intermediary schedules are subject to full checks before publication.
        return (key,g,rows)
    if base!="GA":
        pool=[]
        current=None
        champion=None
        tabu={}
        epochs=0
        until=start+duration*(.45 if exact else 1.0)
        while now()<until:
            epochs+=1
            initial=epochs<=3 or current is None
            op=how=None
            prior=best[0] if best else None
            if initial or base=="SGS":
                new=candidate(space.start(epochs-1),phase="start" if initial else base)
            elif base=="TS":
                neighbors=[]
                for _ in range(5):
                    if now()>=until:break
                    g,item=space.neighbor(current[1])
                    z=candidate(g)
                    if z and (tabu.get(item,0)<=epochs or prior is None or z[0]<prior):
                        neighbors.append((z,item))
                if not neighbors:continue
                new,move=min(neighbors,key=lambda v:v[0][0])
                tabu[move]=epochs+7+rng.randrange(6)
                stats["tabu_moves"]+=1
            elif base=="SA":
                q,_=space.neighbor(current[1])
                new=candidate(q)
            else:
                op=choose(rng,space.destroy)
                how=choose(rng,space.repair)
                genes=current[1]
                if base=="GA_ALNS" and len(pool)>=2:
                    genes=space.cross(pool)
                if base=="GA_ALNS" and epochs%4==0:
                    new=candidate(genes,phase="cross")
                else:
                    q,pins=space.destroy_repair(current[2],genes,op,how)
                    new=candidate(q,pins,phase="repair")
                    stats["repairs"]+=1
            take=False
            if new:
                if best is not None and best[1] is new[2]:
                    # Retain score, decoding genes and the matching rows as one snapshot.
                    champion=new
                if base=="GA_ALNS":
                    pool.append(new)
                    pool.sort(key=lambda x:x[0])
                    del pool[18:]
                take=current is None or new[0]<=current[0] or base=="TS"
                if not take and not initial and base not in ("TS","SGS"):
                    temp=1.6*(.015**min(1,(now()-start)/max(.001,until-start)))
                    take=rng.random()<exp(-loss(new[0],current[0],n)/temp)
                    if take:stats["uphill"]+=1
                if take:current=new
            if op:
                space.reward(op,how,10 if best and (prior is None or best[0]<prior) else 2 if take else .4)
            if epochs%51==0 and champion is not None and current:
                current=champion
                stats["restart_best"]+=1
        stats.update(space.stats)
        stats["epochs"]=epochs
    if not exact:return dict(stats)
    from short_exact import run as direct
    if not best and now()<deadline:
        result=direct(d,exact,seed,deadline,report)
        return dict(stats,exact_fallback=result)
    calls=[]
    while best and now()<deadline-.03:
        prior=best[0]
        op=choose(rng,space.destroy)
        size=min(len(space.orders),rng.choice([4,6,10,15]) if len(space.orders)>40 else rng.choice([6,10,20,35]))
        free=space.subproblem(best[1],op,size)
        left=deadline-now()
        end=min(deadline,now()+max(.45,min(duration*.20,4.5)))
        if left<.10:break
        def repair(rows,briefings,meta):
            report(rows,[],dict(phase="local_"+exact,freed=len(free)))
        z=direct(d,exact,seed+len(calls),end,repair,incumbent=best[1],free=free)
        better=best[0]<prior
        calls.append({k:z.get(k) for k in ("status","raw_status","variables","seconds","neighborhood_optimal")}|
                     dict(freed=len(free),improved=better,op=op))
        space.destroy[op]=.8*space.destroy[op]+.2*(10 if better else .5)
        if len(free)==len(space.orders) and z.get("neighborhood_optimal"):break
        if len(calls)>=400:break
    return dict(stats,local_calls=len(calls),local_improved=sum(q["improved"] for q in calls),
                local_status=dict(Counter(q['status'] for q in calls)),local_log=calls)
