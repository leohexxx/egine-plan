"""Fixed-scope, multi-plan construction using trade/shift masks and actual worker routes."""
from collections import Counter,defaultdict
from graphlib import TopologicalSorter
from pathlib import Path
from time import perf_counter
from functools import lru_cache
from math import ceil
import random, sys
HOME=Path(__file__).resolve().parent
OLD=HOME.parent/'调度引擎V8.4'
sys.path.insert(0,str(OLD))
import views84 as v
from planner.qualification import qualified,certificate_needs,certified
from joint84 import _merge


def sample(n):
    if n==100:
        return v.load()
    if n not in (500,1000):
        raise ValueError('未提供此规模的标准样例')
    return v.read(OLD.parent/f'调度引擎V7/results/shared_scale/{n}.input.json.gz')


def indices(mask):
    while mask:
        bit=mask & -mask
        yield bit.bit_length()-1
        mask^=bit


class Allocator:
    def __init__(self,raw,seed=113,edges=()):
        self.raw=raw
        data=self.d=v.adaptive.context(raw)
        self.q=q=data.get('tick',30)
        self.rules=data['rules']
        self.maxuse=min(self.rules['max_work'],self.rules['rolling'])
        self.travel=self.rules['transfer']
        self.workers=ws=list(data['workers'])
        random.Random(seed).shuffle(ws)
        self.who=who={w['id']:i for i,w in enumerate(ws)}
        self.n=n=len(ws)
        self.all=(1<<n)-1
        self.firm=defaultdict(int)
        self.primary=defaultdict(int)
        self.hist=defaultdict(int)
        self.free=[]
        self.daily=[[] for _ in ws]
        self.norm=[]
        self.site=[]
        self.sites={}
        self.licenses=defaultdict(int)
        self.avail_cache={}
        self.elig_cache={}
        self.charge=lru_cache(maxsize=180000)(self._charge)
        if not n or len(who)!=n or not data['plans'] or q<=0:
            raise ValueError('机组或人员编号异常')
        for i,w in enumerate(ws):
            b=1<<i
            self.firm[w['company']]|=b
            self.primary[w.get('main')]|=b
            for h in w.get('history',[]):
                self.hist[h]|=b
            self.free.append(_merge(w['normal']+w.get('overtime',[])))
            self.norm.append(_merge(w['normal']))
            if not w.get('reserve') and not w.get('simulated') and w.get('dispatchable',True):
                for t,g in w['trades'].items():
                    for level in range(1,g+1):
                        self.licenses[t,level]|=b
        for e in data.get('events',[]):
            self.daily[who[e['worker']]].append((e['begin'],e['finish'],self.location(e)))
        self.orders=orders={}
        self.machines={}
        self.jobs=jobs={}
        self.groups={}
        self.talks={}
        self.src={}
        self.pre=defaultdict(set)
        self.next=defaultdict(set)
        self.length={}
        self.first={}
        self.last={}
        self.roles={}
        self.maxgrade=Counter()
        self.counts=Counter()
        ends=defaultdict(list)
        self.starts={p['plan']:p['begin'] for p in data['plans']}
        if len(self.starts)!=len(data['plans']):
            raise ValueError('重复计划号')
        for p in data['plans']:
            a=p['begin']+p['delivery']
            end=p['begin']+p['window']-p['restart']
            for o in p['orders']:
                k=o['id']
                if k in orders or not o['steps']:
                    raise ValueError('委托单重复或缺工序')
                orders[k]=o
                self.machines[k]=p
                if o.get('briefing',0):
                    g=self.groups[k]=(p['plan'],o['team'])
                    self.talks[g]=(a,a+o['briefing'],self.location(p))
                site=self.location(p,o['equipment'])
                for step in o['steps']:
                    j=k,step['id']
                    if j in jobs or step['minutes']<=0:
                        raise ValueError('工序重复或时长错误')
                    jobs[j]=step
                    self.src[j]=site
                    ends[k,step['end']].append(j)
                    self.length[j]=step['minutes']
                    self.first[j]=max(a+o.get('briefing',0),step.get('earliest',a))
                    self.last[j]=min(end,step.get('latest_finish',end))-step['minutes']
                    roles=[]
                    cert=certificate_needs(o,step)
                    for t,num in step['crew'].items():
                        grade,need=step.get('grades',{}).get(t,[1,num])
                        if not 0<=need<=num:
                            raise ValueError('工种和等级人数矛盾')
                        self.maxgrade[t]=max(self.maxgrade[t],grade)
                        for level in [grade]*need+[1]*(num-need):
                            roles.append((t,level,tuple(cert.get(t,[]))))
                            self.counts[t,level]+=1
                    self.roles[j]=sorted(roles,key=lambda r:self.licenses[r[:2]].bit_count())
        for j,step in jobs.items():
            self.pre[j].update(ends[j[0],step['start']])
            for link in orders[j[0]].get('requires',[]):
                if link['at']==step['start']:
                    prev=ends[link['order'],link['node']]
                    if not prev:
                        raise ValueError('缺少前置项目节点')
                    self.pre[j].update(prev)
        for e in edges:
            a,b=(e['from'],e['end']),(e['to'],e['start'])
            if a not in jobs or b not in jobs:
                raise ValueError('补充搭接不存在')
            self.pre[b].add(a)
        self.topo=list(TopologicalSorter({j:sorted(self.pre[j]) for j in jobs}).static_order())
        self.minend=Counter()
        self.rare={}
        self.tail={}
        self.room={}
        for j in self.topo:
            for a in self.pre[j]:
                self.next[a].add(j)
                self.first[j]=max(self.first[j],self.first[a]+self.length[a])
            p=self.machines[j[0]]
            self.minend[p['plan']]=max(self.minend[p['plan']],self.first[j]+self.length[j]+p['restart'])
        for j in reversed(self.topo):
            t=self.last[j]
            for a in self.pre[j]:
                self.last[a]=min(self.last[a],t-self.length[a])
            if self.first[j]>t:
                raise ValueError('依赖链超出窗口 '+str(j))
            self.tail[j]=self.length[j]+max((self.tail[b] for b in self.next[j]),default=0)
            self.rare[j]=min([self.licenses[t,g].bit_count() for t,g,c in self.roles[j]]
                             +[self.rare[b] for b in self.next[j]]+[n+1])
            p=self.machines[j[0]]
            self.room[j]=self.minend[p['plan']]-p['restart']-self.tail[j]-self.first[j]
        if not jobs or set(self.minend)!=set(self.starts):
            raise ValueError('本批没有可排工序')
        self.lower=sum(self.minend[p]-a for p,a in self.starts.items())
        self.dist=lru_cache(maxsize=50000)(self._dist)

    def close(self):
        self.charge.cache_clear()
        self.dist.cache_clear()

    def location(self,p,equipment=None):
        a=p.get('plant'),p.get('unit'),equipment or p.get('equipment','*')
        if a not in self.sites:
            self.sites[a]=len(self.site)
            self.site.append(a)
        return self.sites[a]

    def _dist(self,l,r):
        p,u,a=self.site[l]
        q,v,b=self.site[r]
        if p!=q:
            return self.travel[2]
        if u!=v:
            return self.travel[1]
        if a==b or '*' in (a,b):
            return 0
        return self.travel[0]

    def _charge(self,i,a,b):
        if not any(x<=a and b<=y for x,y in self.free[i]):
            return -1
        w=self.workers[i]
        if any(x<b and a<y for field in ('unavailable','busy') for x,y in w.get(field,())):
            return -1
        return b-a-sum(max(0,min(b,y)-max(a,x)) for x,y in self.norm[i])

    def cost(self,i,seq):
        # Every candidate reprices the following trip as well as the approach.
        ot=move=used=0
        end=None
        for a,b,site in sorted(seq):
            trip=0 if end is None else self.dist(prev,site)
            if end is not None and end>a-trip:
                return None
            fee=self.charge(i,a-trip,b)
            if fee<0:
                return None
            ot+=fee
            used+=b-a+trip
            move+=trip
            prev=site
            end=b
        if used>self.maxuse:
            # A long horizon may contain an effective rest or the end of a rolling day.
            from planner.timeline import _limits
            events=[]
            for a,b,site in sorted(seq):
                move_in=self.dist(prev,site) if events else 0
                events.append(dict(begin=a-move_in,finish=b))
                prev=site
            errors=[]
            _limits(self.workers[i],events,self.rules,self.workers[i].get('unavailable',[]),errors)
            if errors:
                return None
        return ot,move

    def free_mask(self,a,b):
        if (a,b) not in self.avail_cache:
            self.avail_cache[a,b]=sum(1<<i for i in range(self.n) if self.charge(i,a,b)>=0)
        return self.avail_cache[a,b]

    def pool(self,role,a,b):
        key=role,a,b
        if key not in self.elig_cache:
            t,g,cert=role
            active=self.free_mask(a,b)&self.licenses[t,g]
            self.elig_cache[key]=sum(1<<i for i in indices(active)
               if qualified(self.workers[i],t,a,b) and (not cert or certified(self.workers[i],list(cert),a,b)))
        return self.elig_cache[key]

    def build(self,cap,mode=0,seed=113,deadline=float('inf'),extra_delay=0):
        import heapq
        if type(cap)!=int or cap<0 or cap>self.n:
            raise ValueError('借调人数上限错误')
        rng=random.Random(seed)
        q=self.q
        due=self.first.copy()
        todo=[]
        num={}
        chart=[list(s) for s in self.daily]
        charges=[self.cost(i,seq) for i,seq in enumerate(chart)]
        if None in charges:
            return None,'锁定任务与班次或工时冲突'
        borrowed=0
        occupied=defaultdict(int)
        groups=defaultdict(int)
        sites=defaultdict(int)
        assigned=defaultdict(int)
        used=0
        meetings={}
        for g,(a,b,site) in self.talks.items():
            wait=(extra_delay.get(g,0) if isinstance(extra_delay,dict) else extra_delay)*q
            meetings[g]=(a+wait,b+wait,site)
        def block(t):
            m=0
            for z in range(t[0]//q,ceil(t[1]/q)):
                m|=occupied[z]
            return m
        def place(i,t):
            chart[i].append(t)
            for z in range(t[0]//q,ceil(t[1]/q)):
                occupied[z]|=1<<i
        for i,seq in enumerate(self.daily):
            for t in seq:
                for z in range(t[0]//q,ceil(t[1]/q)):
                    occupied[z]|=1<<i
        def push(j):
            ready=due[j]
            room=self.room[j]-(ready-self.first[j])
            scarce=self.rare[j]/max(self.n,1)
            noise=rng.random()
            urgency=0 if scarce<.14 else 1
            if mode%4==0:
                rank=(urgency,room,scarce,ready,noise)
            elif mode%4==1:
                rank=(urgency,ready+room*.65+noise*q,scarce,noise)
            elif mode%4==2:
                rank=(urgency,room+noise*q*1.5,ready,noise)
            else:
                rank=(urgency,self.last[j]+noise*q,room,noise)
            heapq.heappush(todo,(rank,j))
        for j in self.topo:
            num[j]=len(self.pre[j])
            if not num[j]:
                push(j)
        rows=[]
        while todo:
            if len(rows)%32==0 and perf_counter()>=deadline:
                raise TimeoutError
            _,j=heapq.heappop(todo)
            o=self.orders[j[0]]
            firm=self.firm[o['company']]
            site=self.src[j]
            g=self.groups.get(j[0])
            talk=meetings.get(g)
            early=max(due[j],talk[1] if talk else due[j])
            allowed=0
            if talk:
                allowed=self.free_mask(talk[0],talk[1]) & ~block(talk)
            for t in range(early,self.last[j]+1,q):
                b=t+self.length[j]
                event=t,b,site
                busy=block(event)
                picked=[]
                new=borrowed
                for role in self.roles[j]:
                    tr,level,_=role
                    masks=self.pool(role,t,b)&~busy
                    if talk:
                        masks&=groups[g]|allowed
                    if new.bit_count()>=cap:
                        masks&=firm|new
                    if not masks:
                        break
                    rare=self.licenses[tr,level].bit_count()<.14*self.n
                    local=masks&firm
                    known=masks&new
                    familiar=self.hist[o.get('standard')]|assigned[j[0]]
                    good=self.primary[tr]
                    # Prefer workers already at this site or with this crew. Only
                    # construct routes for a bounded shortlist per skill class.
                    ordered=[masks&assigned[j[0]],local&sites[site],local&familiar,
                             local&groups[g],local&good,local,known,masks]
                    top=None
                    remain=masks
                    visits=0
                    for levelmask in ordered:
                        possible=remain&levelmask
                        remain&=~levelmask
                        for i in indices(possible):
                            bit=1<<i
                            join=talk and not (bit&groups[g])
                            seq=chart[i]+([talk,event] if join else [event])
                            price=self.cost(i,seq)
                            if price is None:
                                continue
                            ot=price[0]-charges[i][0]
                            trvl=price[1]-charges[i][1]
                            outsider=not bool(firm&bit)
                            addloan=outsider and not bit&new
                            cost=(ot+trvl+25*bool(join)+32*int(not used&bit)
                                  +8*int(not good&bit)-13*int(bool(familiar&bit))
                                  +18*outsider+(120 if mode%2==0 else 38)*addloan)
                            if top is None or cost<top[0]:
                                top=(cost,i,price,join)
                            visits+=1
                            if visits>=(14 if rare else 6):
                                break
                        if visits>=(14 if rare else 6) or not remain:
                            break
                    if top is None:
                        break
                    _,i,price,join=top
                    busy|=1<<i
                    if not ((1<<i)&firm):
                        new|=1<<i
                    picked.append((tr,i,price,join))
                else:
                    borrowed=new
                    crew=defaultdict(list)
                    for tr,i,price,join in picked:
                        bit=1<<i
                        if join:
                            place(i,talk)
                            groups[g]|=bit
                        crew[tr].append(self.workers[i]['id'])
                        place(i,event)
                        charges[i]=price
                        assigned[j[0]]|=bit
                        sites[site]|=bit
                        used|=bit
                    rows.append(dict(order=j[0],step=j[1],begin=t,finish=b,crew=dict(crew)))
                    for k in sorted(self.next[j]):
                        due[k]=max(due[k],b)
                        num[k]-=1
                        if num[k]==0:
                            push(k)
                    break
            else:
                return None,f'{j[0]}/{j[1]} {len(rows)}'
        talks=[dict(plan=g[0],team=g[1],begin=a,finish=b,
                  workers=sorted(self.workers[i]['id'] for i in indices(groups[g])))
               for g,(a,b,_) in meetings.items() if groups[g]]
        return dict(rows=rows,briefings=talks),'ok'

    def compact(self,solution,cap,weights,deadline,seed):
        """Keep operation times. Price both complete routes after moving one job.
        Counts distinct external workers globally; only committed moves consume slots.
        """
        from copy import deepcopy
        hire,loan,over,road=weights
        tasks=deepcopy(solution['rows'])
        talks={(b['plan'],b['team']):(b['begin'],b['finish'],self.talks[b['plan'],b['team']][2])
               for b in solution['briefings']}
        bags=[{} for _ in self.workers]
        loc={}
        for row in tasks:
            j=row['order'],row['step']
            if j in loc:
                return None
            loc[j]=row
            for t,crew in row['crew'].items():
                for w in crew:
                    bags[self.who[w]][j]=(row['begin'],row['finish'],self.src[j])
        def price(i,jobs):
            ws=self.workers[i]
            gs={self.groups[j[0]] for j in jobs if j[0] in self.groups}
            cost=self.cost(i,self.daily[i]+list(jobs.values())+[talks[g] for g in gs])
            if cost is None:
                return None
            out=any(ws['company']!=self.orders[k[0]]['company'] for k in jobs)
            return hire*bool(jobs)+loan*out+cost[0]*over+cost[1]*road+10*len(gs),int(out)
        val=[price(i,u) for i,u in enumerate(bags)]
        if any(x is None for x in val):
            return None
        num=sum(x[1] for x in val)
        occupied=defaultdict(int)
        def mark(i,event,yes):
            bit=1<<i
            for z in range(event[0]//self.q,ceil(event[1]/self.q)):
                if yes:
                    occupied[z]|=bit
                else:
                    occupied[z]&=~bit
        for i,u in enumerate(bags):
            for event in u.values():
                mark(i,event,True)
        works=sum((1<<i) for i,x in enumerate(bags) if x)
        visitors=sum((1<<i) for i,x in enumerate(val) if x[1])
        rng=random.Random(seed)
        order=list(range(self.n))
        rng.shuffle(order)
        order.sort(key=lambda i:(-val[i][1],len(bags[i])))
        for i in order:
            if perf_counter()>deadline:
                raise TimeoutError
            for j,event in list(bags[i].items()):
                rest=bags[i].copy()
                del rest[j]
                low=price(i,rest)
                if not low:
                    continue
                tr=next(t for t,c in loc[j]['crew'].items() if self.workers[i]['id'] in c)
                role=next(role for role in self.roles[j] if role[0]==tr)
                o=self.orders[j[0]]
                firm=self.firm[o['company']]
                avail=self.pool(role,event[0],event[1])
                for z in range(event[0]//self.q,ceil(event[1]/self.q)):
                    avail&=~occupied[z]
                if num+low[1]-val[i][1]>=cap:
                    avail&=firm|visitors
                optimum=0
                selected=None
                seen=0
                familiar=self.hist[o.get('standard')]
                own=self.primary[tr]
                def soft(w):
                    return 9*int(not own&(1<<w))+12*int(not familiar&(1<<w))
                for mask in (firm&works&familiar,firm&works,visitors&works,firm,works,self.all):
                    choices=mask&avail
                    avail&=~mask
                    for k in indices(choices):
                        high=price(k,{**bags[k],j:event})
                        if high is None:
                            continue
                        loans=num+low[1]+high[1]-val[i][1]-val[k][1]
                        if loans>cap:
                            continue
                        delta=low[0]+high[0]-val[i][0]-val[k][0]+soft(k)-soft(i)
                        if delta<optimum:
                            optimum,selected=delta,(k,high,loans)
                        seen+=1
                        if seen>=14:
                            break
                    if seen>=14 or not avail:
                        break
                if selected:
                    k,high,num=selected
                    val[k],val[i]=high,low
                    bags[k][j]=event
                    bags[i]=rest
                    mark(i,event,False)
                    mark(k,event,True)
                    for w in (i,k):
                        visitors=(visitors&~(1<<w))|(val[w][1]<<w)
                        works=(works&~(1<<w))|(int(bool(bags[w]))<<w)
                    crew=loc[j]['crew'][tr]
                    crew[crew.index(self.workers[i]['id'])]=self.workers[k]['id']
        members=defaultdict(set)
        for i,u in enumerate(bags):
            for j in u:
                if j[0] in self.groups:
                    members[self.groups[j[0]]].add(self.workers[i]['id'])
        return dict(rows=tasks,briefings=[dict(b,workers=sorted(members[b['plan'],b['team']]))
                        for b in solution['briefings']])
