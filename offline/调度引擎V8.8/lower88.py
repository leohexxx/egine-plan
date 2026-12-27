"""Fixed orders. Dual prices proposed by LP, proved by integer path replay.
No frozen-time bound is used to constrain the all-reschedulable optimum.
"""
from collections import Counter,defaultdict
from math import isfinite
import csv
from time import perf_counter
from bridge88 import E,OLD,v,e
import exact87 as old

F=E/'下界'
SCALE=10**9

def check(test,msg):
    if not test:raise ValueError(msg)


def profile(case,finish):
    d,orders,plans,steps,_,pred=old._shape(case)
    limits=old._horizon(d,finish)
    ps=sorted(d['plans'],key=lambda p:p['plan'])
    tick=d['tick']
    check(1<=len(ps)<=4 and len({(p['plant'],p['unit']) for p in ps})==len(ps),'需1至4台不同机组')
    check(all(p['plant'] and p['unit'] for p in ps),'机组和厂部标识不全')
    check(not any(p.get('allow_split_briefing') for p in ps),'请另核分批交底')
    check(not any(w.get('busy') for w in d['workers']),'该证书不处理其他来源的历史占用')
    ids=[p['plan'] for p in ps]
    pos={k:i for i,k in enumerate(ids)}
    start=[p['begin']+p['delivery'] for p in ps]
    stop=[limits[p['plan']]-p['restart'] for p in ps]
    a=min(start)
    b=max(stop)
    check(a>=0 and a//1440==(b-1)//1440 and a<b and (b-a)//tick<=60,'需同一自然日内不超过60格')
    check(all(t%tick==0 for t in start+stop),'时间未对齐')
    check(all(not z.get('simulated') for z in d['workers']),'不含模拟增援')
    check(all(p.get('plan') and not p.get('temporary_transfers') for p in ps),'不支持临时调入')
    # There may be intermediate event locations. A metric ensures omitting them can
    # never increase the minimum travel time in the relaxed path.
    tr=d['rules']['transfer']
    check(0<=tr[0]<=tr[1]<=tr[2] and tr[1]%tick==tr[2]%tick==0,'跨区域转场必须对齐且同设备层级费用不更高')
    check(all(z.get('kind')=='work' and z.get('plant') and z.get('unit') and z.get('equipment')
              and z.get('order') not in orders for z in d.get('events',[])),'不支持非施工或未知地点的占用')
    # Guarantee no order identifier, even for a daily order, can bypass cross-site travel.
    places={}
    for z in d.get('events',[]):
        key=z['order']
        at=z['plant'],z['unit'],z['equipment']
        check(places.setdefault(key,at)==at,'同一外部任务地点不唯一')
    groups={(plans[k]['plan'],o['team']) for k,o in orders.items() if o.get('briefing')}
    names={f'交底-{plan}-{team}' for plan,team in groups}
    check(len(names)==len(groups) and not names&(set(orders)|set(places)),'交底与施工单号冲突')
    check(all(z.get('equipment') and z['equipment']!='*' for z in orders.values()),'设备标识不明')
    cap=old._workcap(d,a,b)
    move=[[0 if i==j else tr[1 if p['plant']==q['plant'] else 2]//tick
           for j,q in enumerate(ps)] for i,p in enumerate(ps)]
    lo,hi=old._ranges(plans,steps,pred,limits)
    visits=Counter()
    latest={}
    jobs={}
    for k,s in steps.items():
        oid=k[0]
        o=orders[oid]
        i=pos[plans[oid]['plan']]
        demand=sum(s['crew'].values())
        if not demand:continue
        duration=s['minutes']
        talk=o.get('briefing',0)
        check(talk in [0,tick] and duration%tick==0,'该证书支持一次一格交底及整格施工')
        # Mandatory members of a single group must all finish the briefing before
        # the first use of any one member on any briefed order of the same group.
        if talk:
            g=i,o['team']
            latest[g]=min(latest.get(g,b),hi[k]-duration-talk)
        left=(max(start[i]+talk,lo[k])-a+tick-1)//tick
        right=(min(stop[i],hi[k])-a)//tick
        check(right-left>=duration//tick,'工艺路径或交底后窗口不足')
        cat=2*i+int(bool(talk))
        visits[cat,left,right,duration//tick]+=demand
        jobs[k]=(i,o['equipment'],demand)
    check(bool(visits),'需至少一道人工工序')
    deadlines=[max(((z-a)//tick for (j,g),z in latest.items() if j==i),default=-1) for i in range(len(ps))]
    return dict(tick=tick,first=a,cap=cap,ids=ids,start=[(s-a)//tick for s in start],end=[(s-a)//tick for s in stop],
                deadline=deadlines,periods=(b-a)//tick,move=move,switch=tr[0],limits=limits,
                jobs=jobs,demand=[(*key,n) for key,n in sorted(visits.items())])


def graph(g):
    """A path is a single unrestricted worker's relaxed itinerary.
    A person can attend once, covering all teams in a plan. This is a relaxation.
    """
    m=len(g['ids']);T=g['periods']
    source=(0,-1,0)
    arcs={}
    blocks=[set() for _ in range(T+1)]
    blocks[0].add(source)
    eligible=set()
    for c,a,b,_,_ in g['demand']:
        eligible.update((c,t) for t in range(a,b))
    # A move jumps directly to the beginning of the next useful event. Waiting is free.
    for t in range(T):
        for state in sorted(blocks[t]):
            _,i,mask=state
            links=[((t+1,i,mask),None,0)]
            for j in range(m):
                travel=0 if i<0 else g['move'][i][j]
                u=t+travel
                if not g['start'][j]<=u<g['end'][j]:continue
                paid=travel+1
                bit=1<<j
                if not mask&bit and u<=g['deadline'][j]:
                    links.append(((u+1,j,mask|bit),None,paid))
                for cat in range(2*j,2*j+1+int(bool(mask&bit))):
                    if (cat,u) in eligible:
                        links.append(((u+1,j,mask),(cat,u),paid))
            for target,_,_ in links:blocks[target[0]].add(target)
            arcs[state]=links
    return arcs,source


def prices(g,arcs,source,seconds):
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix
    objective=[];r=[];c=[];vls=[];rhs=[]
    def var(k=0):
        objective.append(k)
        return len(objective)-1
    def le(terms,b=0):
        for j,value in terms:
            if j is not None:
                r.append(len(rhs));c.append(j);vls.append(value)
        rhs.append(b)
    T=g['periods'];width=2*len(g['ids'])
    z={(role,t):var() for role in range(width) for t in range(T)}
    lam=var()
    f={k:var() for k in arcs}
    for state,links in arcs.items():
        for target,pay,paid in links:
            le([(f[state],-1),(f.get(target),1),(z.get(pay),1),(lam,-paid)])
    le([(f[source],1),(lam,g['cap']/g['tick'])],1)
    for cat,a,b,du,n in g['demand']:
        price=var(-du*n)
        for t in range(a,b):
            le([(price,1),(z[cat,t],-1),(var(n),-1)])
    mat=coo_matrix((vls,(r,c)),shape=(len(rhs),len(objective))).tocsr()
    sol=linprog(objective,A_ub=mat,b_ub=rhs,bounds=(0,1),method='highs',options={'time_limit':float(seconds)})
    if not sol.success or sol.fun>=0:
        return [[1]*T for _ in range(width)],0
    ints=np.maximum(0,np.rint(sol.x*SCALE)).astype('int64')
    return [[int(ints[z[k,t]]) for t in range(T)] for k in range(width)],int(ints[lam])


def replay(g,arcs,source,p,lam):
    """Integer separation over all relaxed worker itineraries, independent of LP."""
    T=g['periods']
    check(type(lam)==int and lam>=0 and len(p)==2*len(g['ids']) and all(
        len(row)==T and all(type(v)==int and v>=0 for v in row) for row in p),'无效证书权重')
    totals={}
    for k,links in reversed(list(arcs.items())):
        totals[k]=max(totals.get(to,0)+(p[tag[0]][tag[1]] if tag else 0)-lam*paid for to,tag,paid in links)
    # Each retained shift or trip occupies a whole number of ticks of work.
    budget=totals[source]+(g['cap']//g['tick'])*lam
    obligation=sum(n*sum(sorted(p[c][a:b])[:du]) for c,a,b,du,n in g['demand'])
    check(budget>0 and obligation>0,'证书无有效容量或必要工作量')
    n=(obligation+budget-1)//budget
    return dict(prices=p,lambda_tick=lam,required=obligation,individual=budget,prior=(n-1)*budget,lower=n,
                states=len(arcs),slots=T,tick=g['tick'],cap=g['cap'],first=g['first'],ids=g['ids'],
                deadline=g['deadline'],move=g['move'])


def path(case,finish=None,seconds=12,proof=None):
    g=profile(case,finish)
    arcs,s=graph(g)
    z=prices(g,arcs,s,seconds)[0] if proof is None else proof['prices']
    return certify(g,arcs,s,z,proof)

def frozen(g,roster):
    """A certified incompatible set when work is frozen to its actual ticks and equipment."""
    import numpy as np
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import maximum_flow,breadth_first_order
    demand=Counter()
    for row in roster['rows']:
        at=g['jobs'].get((row['order'],row['step']))
        if at is None:continue
        i,eq,n=at
        for t in range(row['begin'],row['finish'],g['tick']):
            demand[t,i,eq]+=n
    keys=sorted(demand)
    m=len(keys)
    check(0<m<=2800,'固定时刻见证支持最多2800个不同设备时段')
    def canfollow(a,b):
        t,i,eq=a
        u,j,f=b
        gap=g['move'][i][j]*g['tick'] if i!=j else (min(g['switch'],g['tick']) if eq!=f else 0)
        return t+g['tick']+gap<=u
    n=sum(demand.values())
    check(n<2**30,'冻结人数超过当前整数流容量，需分批核验')
    A=np.zeros((2*m+2,2*m+2),dtype='int32')
    for i,a in enumerate(keys):
        A[-2,i]=A[m+i,-1]=demand[a]
        for j in range(i+1,m):
            if canfollow(a,keys[j]):A[i,m+j]=n+1
    cap=csr_matrix(A)
    flow=maximum_flow(cap,m*2,m*2+1)
    remainder=cap-flow.flow
    remainder.eliminate_zeros()
    reach=set(breadth_first_order(remainder,2*m,return_predecessors=False))
    anti=[a for i,a in enumerate(keys) if i in reach and m+i not in reach]
    check(not any(canfollow(a,b) for a in anti for b in anti),'不相容证明存在可串接任务')
    value=sum(demand[a] for a in anti)
    check(value==n-flow.flow_value,'冻结证明与链覆盖矛盾')
    return dict(lower=value,conflict=[[t,g['ids'][j],eq,demand[t,j,eq]] for t,j,eq in anti])

def restricted(g,arcs,source):
    """Expand an itinerary by spent ticks. Collapse nonbinding residual budgets only."""
    cap=g['cap']//g['tick']
    labels={source:{0}}
    new={}
    for state,links in arcs.items():
        for prev in sorted(labels.get(state,())):
            choices=[]
            for target,tag,charge in links:
                used=prev+charge
                if used>cap:continue
                if cap-used>=g['periods']-target[0]:
                    # From this point even continuous work cannot hit the limit.
                    used=0
                labels.setdefault(target,set()).add(used)
                choices.append(((target,used),tag,0))
            new[state,prev]=choices
    return new,(source,0)


def certify(g,arcs,s,z,proof=None):
    expanded,origin=restricted(g,arcs,s)
    pmax=g['cap']//g['tick']
    static=[[max(1,pmax-3)+k%2]*g['periods'] for k in range(2*len(g['ids']))]
    # The LP multiplier is for suggesting prices only. The final Bellman network
    # enforces capacity exactly on each relaxed itinerary.
    candidates=[replay(g,expanded,origin,z,0)]
    if proof is None:
        candidates.append(replay(g,expanded,origin,static,0))
    r=max(candidates,key=lambda item:item['lower'])
    check(proof is None or proof==r,'整数路径证书无法重现')
    return r


def run(case,roster,finish=None,*,seconds=10,certificate=None):
    check(type(seconds) in (int,float) and isfinite(seconds) and seconds>0,'需要正的 LP 建议时间')
    d=profile(case,finish)
    m,_,_=e.audit(case,roster['rows'],roster['briefings'],fixed=True)
    check(all(m['resume'][k]<=z for k,z in d['limits'].items()),'上界派工不满足截止')
    path_proof=path(case,finish,seconds,certificate)
    frozen_proof=frozen(d,roster)
    peak=Counter()
    for row in roster['rows']:
        for t in range(row['begin'],row['finish'],d['tick']):
            peak[t]+=sum(len(ws) for ws in row['crew'].values())
    top=max(peak.values())
    compressed=max(path_proof['lower'],frozen_proof['lower'])
    check(top<=compressed<=m['people'],'人数与见证矛盾')
    return dict(source=v.stamp(case),witness=roster.get('id'),work=v.stamp([roster['rows'],roster['briefings']]),
                status='optimal' if path_proof['lower']==m['people'] else 'bounded',
                fixed=True,scope='全部施工订单不变，复机不晚于指定截止，允许在窗口内重新排工序',
                upper=m['people'],lower=path_proof['lower'],finish=d['limits'],
                gap_people=m['people']-path_proof['lower'],certificate=path_proof,
                frozen_lower=compressed,mandatory_peak=top,frozen_certificate=frozen_proof,
                frozen_scope='附加条件，仅限该班表逐工序起止及拆分时段不变，允许换人',
                max_excess_pct=100*(m['people']-path_proof['lower'])/path_proof['lower'])


def samples():
    for n in [500,1000]:
        case=e.base.sample(n)
        s=next(z for z in v.read(old.OLD/'evidence/扩量'/f'{n}.json.gz')['options'] if z['id']=='S27')
        for label,deadline in [('原窗口',None),('S27',s['m']['resume'])]:
            yield n,label,case,s,deadline


def generate():
    F.mkdir(exist_ok=True,parents=True)
    rows=[]
    groups=[]
    for n,label,case,s,deadline in samples():
        start=perf_counter()
        r=run(case,s,deadline)
        oldpath=old.E/(f'{n}单原窗口.json' if deadline is None else f'{n}单各机组提前复机上限.json')
        prev=v.read(oldpath)
        check(prev['source']==r['source'] and prev['finish']==r['finish'] and prev['upper']==r['upper'],'V8.7 对照输入不符')
        check(prev['lower']<=r['lower'],'建议权重不足，需重新检查')
        v.save(F/f'{n}-{label}.json',r)
        row=[n,label,prev['lower'],r['lower'],r['upper'],r['gap_people'],r['mandatory_peak'],r['frozen_lower'],
             r['certificate']['required'],r['certificate']['individual'],r['certificate']['prior'],round(perf_counter()-start,4)]
        print(row,flush=True)
        rows.append(row)
        if deadline is None:
            groups.extend([[n,*z] for z in r['frozen_certificate']['conflict']])
    for path,head,body in [
        ('全量与冻结时刻.csv',['单量','口径','V8.7下界','V8.8下界','S27可行人数','未排除差距人数','S27施工峰值','仅限S27工序时刻不变下界','最低必要总权值','单人最大权值','少一人可供权值','耗时秒'],rows),
        ('冻结时刻冲突团.csv',['单量','施工时段起分','计划','设备','需同时在场人数'],groups)]:
        with (F/path).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f,lineterminator='\n')
            w.writerow(head)
            w.writerows(body)


def verify_saved():
    for n,label,case,s,deadline in samples():
        z=v.read(F/f'{n}-{label}.json')
        rebuilt=run(case,s,deadline,certificate=z['certificate'])
        check(rebuilt==z,f'{n}/{label} 证明不一致')
    return True


if __name__=='__main__':
    import sys
    if '--verify' not in sys.argv:generate()
    print('整数证明及班表回放',verify_saved())
