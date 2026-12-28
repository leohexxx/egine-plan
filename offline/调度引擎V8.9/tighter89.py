"""V8.9 integer pricing proof under a distinct-worker loan budget.
The LP only suggests prices. Reconstruct each person's maximal payment with an
integer DAG, then compare aggregate mandatory demand to an upper envelope.
"""
from collections import Counter,defaultdict
from graphlib import TopologicalSorter
import csv
from time import perf_counter
from bridge89 import E,OLD,v,e,lower88 as base
from lower88 import check

DIR=E/'下界'
SCALE=10**9

def prepare(case,finish):
    g=base.profile(case,finish)
    d,o,p,steps,_,pred=base.old._shape(case)
    q=g['tick']
    a=g['first']
    check(all(x['company'] and isinstance(x['company'],str) for x in o.values()),'单位缺失')
    # A single briefing request can relax all teams of a unit. For a worker who
    # never leaves their employer, only that employer's teams can apply.
    companies=sorted({x['company'] for x in o.values()})
    check(len(companies)<=8,'单位数量过多')
    pos={x:i for i,x in enumerate(g['ids'])}
    latest={}
    # Start with absolute work windows and mandatory precedence. Tighten with
    # minimum briefing duration before each staffed operation, then forward-propagate.
    lo,hi=base.old._ranges(p,steps,pred,g['limits'])
    totals=Counter()
    for k in TopologicalSorter({k:sorted(pred[k]) for k in steps}).static_order():
        oid=k[0]
        plan=p[oid]; z=o[oid]; s=steps[k]
        count=sum(s['crew'].values())
        talk=z.get('briefing',0)
        lo[k]=max([lo[k]]+[lo[h]+steps[h]['minutes'] for h in pred[k]])
        if not count:continue
        lo[k]=max(lo[k],plan['begin']+plan['delivery']+talk)
        j=pos[plan['plan']]
        minutes=s['minutes']
        if talk:
            key=j,z['team']
            latest[key]=min(latest.get(key,hi[k]),hi[k]-minutes-talk)
        left=(lo[k]-a+q-1)//q;right=(hi[k]-a)//q
        check(0<=left<right<=g['periods'] and right-left>=minutes//q,'工序窗口不足')
        totals[companies.index(z['company']),2*j+int(bool(talk)),left,right,minutes//q]+=count
    deadlines=[[-1]*len(g['ids']) for _ in companies]
    for k in steps:
        z=o[k[0]]
        if sum(steps[k]['crew'].values()) and z.get('briefing'):
            j=pos[p[k[0]]['plan']]
            i=companies.index(z['company'])
            deadlines[i][j]=max(deadlines[i][j],(latest[j,z['team']]-a)//q)
    g.update(companies=companies,channel=deadlines,loads=sorted((*key,n) for key,n in totals.items()))
    return g


def channels(g,split):
    """Exact expenditure labels in each relaxed path. Last channel is unbounded mobility."""
    def network(deadlines,loads):
        model=dict(g,deadline=deadlines,demand=loads)
        return base.restricted(model,*base.graph(model))
    output=[]
    if split:
        for i,deadline in enumerate(g['channel']):
            loads=[(c,a,b,h,n) for j,c,a,b,h,n in g['loads'] if i==j]
            output.append(network(deadline,loads))
    output.append(network(g['deadline'],g['demand']))
    return output


def price(g,nets,cap,seconds):
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix
    d=[];r=[];c=[];values=[];rhs=[]
    def var(cost=0):
        d.append(cost)
        return len(d)-1
    def le(row,b=0):
        for col,v in row:
            if col is not None:
                r.append(len(rhs));c.append(col);values.append(v)
        rhs.append(b)
    z={}
    shared={}
    split=len(nets)>1
    for i,k,a,b,h,n in g['loads']:
        if not split:i=0
        pay=var(-h*n)
        for t in range(a,b):
            if (i,k,t) not in z:
                z[i,k,t]=var()
                if split:
                    if (k,t) not in shared:shared[k,t]=var()
                    le([(z[i,k,t],1),(shared[k,t],-1)])
            le([(pay,1),(z[i,k,t],-1),(var(n),-1)])
    extra=var(cap)
    for channel,(arcs,source) in enumerate(nets):
        cross=split and channel==len(nets)-1
        f={state:var() for state in arcs}
        lookup=shared if cross else {(k,t):v for (i,k,t),v in z.items() if channel==i}
        for state,links in arcs.items():
            for tail,tag,_ in links:
                le([(f[state],-1),(f.get(tail),1),(lookup.get(tag),1)])
        le([(f[source],1),(extra if cross else None,-1)],1)
    mat=coo_matrix((values,(r,c)),shape=(len(rhs),len(d))).tocsr()
    sol=linprog(d,A_ub=mat,b_ub=rhs,bounds=(0,10),method='highs',
                options={'time_limit':float(seconds)})
    if not sol.success:return None
    arr=np.maximum(0,np.rint(sol.x*SCALE)).astype('int64')
    prices=[[[0]*g['periods'] for _ in range(len(g['ids'])*2)] for _ in g['companies']]
    for i,k,a,b,h,n in g['loads']:
        for t in range(a,b):prices[i][k][t]=int(arr[z[(i if split else 0),k,t]])
    return prices


def prove(g,nets,cap,prices):
    width=2*len(g['ids'])
    T=g['periods']
    check(len(prices)==len(g['companies']) and all(len(block)==width and all(len(row)==T and
          all(type(z)==int and z>=0 for z in row) for row in block) for block in prices),'无效定价')
    allp=[[max(x[k][t] for x in prices) for t in range(T)] for k in range(width)]
    need=sum(n*sum(sorted(prices[i][k][a:b])[:h]) for i,k,a,b,h,n in g['loads'])
    def longest(net,p):
        arcs,source=net
        labels={}
        for state,links in reversed(list(arcs.items())):
            labels[state]=max(labels.get(tail,0)+(0 if tag is None else p[tag[0]][tag[1]])
                              for tail,tag,_ in links)
        return labels[source]
    # A non-borrowed person may never collect more than all possible work of that company.
    totals=[0]*len(prices)
    for i,k,a,b,h,n in g['loads']:
        totals[i]+=n*sum(sorted(prices[i][k][a:b],reverse=True)[:h])
    own=[min(longest(net,p),totals[i]) for i,(net,p) in enumerate(zip(nets[:-1],prices))]
    any_max=longest(nets[-1],allp)
    core=max(own) if own else any_max
    check(need>0 and 0<core<=any_max,'权值退化')
    def covering(n):
        return n*core+min(n,cap)*(any_max-core)
    lower=min((need+any_max-1)//any_max,cap)
    lower+=(max(0,need-covering(lower))+core-1)//core
    check(covering(lower-1)<need<=covering(lower),'人数取整异常')
    return dict(prices=prices,split=bool(own),required=need,company_max=own,
                all_max=any_max,regular_max=core,prior=covering(lower-1),enough=covering(lower),lower=lower,
                companies=g['companies'],deadline=g['channel'],tick=g['tick'],first=g['first'])

def run(case,roster,finish,cap,*,seconds=45,previous=0,certificate=None):
    check(type(cap)==int and cap>=0,'借调上限异常')
    g=prepare(case,finish)
    m,_,_=e.audit(case,roster['rows'],roster['briefings'],cap,fixed=True)
    check(all(m['resume'][pid]<=bound for pid,bound in g['limits'].items()),'班表超出逐机组复机上限')
    if certificate is not None:
        nets=channels(g,certificate['split'])
        proof=prove(g,nets,cap,certificate['prices'])
        check(proof==certificate,'整数证书被改写')
    else:
        proofs=[]
        for mode in [True,False]:
            nets=channels(g,mode)
            z=price(g,nets,cap,seconds)
            if z is not None:
                proofs.append(prove(g,nets,cap,z))
                if proofs[-1]['lower']>previous: break
        check(proofs,'定价超时，未给出证书')
        proof=max(proofs,key=lambda p:p['lower'])
    check(0<proof['lower']<=m['people'],'原始见证与下界矛盾')
    return dict(source=v.stamp(case),finish=g['limits'],cap=cap,previous=previous,lower=proof['lower'],
                certificate=proof,scope='固定全部委托单和逐机组复机上限，允许调时，借调去重须不超过 cap')

def baseline(n,label,d,s,finish):
    anchor=v.read(OLD/f'evidence/下界/{n}-{label}.json')
    g=base.profile(d,finish)
    check(v.stamp(d)==anchor['source'] and g['limits']==anchor['finish'],'原下界基准不同')
    return anchor['lower']

def generate():
    DIR.mkdir(exist_ok=True,parents=True)
    for n,label,d,s,finish in base.samples():
        if finish is None:continue
        prior=baseline(n,label,d,s,finish)
        start=perf_counter()
        r=run(d,s,finish,s['m']['loans'],previous=prior,seconds=75)
        print(n,label,r['lower'],r['certificate']['split'],round(perf_counter()-start,2),flush=True)
        v.save(DIR/f'{n}-{label}.json',r)

def accounting(case,g,roster):
    """With all operations fixed, a briefing is pinned if first use is one tick after delivery."""
    _,orders,plans,_,_,_=base.old._shape(case)
    q=g['tick']
    first={}
    for row in roster['rows']:
        oid=row['order']
        order=orders[oid]
        if order.get('briefing') and sum(map(len,row['crew'].values())):
            key=(plans[oid]['plan'],order['team'])
            first[key]=min(row['begin'],first.get(key,row['begin']))
    needs=Counter()
    for row in roster['rows']:
        oid=row['order']
        at=g['jobs'].get((oid,row['step']))
        if not at:continue
        i,eq,n=at
        check(n==sum(map(len,row['crew'].values())),'岗位数不一致')
        order=orders[oid]
        pin=False
        if order.get('briefing'):
            key=(plans[oid]['plan'],order['team'])
            pin=first[key]==g['first']+(g['start'][i]+1)*q
        for a in range(row['begin'],row['finish'],q):
            t=(a-g['first'])//q
            needs[i,t,int(pin),eq]+=n
    return needs


def conflict(g,u,w):
    """If True, a single employee cannot meet both tasks even allowing arbitrary trade changes."""
    i,t,p,e0=u
    j,r,h,e1=w
    if t==r:return True
    obligations={(t,i,e0),(r,j,e1)}
    if p:obligations.add((g['start'][i],i,'*'))
    if h:obligations.add((g['start'][j],j,'*'))
    seq=sorted(obligations)
    for (a,l,x),(b,k,y) in zip(seq,seq[1:]):
        extra=g['move'][l][k] if k!=l else int(g['switch']>0 and x!=y and '*' not in (x,y))
        if b<a+1+extra:return True
    return False


def fixed(case,roster,finish,*,seconds=6,witness=None):
    """CP-SAT suggests cliques. Replay requires only integer tests of every pair."""
    g=base.profile(case,finish)
    m,_,_=e.audit(case,roster['rows'],roster['briefings'],fixed=True)
    check(all(m['resume'][k]<=g['limits'][k] for k in m['resume']),'复机上限不符')
    demand=accounting(case,g,roster)
    if witness is None:
        from ortools.sat.python import cp_model
        model=cp_model.CpModel()
        groups={k[:3]:model.new_bool_var('') for k in demand}
        chosen={k:model.new_bool_var('') for k in demand}
        members=defaultdict(list)
        for k in chosen:
            model.add(chosen[k]<=groups[k[:3]])
            members[k[:3]].append(k)
        for a,left in enumerate(sorted(groups)):
            for b in sorted(groups)[a+1:]:
                # Cross-unit travel depends only on the sites. Equipment names matter
                # for consecutive ticks inside one unit, when the equipment must match.
                if left[0]==b[0] and abs(left[1]-b[1])==1 and g['switch']>0:
                    for k in members[left]:
                        z=(*b,k[3])
                        if z in chosen and not conflict(g,k,z):
                            model.add(chosen[k]+chosen[z]<=1)
                elif not conflict(g,(*left,'x'),(*b,'x')):
                    model.add(groups[left]+groups[b]<=1)
        model.maximize(sum(n*chosen[k] for k,n in demand.items()))
        solver=cp_model.CpSolver()
        solver.parameters.num_search_workers=1
        solver.parameters.random_seed=113
        solver.parameters.max_time_in_seconds=seconds
        status=solver.solve(model)
        check(status in (cp_model.OPTIMAL,cp_model.FEASIBLE),'尚未搜索到冻结冲突团')
        anti=sorted(k for k,x in chosen.items() if solver.value(x))
    else:
        anti=[tuple(x[:4]) for x in witness]
    check(len(anti)==len(set(anti)) and all(k in demand for k in anti),'重复或未知岗位组')
    check(all(conflict(g,k,x) for j,k in enumerate(anti) for x in anti[j+1:]),'岗位存在可兼任对')
    counts=[[*k,demand[k]] for k in anti]
    check(witness is None or witness==counts,'岗位组权重异常')
    bound=sum(demand[k] for k in anti)
    check(0<bound<=m['people'],'冻结冲突团超过完整班表人数')
    return dict(source=v.stamp(case),roster=v.stamp([roster['rows'],roster['briefings']]),
                lower=bound,upper=m['people'],witness=counts,ids=g['ids'],first=g['first'],tick=g['tick'],
                scope='只适用于该班表每一段工序时刻全部锁定后，允许换人，交底时刻由首次用工反推')

def review(generate_fixed=False,write=False):
    global_rows=[]
    fixed_rows=[]
    for n,label,d,s,finish in base.samples():
        if finish is None:continue
        old=baseline(n,label,d,s,finish)
        r=v.read(DIR/f'{n}-{label}.json')
        proof=r['certificate']
        cap=s['m']['loans']
        check(r==run(d,s,finish,cap,previous=old,certificate=proof),'逐机组期限证据与重算不符')
        global_rows.append([n,cap,old,r['lower'],proof['regular_max'],proof['all_max'],
                            proof['required'],proof['prior'],proof['enough']])
        option=v.read(OLD/f'evidence/上界/{n}-保限.json.gz')['options'][-1]
        for obj in (s,option):
            key=obj['id']
            path=DIR/f'{n}-冻结-{key}.json'
            if generate_fixed:v.save(path,fixed(d,obj,finish))
            z=v.read(path)
            check(z==fixed(d,obj,finish,witness=z['witness']),'冻结冲突团证据重验失败')
            previous=base.frozen(base.profile(d,finish),obj)['lower']
            fixed_rows.append([n,key,previous,z['lower'],z['upper'],len(z['witness'])])
    for file,head,body in [('逐台截止.csv',['单量','借调上限','V8.8下界','V8.9下界','常规单人权值上限','借调单人权值上限',
                        '最低工作权值','下界减一人所能提供权值','下界人数所能提供权值'],global_rows),
                        ('固定工序时刻.csv',['单量','锁定时刻模板','V8.8下界','V8.9下界','模板派工人数','不相容岗位组数'],fixed_rows)]:
        path=DIR/file
        if write:
            with path.open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f,lineterminator='\n')
                w.writerow(head)
                w.writerows(body)
        with path.open(encoding='utf-8-sig') as f:
            check(list(csv.reader(f))==[head]+[list(map(str,r)) for r in body],'与汇总表不一致')
    return len(global_rows)+len(fixed_rows)


def verify_saved():
    return review()


if __name__=='__main__':
    import sys
    if '--verify' not in sys.argv:
        generate()
        review(generate_fixed=True,write=True)
    print('V8.9 人数下界整数核验',verify_saved())
