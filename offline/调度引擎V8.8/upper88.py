"""Verified fixed-scope headcount compression. Every witness is replayed in V8.6."""
from collections import defaultdict, Counter
from copy import deepcopy
from pathlib import Path
from time import perf_counter
import csv, sys, json, math
from bridge88 import E,HOME,OLD,v,e
from planner.qualification import certificate_needs,qualified,certified

FOLDER=E/'上界'

def mask(a,b):
    return ((1<<(b-a))-1)<<a

def spans(a):
    z=0
    for x,y in a:
        z|=mask(x,y)
    return z

def bits(n):
    while n:
        b=n&-n
        yield b.bit_length()-1
        n-=b

def read(n,sid='S27'):
    pack=v.read(e.HOME/'evidence/扩量'/f'{n}.json.gz')
    return e.base.sample(n),next(x for x in pack['options'] if x['id']==sid)

class Pool:
    """Delete a whole worker by reallocating each duty to an active qualified worker.
    Worker masks only prune the search. Complete trial records always pass external audit.
    """
    def __init__(self,case,source,cap,deadlines):
        self.case=case
        self.raw=source
        self.envelope=None
        self.cap=cap
        d=e.normalize(case)
        self.d=d
        reject=any(d.get(k) for k in ('locks','published_rows','temporary_transfers','issued','external'))
        reject |= any(p.get('mutex') or p.get('allow_split_briefing') for p in d['plans'])
        if reject:raise ValueError('不试排已发布、分批交底、互斥和外部限制的输入')
        self.orders,self.plans,self.steps,_,defects,self.pred,conflicts=e.prepare(d)
        if defects or any(conflicts.values()):raise ValueError('数据缺陷或互斥')
        self.work=d['workers']
        self.wid=[x['id'] for x in self.work]
        self.idx={wid:i for i,wid in enumerate(self.wid)}
        self.company=[x['company'] for x in self.work]
        self.r=d['rules']
        self.tick=d['tick']
        self.deadlines=deadlines
        self.people=len(self.work)
        self.mask=[1<<i for i in range(self.people)]
        self.occupy=[0]*self.people
        self.kept=self.loan=0
        self.trade=defaultdict(int)
        self.home=defaultdict(int)
        self.normal=[]
        self.available=[]
        self.taken=[[] for i in self.work]
        self.cost=[None for i in self.work]
        self.history=[[] for i in self.work]
        for event in d.get('events',[]):
            if event['kind']!='work' or not event.get('locked'):raise ValueError('仅支持既有锁定工作占用')
            self.history[self.idx[event['worker']]].append((event['begin'],event['finish'],event['plant'],event['unit'],event['equipment']))
        for i,w in enumerate(self.work):
            if any(k in w for k in ('shifts','busy','rest_periods','shift_flex')):raise ValueError('仅支持指定日历')
            self.normal.append(spans(w['normal']))
            self.available.append((self.normal[-1]|spans(w.get('overtime',[])))&~spans(w.get('unavailable',[])))
            if 'available' in w:self.available[-1]&=spans(w['available'])
            if w.get('dispatchable',True) and not w.get('reserve'):
                self.home[w['company']]|=self.mask[i]
                for t,l in w['trades'].items():
                    self.trade[t,0]|=self.mask[i]
                    for lev in range(1,l+1):
                        self.trade[t,lev]|=self.mask[i]
        self.meet={}
        self.talk={}
        for x in source['briefings']:
            self.talk[x['plan'],x['team']]=x
        for o,p in self.plans.items():
            self.meet[o]=None
            if self.orders[o].get('briefing'):
                g=p['plan'],self.orders[o]['team']
                a=self.talk[g]
                self.meet[o]=(a['begin'],a['finish'],p['plant'],p['unit'],'*',g)
        self.rows=deepcopy(source['rows'])
        self.keys=[(r['order'],r['step']) for r in self.rows]
        if len(set(self.keys))!=len(self.keys):raise ValueError('仅支持每道工序单片段')
        self.pos={k:i for i,k in enumerate(self.keys)}
        self.before=[[self.pos[k] for k in self.pred[j]] for j in self.keys]
        self.after=[[] for _ in self.keys]
        for i,parents in enumerate(self.before):
            for j in parents:self.after[j].append(i)
        self.start=[r['begin'] for r in self.rows]
        self.dur=[r['finish']-r['begin'] for r in self.rows]
        if min(self.start)<0 or max(r['finish'] for r in self.rows)>1440:raise ValueError('限同一天试排')
        self.jobs=[]
        self.post=[]
        self.sites=[]
        self.req=[]
        self.names=[]
        self.shares=[]
        for j,(o,s) in enumerate(self.keys):
            order=self.orders[o]
            p=self.plans[o]
            site=p['plant'],p['unit'],order['equipment']
            self.sites.append(site)
            self.shares.append([])
            st=self.steps[o,s]
            cert=certificate_needs(order,st)
            for tr,crew in self.rows[j]['crew'].items():
                level,n=st.get('grades',{}).get(tr,(0,0))
                for h,w in enumerate(sorted(crew,key=lambda a:-self.work[self.idx[a]]['trades'][tr])):
                    i=self.idx[w]
                    z=len(self.jobs)
                    self.jobs.append(j)
                    self.taken[i].append(z)
                    self.shares[j].append(z)
                    self.names.append(i)
                    self.post.append(order['company'])
                    self.req.append((tr,level if h<n else 0,cert.get(tr,[])))
        for i,jobs in enumerate(self.taken):
            if jobs:
                calc=self.check(i,jobs)
                if calc is None:raise ValueError('原计划无法按同日快速日历复核 '+self.wid[i])
                self.assign(i,jobs,calc)

        self.initial=self.kept

    def check(self,i,jobs):
        # Shift, transfer, briefing, maximum effort. Deliberately conservative across rests.
        fixed=self.history[i].copy()
        meetings=set()
        for z in jobs:
            j=self.jobs[z]
            a=self.start[j]
            fixed.append((a,a+self.dur[j],*self.sites[j]))
            talk=self.meet[self.keys[j][0]]
            if talk is not None:meetings.add(talk)
        fixed.extend(t[:5] for t in meetings)
        fixed.sort()
        transfer=self.r['transfer']
        last=None
        occupied=travel=0
        for nxt in fixed:
            a,b,p,u,eq=nxt
            if last:
                gap=transfer[2] if p!=last[2] else transfer[1] if u!=last[3] else (
                    0 if eq==last[4] or eq=='*' or last[4]=='*' else transfer[0])
                if a-gap<last[1]:return
                a-=gap
                travel+=gap
            occupied|=mask(a,b)
            last=nxt
        if occupied&~self.available[i] or occupied.bit_count()>min(self.r['max_work'],self.r['rolling']):return
        count=(occupied&~self.normal[i]).bit_count()
        return occupied,(travel,count,len(meetings))

    def assign(self,i,jobs,calc):
        flag=self.mask[i]
        self.kept=(self.kept&~flag)|(flag if jobs else 0)
        self.loan=(self.loan&~flag)|(flag if any(self.post[z]!=self.company[i] for z in jobs) else 0)
        self.taken[i]=jobs
        self.occupy[i],self.cost[i]=calc
        for z in jobs:self.names[z]=i

    def domain(self,z):
        tr,level,_=self.req[z]
        pool=self.trade[tr,level]&self.kept
        if self.loan.bit_count()>=self.cap:
            pool&=self.home[self.post[z]]|self.loan
        return pool

    def eligible(self,i,z,a,b):
        tr,level,c=self.req[z]
        w=self.work[i]
        return qualified(w,tr,a,b) and (not c or certified(w,c,a,b))

    def times(self,j,flex):
        a=self.start[j]
        if not flex or len(self.shares[j])!=1:return [a]
        o,s=self.keys[j]
        p=self.plans[o]
        step=self.steps[o,s]
        tick=self.tick
        earliest=max(p['begin']+p['delivery'],step.get('earliest',0),max((self.start[k]+self.dur[k] for k in self.before[j]),default=0))
        if self.meet[o]:earliest=max(earliest,self.meet[o][1])
        latest=min(self.deadlines[p['plan']]-p['restart'],step.get('latest_finish',1440),
                   min((self.start[k] for k in self.after[j]),default=1440))-self.dur[j]
        return sorted(range(((earliest+tick-1)//tick)*tick,latest+1,tick),key=lambda t:abs(a-t))

    def offer(self,z,flex,order,exclude=0):
        j=self.jobs[z]
        o,s=self.keys[j]
        a=self.start[j]
        local=self.home[self.post[z]]
        pool=self.domain(z)&~exclude
        first=pool&(local|self.loan)
        # Prefer same-company and same-time substitutions; search near the original time first.
        for group in (first,pool^first):
            if not group:continue
            for t in self.times(j,flex):
                b=t+self.dur[j]
                needed=mask(t,b)
                self.start[j]=t
                best=None
                for i in bits(group):
                    if self.occupy[i]&needed or needed&~self.available[i] or not self.eligible(i,z,t,b):continue
                    calc=self.check(i,self.taken[i]+[z])
                    if not calc:continue
                    before=self.cost[i]
                    move,ot,talk=(calc[1][k]-before[k] for k in range(3))
                    price=move+ot+30*talk
                    rank=(price,-len(self.taken[i]),i) if order==0 else (-len(self.taken[i]),price,i)
                    if best is None or rank<best[0]:best=rank,i,calc
                if best:
                    return best[1],best[2]
        self.start[j]=a
        return None

    def eject(self,z,flex,order,backups,before):
        """Relocate one blocking slot. All modified workers stay transactional."""
        j=self.jobs[z]
        a=self.start[j]
        pool=self.domain(z)
        loan=self.loan
        for t in self.times(j,flex)[:4]:
            b=t+self.dur[j]
            needed=mask(t,b)
            self.start[j]=t
            trylist=[]
            for i in bits(pool):
                if needed&~self.available[i] or not self.eligible(i,z,t,b):continue
                jobs=self.taken[i]
                overlap=[x for x in jobs if self.start[self.jobs[x]]<b and t<self.start[self.jobs[x]]+self.dur[self.jobs[x]]]
                if len(overlap)>1:continue
                for remove in overlap or jobs:
                    k=self.jobs[remove]
                    if k==j:continue
                    kept=[x for x in jobs if x!=remove]+[z]
                    calc=self.check(i,kept)
                    if calc is None:continue
                    cost=calc[1]
                    orig=self.cost[i]
                    price=cost[0]+cost[1]+cost[2]*30-orig[0]-orig[1]-orig[2]*30
                    trylist.append(((self.dur[k],-len(self.times(k,flex)),price),i,remove,kept,calc))
                    if len(trylist)>24:break
                if len(trylist)>24:break
            for _,i,remove,kept,calc in sorted(trylist)[:6]:
                if any(self.company[i]!=self.post[x] for x in kept):
                    self.loan|=self.mask[i]
                else:
                    self.loan&=~self.mask[i]
                k=self.jobs[remove]
                old=self.start[k]
                pick=self.offer(remove,flex,order,self.mask[i])
                self.loan=loan
                if pick is None:continue
                save,trial=pick
                before.setdefault(k,old)
                for w in (i,save):
                    if w not in backups:backups[w]=self.taken[w],(self.occupy[w],self.cost[w])
                self.assign(i,kept,calc)
                self.assign(save,self.taken[save]+[remove],trial)
                return True
        self.start[j]=a
        return False

    def eliminate(self,i,flex,order,displace=False):
        taken=self.taken[i]
        self.kept&=~self.mask[i]
        self.loan&=~self.mask[i]
        backups={i:(taken,(self.occupy[i],self.cost[i]))}
        before={self.jobs[z]:self.start[self.jobs[z]] for z in taken}
        candidates=sorted(taken,key=lambda z:(len(self.times(self.jobs[z],flex)),self.domain(z).bit_count(),
                            -self.dur[self.jobs[z]],self.start[self.jobs[z]]))
        for z in candidates:
            pick=self.offer(z,flex,order)
            if pick is None:
                if displace and self.eject(z,flex,order,backups,before):
                    continue
                for j,a in before.items():self.start[j]=a
                for k,(jobs,calc) in reversed(list(backups.items())):self.assign(k,jobs,calc)
                return False
            k,calc=pick
            if k not in backups:backups[k]=self.taken[k],(self.occupy[k],self.cost[k])
            self.assign(k,self.taken[k]+[z],calc)
        if self.envelope is not None:
            oldt=sum(b[1][1][0] for b in backups.values())
            oldo=sum(b[1][1][1] for b in backups.values())
            nowt=sum(self.cost[k][0] for k in backups if k!=i)
            nowo=sum(self.cost[k][1] for k in backups if k!=i)
            remain=(self.envelope[0]+oldt-nowt,self.envelope[1]+oldo-nowo)
            if min(remain)<0:
                for j,a in before.items():self.start[j]=a
                for k,(jobs,calc) in reversed(list(backups.items())):self.assign(k,jobs,calc)
                return False
            self.envelope=remain
        self.assign(i,[],(0,None))
        return True

    def pass_once(self,flex=False,order=0,displace=False):
        def rank(i):
            total=sum(self.dur[self.jobs[z]] for z in self.taken[i])
            return (total,len(self.taken[i]),-sum(self.cost[i]),i)
        dropped=0
        for i in sorted(bits(self.kept),key=rank):
            dropped+=int(self.eliminate(i,flex,order,displace))
        return dropped

    def rebind(self,internal=False):
        """Maximum-benefit bipartite assignment of complete itineraries within company.
        An edge exists only if every grade, certificate, attendance and work limit fits.
        """
        import numpy as np
        from scipy.optimize import linear_sum_assignment
        result=[]
        for group in self.home.values():
            origins=list(bits(group&self.kept))
            if not origins:continue
            destinations=list(bits(group))
            matrix=np.full((len(origins),len(destinations)),np.inf)
            index={i:n for n,i in enumerate(destinations)}
            for row,i in enumerate(origins):
                jobs=self.taken[i]
                options=group if not internal else group&self.initial
                for z in jobs:options&=self.trade[self.req[z][:2]]
                total=0
                for z in jobs:
                    j=self.jobs[z]
                    a=self.start[j]
                    total|=mask(a,a+self.dur[j])
                for w in bits(options):
                    if total&~self.available[w]:continue
                    if not all(self.eligible(w,z,self.start[self.jobs[z]],self.start[self.jobs[z]]+self.dur[self.jobs[z]]) for z in jobs):continue
                    c=self.check(w,jobs)
                    if not c:continue
                    price=2*c[1][1]+c[1][0]
                    matrix[row,index[w]]=price+(0 if w==i else .001)
            rows,cols=linear_sum_assignment(matrix)
            for r,c in zip(rows,cols):
                w=destinations[c]
                jobs=self.taken[origins[r]]
                result.append((w,jobs,self.check(w,jobs)))
        for i in list(bits(self.kept)):self.assign(i,[],(0,None))
        for i,jobs,calc in result:self.assign(i,jobs,calc)

    def polish(self):
        """Reduce avoidable transfer, overtime and repeated briefings with fixed staffing ceiling."""
        def price(cost):
            return 2*cost[0]+2*cost[1]+30*cost[2]
        moves=0
        for z,j in enumerate(self.jobs):
            i=self.names[z]
            origin=self.taken[i]
            if len(origin)<2:continue
            a=self.start[j]
            b=a+self.dur[j]
            needed=mask(a,b)
            without=[q for q in origin if q!=z]
            source=self.check(i,without)
            if not source:continue
            sale=price(self.cost[i])-price(source[1])
            if sale<0:continue
            opts=self.domain(z)&~self.mask[i]&(self.home[self.post[z]]|self.loan)
            best=0
            for w in bits(opts):
                if needed&self.occupy[w] or needed&~self.available[w] or not self.eligible(w,z,a,b):continue
                calc=self.check(w,self.taken[w]+[z])
                if not calc:continue
                saving=sale+price(self.cost[w])-price(calc[1])
                if saving>best:
                    best=saving
                    choice=w,calc
            if best>0:
                w,c=choice
                self.assign(i,without,source)
                self.assign(w,self.taken[w]+[z],c)
                moves+=1
        return moves

    def export(self):
        done=deepcopy(self.rows)
        roster=defaultdict(set)
        for j,r in enumerate(done):
            r.update(begin=self.start[j],finish=self.start[j]+self.dur[j],crew={})
            talk=self.meet[r['order']]
            for z in self.shares[j]:
                name=self.wid[self.names[z]]
                r['crew'].setdefault(self.req[z][0],[]).append(name)
                if talk:roster[talk[-1]].add(name)
        meetings=[dict(row,workers=sorted(roster[k])) for k,row in self.talk.items()]
        m,clock,_=e.audit(self.case,done,meetings,self.cap)
        v.require(m['people']==self.kept.bit_count() and m['loans']==self.loan.bit_count(),'人员不一致')
        v.require(all(m['resume'][k]<=t for k,t in self.deadlines.items()),'未保持复机期限')
        return dict(rows=done,briefings=meetings,m=m,cap=self.cap)

def crew(rows):
    return {wid for row in rows for ids in row['crew'].values() for wid in ids}

def schedule(rows):
    return {(r['order'],r['step']):(r['begin'],r['finish']) for r in rows}

def run(case,request):
    """Request source is a fully scheduled witness. The input remains immutable."""
    t=perf_counter()
    if set(request)-{'source','cap','flex','polish','balanced','refine'}:raise ValueError('未知参数')
    source=request['source']
    sm,_,_=e.audit(case,source['rows'],source['briefings'],source.get('cap'))
    if 'm' in source:
        v.require(all(v.stamp(sm[k])==v.stamp(val) for k,val in source['m'].items()),'基线统计异常')
    cap=request.get('cap',sm['loans'])
    if cap is None:cap=len(case['workers'])
    if type(cap)!=int or cap<sm['loans']:raise ValueError('先提供满足借调预算的完整班表')
    balanced=request.get('balanced',False)
    polish=request.get('polish',True)
    flex=request.get('flex',not balanced)
    refine=request.get('refine',False)
    if any(type(q)!=bool for q in [balanced,polish,flex,refine]):raise ValueError('须输入布尔值')
    if balanced and (flex or not polish):raise ValueError('平衡模式锁定时刻，须允许单位内换派')
    pool=Pool(case,source,cap,sm['resume'])
    initial=crew(source['rows'])
    old=schedule(source['rows'])
    result=dict(status='feasible',scope='固定订单及复机期限',source=v.stamp(case),anchor=v.stamp([source['rows'],source['briefings']]),cap=cap,
                original=sm,options=[],read_only=True,global_optimality_proven=False)
    def save(label):
        x=pool.export()
        m=x['m']
        people=crew(x['rows'])
        revised=schedule(x['rows'])
        changed=sum(old[k]!=revised[k] for k in old)
        v.require((not changed or flex and label!='U1') and m['work']==sm['work'] and m['count']==sm['count'],'施工范围变化')
        v.require(m['people']<=sm['people'],'人数增加')
        if balanced:
            v.require(m['travel']<=sm['travel'] and m['overtime']<=sm['overtime'],'双限超预算')
        x.update(id=label,shifted=changed,removed=sorted(initial-people),added=sorted(people-initial),seconds=round(perf_counter()-t,5))
        result['options'].append(x)
    if balanced:
        pool.rebind()
        pool.polish()
        before=pool.export()['m']
        pool.envelope=sm['travel']-before['travel'],sm['overtime']-before['overtime']
        if min(pool.envelope)<0:
            pool=Pool(case,source,cap,sm['resume'])
            pool.envelope=(0,0)
        pool.pass_once()
        save('U1')
    else:
        pool.pass_once()
        save('U1')
        if flex:
            pool.pass_once(flex=True,displace=True)
            save('U2')
        if polish:
            pool.rebind(internal=True)
            pool.polish()
            save('U3')
            pool.rebind()
            pool.polish()
            save('U4')
        if refine:
            pool.pass_once(flex=flex,displace=True)
            pool.rebind(internal=not polish)
            pool.polish()
            save('U5')
    result['choice']=min(result['options'],key=lambda a:(a['m']['people'],a['m']['loans'],a['m']['travel']+a['m']['overtime']))['id']
    return result


HEAD=['单量','场景','阶段','工序变时数','人数','净减','退出原班表','新增工号','借调','转场人分','加班人分','交底人分','累计台分','最晚复机','施工峰值','施工人分','累计秒','凭证']
SCENES={'保限':dict(refine=True),'放开':dict(cap=None,refine=True),'双限':dict(balanced=True)}


def index(n,name,res):
    orig=res['original']
    rows=[]
    for x in [dict(id='S27',m=orig,shifted=0,removed=[],added=[],seconds=0),*res['options']]:
        m=x['m']
        rows.append([n,name,x['id'],x['shifted'],m['people'],orig['people']-m['people'],len(x['removed']),len(x['added']),
                       m['loans'],m['travel'],m['overtime'],m['brief'],m['stop'],m['finish'],m['peak'],m['work'],x['seconds'],f'{n}-{name}.json.gz'])
    return rows

def build():
    FOLDER.mkdir(exist_ok=True,parents=True)
    rows=[]
    for n in [500,1000]:
        d,s=read(n)
        for name,opts in SCENES.items():
            dest=FOLDER/f'{n}-{name}.json.gz'
            result=run(d,dict(opts,source=s))
            v.save(dest,result)
            batch=index(n,name,result)
            rows.extend(batch)
            print(*[r[:11]+[r[-2]] for r in batch],sep='\n',flush=True)
            with (FOLDER/'上界对照.csv').open('w',encoding='utf-8-sig',newline='') as file:
                w=csv.writer(file,lineterminator='\n')
                w.writerow(HEAD)
                w.writerows(rows)

    export_changes()


def changes():
    times=[['单量','场景','阶段','委托','工序','原起分钟','原止分钟','新起分钟','新止分钟','偏移分钟']]
    crew_ids=[['单量','场景','阶段','工号','单位','主工种','对照原名单']]
    for n in [500,1000]:
        d,base=read(n)
        old=schedule(base['rows'])
        workers={w['id']:w for w in d['workers']}
        for name in SCENES:
            z=v.read(FOLDER/f'{n}-{name}.json.gz')
            for x in z['options']:
                if x['id']!=z['choice']:continue
                now=schedule(x['rows'])
                shifted=[k for k in old if old[k]!=now[k]]
                v.require(len(shifted)==x['shifted'],'变时数错误')
                for k in sorted(shifted):
                    times.append([n,name,x['id'],*k,*old[k],*now[k],now[k][0]-old[k][0]])
                for field,label in [('removed','退出'),('added','新增')]:
                    for wid in x[field]:
                        crew_ids.append([n,name,x['id'],wid,workers[wid]['company'],workers[wid]['main'],label])
    return {'推荐方案变时工序':times,'推荐方案人员进出':crew_ids}


def export_changes():
    for key,records in changes().items():
        with (FOLDER/f'{key}.csv').open('w',encoding='utf-8-sig',newline='') as f:
            csv.writer(f,lineterminator='\n').writerows(records)


def verify_saved():
    """Read audited V8.6 S27 afresh. Check all activity, scope and cost claims in V8.8."""
    results=[]
    count=0
    for n in [500,1000]:
        d,base=read(n)
        m,_,_=e.audit(d,base['rows'],base['briefings'],base['cap'])
        old=schedule(base['rows'])
        ids=crew(base['rows'])
        for name in SCENES:
            z=v.read(FOLDER/f'{n}-{name}.json.gz')
            v.require(z['source']==v.stamp(d) and z['anchor']==v.stamp([base['rows'],base['briefings']]),'输入不同时')
            v.require(z['original']==m and z['cap']==(len(d['workers']) if name=='放开' else m['loans']),'原始指标或预算不符')
            v.require([r['id'] for r in z['options']]==(['U1'] if name=='双限' else ['U1','U2','U3','U4','U5']),'阶段缺失')
            for x in z['options']:
                a,c,_=e.audit(d,x['rows'],x['briefings'],z['cap'])
                new=schedule(x['rows'])
                people=crew(x['rows'])
                v.require(c['ok'] and not c['warnings'] and a==x['m'] and z['cap']==x['cap'],'班表或统计不符')
                v.require(people-ids==set(x['added']) and ids-people==set(x['removed']),'换入换出错误')
                v.require(a['people']<=m['people'] and all(a['resume'][k]<=t for k,t in m['resume'].items()),'未保持工期或人数')
                v.require(a['work']==m['work'] and a['count']==n and new.keys()==old.keys() and len(new)==len(x['rows']),'施工范围')
                v.require(all(new[k][1]-new[k][0]==old[k][1]-old[k][0] for k in old),'工序工时变化')
                v.require(x['shifted']==sum(old[k]!=new[k] for k in old),'时刻变化数')
                if name=='双限':
                    v.require(a['overtime']<=m['overtime'] and a['travel']<=m['travel'],'转场加班超限')
                if x['id']=='U1':
                    v.require(not x['shifted'],'冻结时刻改变')
                elif x['id'] in ('U2','U3'):
                    v.require(people<=ids,'新增人员')
                count+=1
            best=min(z['options'],key=lambda x:(x['m']['people'],x['m']['loans'],x['m']['travel']+x['m']['overtime']))
            v.require(z['choice']==best['id'],'候选排序')
            results.extend(index(n,name,z))
    with (FOLDER/'上界对照.csv').open(encoding='utf-8-sig') as f:
        v.require(list(csv.reader(f))==[HEAD]+[list(map(str,row)) for row in results],'汇总表与班表不符')
    for key,records in changes().items():
        with (FOLDER/f'{key}.csv').open(encoding='utf-8-sig') as f:
            v.require(list(csv.reader(f))==[list(map(str,row)) for row in records],'变更明细错误')
    return count


if __name__=='__main__':
    if '--verify' in sys.argv:print('复核通过',verify_saved())
    else:build()
