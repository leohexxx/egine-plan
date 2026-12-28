"""Restore staffing from a compact fixed-order schedule in data-dependent increments.

A move hands a consecutive part of a person's itinerary to one unused qualified
worker of the receiving unit. All saved candidates are replayed from scratch.
Prices used here guide the search only. The costing module prices the finished
schedules independently.
"""
from __future__ import annotations
from collections import defaultdict
from heapq import heappop,heappush
from itertools import count
from time import perf_counter
import sys
from bridge89 import E,OLD,v,e,upper88 as up,priority88

DIR=E/'分档'
DEFAULT={'overtime':60,'travel':30,'borrow':150,'borrow_hour':0}


def targets(start,end,bands):
    if type(bands)!=int or not 2<=bands<=51 or type(start)!=int or type(end)!=int or not 0<start<=end:
        raise ValueError('需有效人数区间及 2 至 51 个目标档位')
    width=end-start
    return sorted({start+(i*width+(bands-1)//2)//(bands-1) for i in range(bands)})


def tariff(raw):
    if not isinstance(raw,dict) or set(raw)-DEFAULT.keys():raise ValueError('搜索权重字段错误')
    weights=DEFAULT|raw
    if any(type(n) not in (int,float) or not 0<=n<=10**9 for n in weights.values()):
        raise ValueError('搜索权重须为有限非负值')
    return weights


class Recovery(up.Pool):
    def setup(self,weights):
        self.weights=weights
        self.queue=[]
        self.seq=count()
        self.generation=[0]*self.people
        self.inactive_cost=[]
        for i in range(self.people):
            # Historical work is still occupied when this person has zero new jobs.
            value=self.check(i,[])
            self.inactive_cost.append(value[1] if value else None)
        for i in up.bits(self.kept):
            self.enqueue(i)

    def cost_delta(self,a,b):
        return (a[0]-b[0])*self.weights['travel']+(a[1]-b[1])*self.weights['overtime']

    def enqueue(self,i):
        self.generation[i]+=1
        duties=sorted(self.taken[i],key=lambda z:self.start[self.jobs[z]])
        if len(duties)<2:return
        other={z for z in duties if self.company[i]!=self.post[z]}
        for a in range(len(duties)):
            home=self.post[duties[a]]
            domain=self.home[home]&~self.kept
            needs=0
            for b in range(a+1,len(duties)+1):
                if b-a==len(duties):break
                z=duties[b-1]
                if self.post[z]!=home:break
                domain&=self.trade[self.req[z][:2]]
                if not domain:break
                k=self.jobs[z]
                needs|=up.mask(self.start[k],self.start[k]+self.dur[k])
                part=duties[a:b]
                left=duties[:a]+duties[b:]
                calc=self.check(i,left)
                if calc is None:continue
                released=bool(other and not other.intersection(left))
                borrow=sum(self.dur[self.jobs[q]] for q in part if q in other)
                credit=(self.cost_delta(self.cost[i],calc[1])+60*self.weights['borrow']*released
                        +self.weights['borrow_hour']*borrow)
                # No extra on-site travel or overtime is an optimistic ranking,
                # not a cost bound on undiscovered schedules.
                tag=next(self.seq)
                payload=(i,self.generation[i],part,left,calc,domain,needs,credit)
                heappush(self.queue,(-credit,tag,payload,None))

    def recipient(self,payload):
        i,ver,part,left,remaining,domain,needs,credit=payload
        winner=None
        score=None
        for w in up.bits(domain&~self.kept):
            initial=self.inactive_cost[w]
            if initial is None or needs&~self.available[w]:continue
            if not all(self.eligible(w,z,self.start[self.jobs[z]],self.start[self.jobs[z]]+self.dur[self.jobs[z]]) for z in part):continue
            added=self.check(w,part)
            if added is None:continue
            charge=self.cost_delta(added[1],initial)
            rank=charge,added[1][1]-initial[1],added[1][0]-initial[0],added[1][2],w
            if score is None or rank<score:
                score=rank
                winner=credit-charge,w,added
                if not any(rank[:3]):break
        return winner

    def restore_one(self):
        while self.queue:
            negative,tag,payload,offer=heappop(self.queue)
            i,ver,part,left,remaining,domain,needs,credit=payload
            if ver!=self.generation[i]:continue
            if offer is None or self.mask[offer[1]]&self.kept:
                offer=self.recipient(payload)
                if offer is None:continue
                if self.queue and -offer[0]>self.queue[0][0]:
                    heappush(self.queue,(-offer[0],tag,payload,offer))
                    continue
            value,w,added=offer
            before=self.kept.bit_count()
            self.assign(i,left,remaining)
            self.assign(w,part,added)
            v.require(self.kept.bit_count()==before+1 and self.loan.bit_count()<=self.cap,'增员步骤异常')
            self.enqueue(i)
            self.enqueue(w)
            return True
        return False


def tune(case,option,m_baseline,cap,weights=None):
    """One cost-descent round at fixed headcount and times, no extra borrowers."""
    p=Recovery(case,option,cap,m_baseline['resume'])
    w=tariff(weights or {})
    ids=list(up.bits(p.kept))
    xcost=[p.check(i,[]) for i in range(p.people)]
    def price(i,tasks,calc):
        if not tasks:return 0
        loan=bool(any(p.company[i]!=p.post[z] for z in tasks))
        loan_min=sum(p.dur[p.jobs[z]] for z in tasks if p.company[i]!=p.post[z]) if loan else 0
        return (w['travel']*(calc[0]-xcost[i][1][0])+w['overtime']*(calc[1]-xcost[i][1][1])
                +60*w['borrow']*loan+w['borrow_hour']*loan_min)
    def spend(i):
        return price(i,p.taken[i],p.cost[i])
    value=[spend(i) for i in range(p.people)]
    # Single-position reallocation. Hold both headcount and company loan envelope.
    for z,j in enumerate(p.jobs):
        i=p.names[z]
        if len(p.taken[i])==1:continue
        keep=[k for k in p.taken[i] if k!=z]
        left=p.check(i,keep)
        if left is None:continue
        credit=value[i]-price(i,keep,left[1])
        if credit<=0:continue
        domain=p.domain(z)&~p.mask[i]&(p.home[p.post[z]]|p.loan)
        a=p.start[j]
        b=a+p.dur[j]
        needs=up.mask(a,b)
        gain=0
        for q in up.bits(domain):
            if needs&p.occupy[q] or needs&~p.available[q] or not p.eligible(q,z,a,b):continue
            tasks=p.taken[q]+[z]
            after=p.check(q,tasks)
            if not after:continue
            saved=credit+value[q]-price(q,tasks,after[1])
            if saved>gain:
                gain=saved
                winner=q,tasks,after
        if gain:
            q,tasks,after=winner
            p.assign(i,keep,left)
            p.assign(q,tasks,after)
            value[i],value[q]=spend(i),spend(q)
    # Two-person exchanges, including simultaneous posts at full utilization.
    # A borrowed employee can accept another external post only while already borrowed.
    same=defaultdict(list)
    for z,j in enumerate(p.jobs):same[p.start[j],p.req[z][0]].append(z)
    for slots in same.values():
        for at,z in enumerate(slots):
            j=p.jobs[z]
            i=p.names[z]
            a=p.start[j]
            b=a+p.dur[j]
            domain=p.domain(z)&~p.mask[i]&(p.home[p.post[z]]|p.loan)
            gain=0
            for k in slots[at+1:]:
                q=p.names[k]
                if not p.mask[q]&domain or not p.mask[i]&p.trade[p.req[k][:2]]:continue
                if p.post[k]!=p.company[i] and not p.mask[i]&p.loan:continue
                if not value[i] and not value[q]:continue
                if not p.eligible(q,z,a,b) or not p.eligible(i,k,a,a+p.dur[p.jobs[k]]):continue
                one=[k if u==z else u for u in p.taken[i]]
                c=p.check(i,one)
                if c is None:continue
                two=[z if u==k else u for u in p.taken[q]]
                t=p.check(q,two)
                if t is None:continue
                saved=value[i]+value[q]-price(i,one,c[1])-price(q,two,t[1])
                if saved>gain:
                    gain=saved
                    winner=q,one,c,two,t
            if gain:
                q,one,c,two,t=winner
                p.assign(i,one,c)
                p.assign(q,two,t)
                value[i],value[q]=spend(i),spend(q)
    # Rebind expensive routes to currently idle people in the same company.
    # Compare incremental travel and overtime against each person's locked history.
    unused=~p.kept
    for i in sorted(ids,key=lambda z:(-value[z],z)):
        old=value[i]
        if old<=0:continue
        tasks=p.taken[i]
        domain=p.home[p.company[i]]&unused
        needed=0
        for z in tasks:
            j=p.jobs[z]
            domain&=p.trade[p.req[z][:2]]
            needed|=up.mask(p.start[j],p.start[j]+p.dur[j])
        best=old
        for q in up.bits(domain):
            if xcost[q] is None or needed&~p.available[q]:continue
            if not all(p.eligible(q,z,p.start[p.jobs[z]],p.start[p.jobs[z]]+p.dur[p.jobs[z]]) for z in tasks):continue
            after=p.check(q,tasks)
            if not after:continue
            new=price(q,tasks,after[1])
            if new<best:
                best=new
                winner=q,after
                if not best:break
        if best<old:
            q,after=winner
            p.assign(i,[],(0,None))
            p.assign(q,tasks,after)
            unused=(unused&~p.mask[q])|p.mask[i]
    out=p.export()
    initial=option['m']
    final=out['m']
    v.require(initial['people']==final['people'] and final['loans']<=initial['loans'],'等人数优化超出范围')
    def spend_all(m):
        return w['travel']*m['travel']+w['overtime']*m['overtime']+60*w['borrow']*m['loans']+w['borrow_hour']*m['loanWork']
    v.require(spend_all(final)<=spend_all(initial)+1e-6,'等人数优化未通过成本复核')
    return out


def check_plan(case,source,base,seed,result,cap):
    metrics,clock,_=e.audit(case,result['rows'],result['briefings'],cap,fixed=True)
    v.require(metrics==result['m'] and clock['ok'] and not clock['warnings'],'班表统计与重算不符')
    v.require(metrics['work']==base['work'] and metrics['levels']==base['levels']
              and metrics['count']==base['count'] and not metrics['postponed'],'施工范围变化')
    v.require(all(metrics['resume'][k]<=f for k,f in base['resume'].items()),'机组拖期')
    original=up.schedule(source['rows'])
    revised=up.schedule(result['rows'])
    v.require(len(revised)==len(result['rows']) and revised==up.schedule(seed['rows']),'各档工序时刻不同')
    v.require(metrics['loans']<=cap<=base['loans'],'借调人数超过原上限')
    a,b=up.crew(source['rows']),up.crew(result['rows'])
    v.require(result['removed']==sorted(a-b) and result['added']==sorted(b-a) and
              result['shifted']==sum(original[k]!=revised[k] for k in original),'人数或时刻变化错误')
    return metrics


def run(case,request):
    if set(request)-{'source','seed','bands','weights','cap'}:raise ValueError('分档选项未知')
    begin=perf_counter()
    source=request['source']
    seed=request['seed']
    weights=tariff(request.get('weights',{}))
    sm,_,_=e.audit(case,source['rows'],source['briefings'],source.get('cap'),fixed=True)
    cap=request.get('cap',sm['loans'])
    v.require(type(cap)==int and 0<=cap<=sm['loans'],'需给出不增加借调人数的上限')
    compact,_,_=e.audit(case,seed['rows'],seed['briefings'],cap,fixed=True)
    v.require(all(compact['resume'][p]<=z for p,z in sm['resume'].items()),'压减种子超过原机组复机时刻')
    sizes=targets(compact['people'],sm['people'],request.get('bands',9))
    pool=Recovery(case,seed,cap,sm['resume'])
    initial=up.crew(source['rows'])
    unchanged=up.schedule(source['rows'])
    shift=sum(unchanged[k]!=when for k,when in up.schedule(seed['rows']).items())
    stamp=v.stamp(case)
    result=dict(source=stamp,anchor=v.stamp([source['rows'],source['briefings']]),
                seed=v.stamp([seed['rows'],seed['briefings']]),original=sm,cap=cap,
                targets=sizes,weights=weights,options=[],read_only=True,status='partial')
    for j,target in enumerate(sizes):
        if j==1:pool.setup(weights)
        while pool.kept.bit_count()<target and pool.restore_one():pass
        if pool.kept.bit_count()!=target:break
        x=pool.export()
        active=up.crew(x['rows'])
        v.require(x['m']['people']==target and sm['work']==x['m']['work'] and sm['levels']==x['m']['levels'],
                  '档位人数或施工范围错误')
        x.update(id=f'B{j:02d}',target=target,shifted=shift,
                 removed=sorted(initial-active),added=sorted(active-initial),seconds=round(perf_counter()-begin,5))
        result['options'].append(x)
    for raw in list(result['options']):
        x=tune(case,raw,sm,cap,weights)
        active=up.crew(x['rows'])
        x.update(id='C'+raw['id'][1:],target=raw['target'],shifted=shift,
                 removed=sorted(initial-active),added=sorted(active-initial),seconds=round(perf_counter()-begin,5))
        result['options'].append(x)
    result['elapsed']=round(perf_counter()-begin,5)
    if len(result['options'])==2*len(sizes):result['status']='feasible'
    v.require(stamp==v.stamp(case),'输入改变')
    return result


def sample(n):
    d,base=priority88.baseline(n)
    old=v.read(OLD/f'evidence/上界/{n}-保限.json.gz')
    v.require(v.stamp(d)==old['source'] and old['anchor']==v.stamp([base['rows'],base['briefings']]),'底表变化')
    best=next(x for x in old['options'] if x['id']==old['choice'])
    return d,dict(source=base,seed=best,bands=9)


def build_one(n):
    case,q=sample(n)
    r=run(case,q)
    print(n,r['status'],r['elapsed'],flush=True)
    for z in r['options']:
        m=z['m']
        print(z['id'],m['people'],m['loans'],m['travel'],m['overtime'],
              m['people']*120+m['loans']*150+m['travel']*0.5+m['overtime'],flush=True)
    v.require(r['status']=='feasible','未到达全部目标')
    DIR.mkdir(exist_ok=True,parents=True)
    v.save(DIR/f'{n}.json.gz',r)
    return r


def verify_saved():
    total=0
    for n in (500,1000):
        d,q=sample(n)
        src,seed=q['source'],q['seed']
        r=v.read(DIR/f'{n}.json.gz')
        base,_,_=e.audit(d,src['rows'],src['briefings'])
        compact,_,_=e.audit(d,seed['rows'],seed['briefings'])
        ids=[z['id'] for z in r['options']]
        v.require(r['source']==v.stamp(d) and r['anchor']==v.stamp([src['rows'],src['briefings']])
                  and r['seed']==v.stamp([seed['rows'],seed['briefings']]) and r['original']==base,'来源不匹配')
        v.require(r['status']=='feasible' and r['weights']==DEFAULT and len(set(ids))==len(ids),'未完成或档号错误')
        v.require(r['targets']==targets(compact['people'],base['people'],q['bands'])
                  and len(ids)==2*len(r['targets']) and r['cap']==base['loans'],'档位定义不符')
        for ix,(target,x) in enumerate(zip(r['targets']*2,r['options'],strict=True)):
            m=check_plan(d,src,base,seed,x,r['cap'])
            family,j=divmod(ix,len(r['targets']))
            label='BC'[family]+f'{j:02d}'
            v.require(x['cap']==r['cap'] and x['id']==label and x['target']==target==m['people'],'目标与班表不符')
            if family:
                b=r['options'][j]['m']
                def marginal(z):
                    return (DEFAULT['borrow']*z['loans']*60+DEFAULT['borrow_hour']*z['loanWork']
                            +DEFAULT['travel']*z['travel']+DEFAULT['overtime']*z['overtime'])
                v.require(m['loans']<=b['loans'] and marginal(m)<=marginal(b),'同档成本不应升高')
            total+=1
    return total


if __name__=='__main__':
    if '--verify' in sys.argv:print('PASS',verify_saved())
    else:
        for n in (500,1000):build_one(n)
