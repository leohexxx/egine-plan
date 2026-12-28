"""Cost-directed neighborhood search. Start with a hard-feasible roster and keep a verified best."""
from bridge89 import HOME,OLD,E,e,v,upper88
from prices89 import DEFAULT,require,rates,score,reconcile,yuan
from collections import Counter
from time import perf_counter
from copy import deepcopy
from upper88 import bits,mask
from itertools import islice

class Search(upper88.Pool):
    def __init__(self,d,seed,cap,limits,fen):
        super().__init__(d,seed,cap,limits)
        self.p=fen
        self.idle=[self.check(i,[]) for i in range(len(self.work))]
        self.changed=Counter()
        # Pre-existing locked events are outside mobilization. A blank assignment may still carry
        # non-billable historical work. This constant cancels between two rosters for the same person.
        self.cache=[self.fee(i,jobs,self.cost[i]) if jobs else 0 for i,jobs in enumerate(self.taken)]

    def fee(self,i,jobs,c):
        if not jobs:return 0
        fixed=self.idle[i]
        if fixed is None:raise ValueError('既有占用不适用简化日历')
        t,ot,_=c
        t0,o0,_=fixed[1]
        foreign=sum(self.dur[self.jobs[z]] for z in jobs if self.company[i]!=self.post[z])
        r=self.p
        return (60*r['person']+r['travel']*(t-t0)+r['overtime']*(ot-o0)+
                (60*r['loan'] if foreign else 0)+r['loan_hour']*foreign)

    def put(self,i,taken,calc,fee):
        self.assign(i,taken,calc)
        self.cache[i]=fee

    def slide(self,j):
        # Move the entire simultaneous crew together. Parent/child edges are checked
        # again for each attempt, including wait durations.
        if not self.shares[j]:return
        saved=self.shares[j]
        start=self.start[j]
        if len(saved)>1:
            self.shares[j]=saved[:1]
        try:times=self.times(j,True)
        finally:self.shares[j]=saved
        best=0
        for t in times:
            if t==start:continue
            self.start[j]=t
            apply=[]
            delta=0
            for z in saved:
                i=self.names[z]
                if not self.eligible(i,z,t,t+self.dur[j]):break
                calc=self.check(i,self.taken[i])
                if calc is None:break
                f=self.fee(i,self.taken[i],calc[1])
                apply.append((i,self.taken[i],calc,f))
                delta+=f-self.cache[i]
            else:
                if delta<best:
                    best=delta;choice=t,apply
        self.start[j]=start
        if best<0:
            self.start[j]=choice[0]
            for item in choice[1]:self.put(*item)
            self.changed['整道调时']+=1

    def relocate(self,z,flex,width):
        i=self.names[z];j=self.jobs[z]
        old=self.taken[i]
        start=self.start[j]
        rest=[x for x in old if x!=z]
        calc=self.check(i,rest)
        if not calc:return
        f0=self.fee(i,rest,calc[1])
        cut=self.cache[i]-f0
        tr,level,_=self.req[z]
        src_loan=bool(self.loan&self.mask[i])
        available_loans=self.cap-self.loan.bit_count()+int(src_loan)-int(any(self.post[x]!=self.company[i] for x in rest))
        home=self.home[self.post[z]]
        pool=self.trade[tr,level]&~self.mask[i]
        if not available_loans:pool&=home|self.loan
        # First look for a saving among active people, then consider calling in somebody new.
        groups=[pool&home&self.kept,pool&~home&self.kept]
        if cut>=self.p['person']*60:groups.append(pool&home&~self.kept)
        best=0
        times=self.times(j,flex)[:3]
        for t in times:
            self.start[j]=t
            end=t+self.dur[j]
            needed=mask(t,end)
            for group in groups:
                tried=0
                for w in bits(group):
                    if self.occupy[w]&needed or needed&~self.available[w] or not self.eligible(w,z,t,end):continue
                    if self.idle[w] is None:continue
                    dest=self.taken[w]+[z]
                    test=self.check(w,dest)
                    if not test:continue
                    trial=self.fee(w,dest,test[1])
                    delta=trial-self.cache[w]-cut
                    if delta<best:
                        choice=(w,dest,test,trial);best=delta;at=t
                    tried+=1
                    if tried>=width:break
        self.start[j]=start
        if best<0:
            self.start[j]=at
            self.put(i,rest,calc,f0)
            self.put(*choice)
            self.changed['岗位换派']+=1

    def sweep(self,iteration,flex,width):
        sign=-1 if iteration%2 else 1
        order=sorted(range(len(self.jobs)),key=lambda z:(
            -bool(self.post[z]!=self.company[self.names[z]]),
            -self.cache[self.names[z]]//len(self.taken[self.names[z]]),sign*z))
        if flex:
            for j in range(len(self.keys))[::sign]:self.slide(j)
        for z in order:self.relocate(z,flex,width)


def run(case,source,seed,prices,*,cap=None,rounds=2,width=5,flex=True):
    t=perf_counter()
    raw=v.stamp(case)
    p=rates(prices)
    require(type(rounds)==int and 1<=rounds<=8 and type(width)==int and 1<=width<=50 and type(flex)==bool,'搜索参数错误')
    base,_=reconcile(case,source['rows'],source['briefings'],source.get('cap'))
    if cap is None:cap=base['loans']
    require(type(cap)==int and 0<=cap<=len(case['workers']),'借调上限无效')
    before,_=reconcile(case,seed['rows'],seed['briefings'],cap)
    require(all(t<=base['resume'][k] for k,t in before['resume'].items()),'起算方案超出复机期限')
    s=Search(case,seed,cap,base['resume'],p)
    initial=score(before,p)
    cost=initial
    out=[]
    for i in range(rounds):
        old=sum(s.cache)
        s.changed.clear()
        s.sweep(i,flex,width)
        if sum(s.cache)==old:break
        sol=s.export()
        new=score(sol['m'],p)
        require(new-cost==sum(s.cache)-old and new<cost,'局部费用与时间轴费用不一致')
        sol.update(id=f'L{i+1}',operations=dict(s.changed),cost=new,seconds=round(perf_counter()-t,4))
        out.append(sol)
        cost=new
    require(raw==v.stamp(case),'输入变更')
    return dict(source=raw,start=v.stamp([seed['rows'],seed['briefings']]),initial=initial,final=cost,prices=prices,
                options=out,settings=dict(rounds=rounds,width=width,cap=cap,flex=flex),status='improved' if out else 'unchanged')
