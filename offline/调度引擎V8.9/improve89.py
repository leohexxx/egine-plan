"""Neighborhood reallocation from a verified fixed-list dispatch. No business writes."""
from collections import defaultdict, Counter
from copy import deepcopy
from time import perf_counter
import random,sys
from bridge89 import E,OLD,v,e,upper88 as up
from upper88 import mask,bits

FOLDER=E/'压减'


class Neighborhood(up.Pool):
    """A worker removal is accepted only if all slots are covered after the transaction."""
    def __init__(self,*args):
        super().__init__(*args)
        self.lo=[];self.hi=[]
        for j,(o,s) in enumerate(self.keys):
            p=self.plans[o];step=self.steps[o,s]
            a=max(p['begin']+p['delivery'],step.get('earliest',0))
            if self.meet[o]:a=max(a,self.meet[o][1])
            self.lo.append(a)
            self.hi.append(min(self.deadlines[p['plan']]-p['restart'],step.get('latest_finish',1440))-self.dur[j])
        self.history_ops=Counter()
        self.checkpoints=[]

    def record(self,i,jobs,calc):
        self.checkpoints.append((i,self.taken[i],(self.occupy[i],self.cost[i])))
        self.assign(i,jobs,calc)

    def move(self,j,t):
        self.checkpoints.append((-1,j,self.start[j]))
        self.start[j]=t

    def restore(self,point):
        while len(self.checkpoints)>point:
            i,a,b=self.checkpoints.pop()
            if i<0:self.start[a]=b
            else:self.assign(i,a,b)

    def push(self,j,t,updates,limit):
        # Moving a step may move its complete predecessor / successor chain.
        if t<self.lo[j] or t>self.hi[j] or len(updates)>limit:return False
        updates[j]=t
        if t>self.start[j]:
            b=t+self.dur[j]
            for k in self.after[j]:
                if b>updates.get(k,self.start[k]) and not self.push(k,b,updates,limit):return False
        else:
            for k in self.before[j]:
                x=t-self.dur[k]
                if updates.get(k,self.start[k])>x and not self.push(k,x,updates,limit):return False
        return True

    def bid(self,z,exclude=0,first=None):
        j=self.jobs[z];t=self.start[j];b=t+self.dur[j]
        band=mask(t,b)
        pool=self.domain(z)&~exclude
        if first is not None and pool&self.mask[first]:
            if not self.occupy[first]&band and self.eligible(first,z,t,b):
                c=self.check(first,self.taken[first]+[z])
                if c:return first,c
        best=chosen=None
        local=self.home[self.post[z]]|self.loan
        for subset in (pool&local,pool&~local):
            for i in bits(subset):
                if self.occupy[i]&band or band&~self.available[i] or not self.eligible(i,z,t,b):continue
                c=self.check(i,self.taken[i]+[z])
                if c is None:continue
                x,y,u=c[1];xx,yy,uu=self.cost[i]
                price=x-xx+y-yy+(u-uu)*30
                if best is None or price<best:
                    best=price;chosen=i,c
                    if best<=0:return chosen
            if chosen:return chosen
        return None

    def shift(self,z,limit):
        j=self.jobs[z];a=self.start[j]
        tick=self.tick
        opts=[]
        for t in range(a-tick,self.lo[j]-1,-tick):
            delta={}
            if not self.push(j,t,delta,limit):break
            opts.append((len(delta),a-t,delta))
        for t in range(a+tick,self.hi[j]+1,tick):
            delta={}
            if not self.push(j,t,delta,limit):break
            opts.append((len(delta),t-a,delta))
        for _,_,moves in sorted(opts,key=lambda x:x[:2]):
            cp=len(self.checkpoints)
            # Detach complete crews. Only the targeted open slot may be unassigned.
            assigned=[];batches=defaultdict(list)
            for k,new in moves.items():
                for s in self.shares[k]:
                    i=self.names[s]
                    if s!=z and s in self.taken[i]:
                        assigned.append(s);batches[i].append(s)
            ok=True
            for i,ys in batches.items():
                jobs=[q for q in self.taken[i] if q not in ys]
                c=self.check(i,jobs) if jobs else (0,None)
                if not c:ok=False;break
                self.record(i,jobs,c)
            if ok:
                for k,t in moves.items():self.move(k,t)
                for s in [z]+assigned:
                    pick=self.bid(s,first=self.names[s])
                    if not pick:ok=False;break
                    i,c=pick
                    self.record(i,self.taken[i]+[s],c)
            if ok:
                self.history_ops['propagate']+=1
                return True
            self.restore(cp)
        return False

    def exchange(self,z,limit,ntries=5):
        """Insert into a busy employee's route and re-home the one conflicting duty."""
        j=self.jobs[z];a=self.start[j];b=a+self.dur[j]
        band=mask(a,b)
        alternatives=[]
        for i in bits(self.domain(z)):
            if band&~self.available[i] or not self.eligible(i,z,a,b):continue
            route=self.taken[i]
            overlap=[q for q in route if self.start[self.jobs[q]]<b and a<self.start[self.jobs[q]]+self.dur[self.jobs[q]]]
            if len(overlap)>1:continue
            for remove in overlap or route:
                k=self.jobs[remove]
                if k==j:continue
                jobs=[q for q in route if q!=remove]+[z]
                calc=self.check(i,jobs)
                if calc is None:continue
                tr1,ot1,br1=calc[1];tr0,ot0,br0=self.cost[i]
                cost=tr1+ot1+30*br1-tr0-ot0-30*br0
                score=(len(self.shares[k]),-len(self.times(k,True)),self.dur[k],cost)
                alternatives.append((score,i,remove,jobs,calc))
            if len(alternatives)>=ntries*3:break
        for _,i,remove,jobs,calc in sorted(alternatives)[:ntries]:
            cp=len(self.checkpoints)
            self.record(i,jobs,calc)
            k=self.jobs[remove]
            a0=self.start[k]
            out=self.offer(remove,True,0,self.mask[i])
            if out:
                if a0!=self.start[k]:self.checkpoints.append((-1,k,a0))
                dst,c=out
                self.record(dst,self.taken[dst]+[remove],c)
            elif not self.shift(remove,limit):
                self.restore(cp)
                continue
            self.history_ops['exchange']+=1
            return True
        return False

    def remove(self,i,depth,attempts):
        taken=self.taken[i]
        old=self.history_ops.copy()
        self.record(i,[],(0,None))
        for z in sorted(taken,key=lambda z:(len(self.times(self.jobs[z],True)),self.domain(z).bit_count(),-self.dur[self.jobs[z]])):
            j=self.jobs[z]
            prev=self.start[j]
            found=self.offer(z,True,0)
            if found:
                if prev!=self.start[j]:self.checkpoints.append((-1,j,prev))
                k,c=found
                self.record(k,self.taken[k]+[z],c)
            elif not self.shift(z,depth) and not (attempts and self.exchange(z,depth,attempts)):
                self.restore(0)
                self.history_ops=old
                return False
        self.checkpoints.clear()
        return True

    def tidy(self,multiplier=2):
        """Improve transfer and overtime by moving a single-worker segment in its legal window."""
        def score(cost):
            travel,ot,talk=cost
            return (travel+multiplier*ot)*100+talk
        def weight(z):
            i=self.names[z]
            return -(score(self.cost[i])//max(len(self.taken[i]),1))
        seq=[z for z,j in enumerate(self.jobs) if len(self.shares[j])==1]
        changed=0
        for z in sorted(seq,key=weight):
            i=self.names[z];j=self.jobs[z]
            if len(self.taken[i])<2:continue
            a=self.start[j]
            jobs=[q for q in self.taken[i] if q!=z]
            src=self.check(i,jobs)
            if not src:continue
            profit=score(self.cost[i])-score(src[1])
            if profit<=0:continue
            old_jobs=self.taken[i];old_calc=self.occupy[i],self.cost[i]
            self.assign(i,jobs,src)
            best=None;gain=0
            domain=self.domain(z)&(self.home[self.post[z]]|self.loan|self.mask[i])
            for t in self.times(j,True):
                b=t+self.dur[j]
                part=mask(t,b)
                self.start[j]=t
                for k in bits(domain):
                    if part&self.occupy[k] or part&~self.available[k] or not self.eligible(k,z,t,b):continue
                    trial=self.check(k,self.taken[k]+[z])
                    if trial is None:continue
                    delta=profit+score(self.cost[k])-score(trial[1])
                    if delta>gain:
                        best=t,k,trial
                        gain=delta
            if best:
                t,k,trial=best
                self.start[j]=t
                self.assign(k,self.taken[k]+[z],trial)
                changed+=1
            else:
                self.start[j]=a
                self.assign(i,old_jobs,old_calc)
        return changed

    def iterate(self,seed=0,depth=7,attempts=0):
        rng=random.Random(seed)
        def rank(i):
            return sum(self.dur[self.jobs[z]] for z in self.taken[i])+rng.randrange(55),i
        old=self.kept.bit_count()
        for i in sorted(bits(self.kept),key=rank):
            if self.taken[i]:self.remove(i,depth,attempts)
        return old-self.kept.bit_count()

def source_for(n):
    d,ref=up.read(n)
    prev=v.read(OLD/f'evidence/上界/{n}-保限.json.gz')
    v.require(prev['source']==v.stamp(d) and prev['anchor']==v.stamp([ref['rows'],ref['briefings']]),'压减基线不一致')
    chosen=next(x for x in prev['options'] if x['id']==prev['choice'])
    return d,ref,chosen


def validate(d,ref,origin,sol):
    m,c,_=e.audit(d,sol['rows'],sol['briefings'],origin['loans'],fixed=True)
    v.require(m==sol['m'] and c['ok'] and not c['warnings'],'人员、工时或班表异常')
    v.require(sol['cap']==origin['loans'] and m['loans']<=sol['cap'],'借调超过原班表')
    v.require(m['work']==origin['work'] and m['levels']==origin['levels'],'工作量或优先级变化')
    v.require(all(t<=origin['resume'][k] for k,t in m['resume'].items()),'逐台复机不能延后')
    before=up.schedule(ref['rows']);now=up.schedule(sol['rows'])
    v.require(before.keys()==now.keys() and len(now)==len(sol['rows']),'工序不完整')
    v.require(all(now[k][1]-now[k][0]==b-a for k,(a,b) in before.items()),'工序时长变化')
    a=up.crew(ref['rows']);b=up.crew(sol['rows'])
    v.require(sol['added']==sorted(b-a) and sol['removed']==sorted(a-b) and len(b)==m['people'],'进出名单不符')
    v.require(sol['shifted']==sum(before[k]!=now[k] for k in now),'变时工序统计不符')


def annotated(pool,ref,name,elapsed):
    ans=pool.export()
    before=up.schedule(ref['rows']);now=up.schedule(ans['rows'])
    a=up.crew(ref['rows']);b=up.crew(ans['rows'])
    ans.update(id=name,removed=sorted(a-b),added=sorted(b-a),shifted=sum(before[k]!=now[k] for k in now),
               moves=dict(pool.history_ops),seconds=round(perf_counter()-elapsed,4))
    return ans

def run(case,request,progress=False):
    if set(request)-{'source','original','seed'}:raise ValueError('未知参数')
    seed=request.get('seed',0)
    if type(seed)!=int:raise ValueError('随机种子需要整数')
    ref=request['original']
    x=request['source']
    origin,_,_=e.audit(case,ref['rows'],ref['briefings'],fixed=True)
    current,_,_=e.audit(case,x['rows'],x['briefings'],origin['loans'],fixed=True)
    v.require(current['work']==origin['work'] and current['levels']==origin['levels'],'原清单不符')
    v.require(all(t<=origin['resume'][k] for k,t in current['resume'].items()),'起始候选比原班表复机更晚')
    v.require(current['people']<=origin['people'],'起始候选增加人数')
    stamp=v.stamp(case)
    t=perf_counter()
    p=Neighborhood(case,x,origin['loans'],origin['resume'])
    result=dict(source=stamp,anchor=v.stamp([ref['rows'],ref['briefings']]),
                initial=v.stamp([x['rows'],x['briefings']]),cap=origin['loans'],
                deadlines=origin['resume'],read_only=True,seed=seed,options=[],status='feasible',
                global_optimality_proven=False)
    def save(label):
        sol=annotated(p,ref,label,t)
        m=sol['m']
        v.require(m['people']<=current['people'] and m['work']==origin['work'],'压减后超出初始规模')
        result['options'].append(sol)
        if progress:print(m['count'],label,m['people'],m['loans'],m['travel'],m['overtime'],sol['seconds'],flush=True)
    p.iterate(seed)
    save('I1')
    p.iterate(seed+1,attempts=6)
    p.iterate(seed+2,attempts=4)
    p.rebind()
    p.polish()
    save('I2')
    p.iterate(seed+4,attempts=7)
    p.tidy()
    p.polish()
    save('I3')
    p.iterate(seed+5,attempts=7)
    p.tidy()
    p.polish()
    p.rebind()
    p.tidy()
    p.polish()
    save('I4')
    v.require(stamp==v.stamp(case),'不应修改输入')
    return result


def build(n):
    d,ref,x=source_for(n)
    result=run(d,dict(original=ref,source=x),True)
    FOLDER.mkdir(exist_ok=True,parents=True)
    v.save(FOLDER/f'{n}.json.gz',result)


def verify_saved():
    total=0
    for n in [500,1000]:
        d,ref,x=source_for(n)
        result=v.read(FOLDER/f'{n}.json.gz')
        v.require(result['source']==v.stamp(d) and result['anchor']==v.stamp([ref['rows'],ref['briefings']])
                  and result['initial']==v.stamp([x['rows'],x['briefings']]),'输入或基线被修改')
        origin=e.audit(d,ref['rows'],ref['briefings'],fixed=True)[0]
        v.require(result['cap']==origin['loans'] and result['deadlines']==origin['resume'],'借调或复机限制错误')
        v.require([r['id'] for r in result['options']]==['I1','I2','I3','I4'],'阶段记录不全')
        last=e.audit(d,x['rows'],x['briefings'],origin['loans'],fixed=True)[0]['people']
        for sol in result['options']:
            validate(d,ref,origin,sol)
            v.require(sol['m']['people']<=last,'人数反向上升')
            last=sol['m']['people']
            total+=1
    return total


if __name__=='__main__':
    if '--verify' not in sys.argv:
        for n in (500,1000):build(n)
    print('复验通过',verify_saved())
