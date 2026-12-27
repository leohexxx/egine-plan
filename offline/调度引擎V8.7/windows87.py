"""Joint outage-window proposals. Calendar moves are trials, never writes."""
from copy import deepcopy
from collections import defaultdict,Counter
from heapq import heappop,heappush
from math import prod,isfinite
from time import perf_counter
import bridge87
from bridge87 import engine86 as e,v
from planner.protection import _fixed
from planner.external import normalize_external, audit_external
from samples86 import case,order,step,worker


def integer(n,minimum=0):
    if type(n)!=int or n<minimum:
        raise ValueError('需要不小于 '+str(minimum)+' 的整数')
    return n


def rates(options,plans):
    raw=options.get('impact',{})
    if not isinstance(raw,dict) or set(raw)-set(plans):
        raise ValueError('影响权重的计划编号错误')
    out={}
    for pid in plans:
        r=raw.get(pid,{})
        if not isinstance(r,dict) or set(r)-{'early','late','extra','fixed'}:
            raise ValueError('调整成本仅支持 early、late、extra、fixed')
        vals=dict(early=1,late=1,extra=1,fixed=0)
        vals.update(r)
        if any(type(x) not in (float,int) or not isfinite(x) or x<0 for x in vals.values()):
            raise ValueError('影响参数必须为非负有限值')
        out[pid]=vals
    return out


def grid(p,d,req):
    # A bounded search horizon is a computational parameter, never a plant authorization.
    q=d['tick']
    span=integer(req.get('horizon',1440))
    allowed=p.get('allowed_windows')
    original=p['begin']
    minimum=max(0,d.get('now',0))
    if type(p.get('immovable',False))!=bool or type(p.get('key_unit',False))!=bool:
        raise ValueError('禁移与重点保障必须是布尔值')
    locked=(p.get('immovable') or _fixed(p) or p.get('issued') or p.get('stage')=='issued' or
        any(_fixed(o) or any(_fixed(s) for s in o['steps']) for o in p['orders']) or
        any(r['order'] in {o['id'] for o in p['orders']} for r in d.get('published_rows',[])))
    lo,hi=p.get('offset_range',[-span,span])
    if type(lo)!=int or type(hi)!=int or lo>hi:
        raise ValueError('移窗范围错误')
    if max(abs(lo),abs(hi))>525600:
        raise ValueError('本次试算偏移限定在一年内')
    choices=p.get('proposals',d.get('proposals'))
    if choices is not None and (not isinstance(choices,list) or any(type(x)!=int or x%q for x in choices)):
        raise ValueError('偏移候选须为时间网格的整数倍')
    ext=p.get('extensions',d.get('extensions'))
    if ext is not None and (not isinstance(ext,list) or any(type(x)!=int or x<0 or x%q for x in ext)):
        raise ValueError('延时必须为非负时间步整数倍')
    maxext=integer(p.get('max_extend',max(ext or [0])))
    extras=sorted(set([0]+ext)) if ext is not None else range(0,maxext+1,q)
    if p.get('no_extend'):extras=[0]
    if locked:
        shifts=[0]
        extras=[0]
    else:
        shifts=sorted(set([0]+choices)) if choices is not None else range(-((-lo)//q)*q,hi+1,q)
    if len(shifts)*len(extras)>100000:
        raise ValueError('单机组候选超过10万，请缩小搜索时段')
    out=[]
    for offset in shifts:
        a=original+offset
        if a<minimum or not lo<=offset<=hi:
            continue
        for extra in extras:
            if extra>maxext or (offset and extra and not d.get('combined_adjustments',True)):
                continue
            if allowed is not None and not any(l<=a and a+p['window']+extra<=h for l,h in allowed):
                continue
            if any(a<h and a+p['window']+extra>l for l,h in p.get('forbidden_windows',[])):
                continue
            out.append((offset,extra))
    return out


def changed(raw,edits):
    d=deepcopy(raw)
    for p in d['plans']:
        off,extra=edits[p['plan']]
        p['begin']+=off
        p['window']+=extra
        # Existing independent deadlines and worker attendance are absolute.
        for o in p['orders']:
            for s in o['steps']:
                for dest,rel in [('earliest','start_after_stop'),('latest_finish','finish_after_stop')]:
                    if rel in s:
                        if dest in s:
                            raise ValueError('同一工序时窗不可同时指定相对和绝对时间')
                        s[dest]=p['begin']+integer(s[rel])
    return d


def mandatory(raw):
    orders={o['id']:o for p in raw['plans'] for o in p['orders']}
    keep={k for k,o in orders.items() if o['priority']=='P0'}
    stack=list(keep)
    while stack:
        for link in orders[stack.pop()].get('requires',[]):
            if link['order'] not in orders:
                raise ValueError('缺少必要前置单')
            if link['order'] not in keep:
                keep.add(link['order'])
                stack.append(link['order'])
    return keep


def required_load(d,keep):
    """Necessary capacity bound. Ignore worker calendars, travel and all precedence losses."""
    by_trade=defaultdict(list)
    count=Counter(t for w in d['workers'] if not w.get('reserve') and w.get('dispatchable',True)
                  for t in w['trades'])
    for p in d['plans']:
        a=p['begin']+p['delivery']
        b=p['begin']+p['window']-p['restart']
        for o in p['orders']:
            if o['id'] not in keep or o.get('pre_completed'):
                continue
            for step_ in o['steps']:
                if step_.get('pre_completed') or step_.get('kind') in ('briefing','wait'):
                    continue
                for t,n in step_['crew'].items():
                    by_trade[t].append((max(a,step_.get('earliest',a)),min(b,step_.get('latest_finish',b)),step_['minutes']*n))
    for t,lst in by_trade.items():
        # Energy inside a common time interval cannot exceed the entire qualified pool.
        for a in sorted(set(x for x,y,n in lst))[:24]:
            for b in sorted(set(y for x,y,n in lst if y>a))[:24]:
                required=sum(n for x,y,n in lst if x>=a and y<=b)
                if required>count[t]*(b-a):
                    return dict(trade=t,begin=a,finish=b,required=required,capacity=count[t]*(b-a))
    return None


def impact(pid,z,p,r):
    offset,extra=z
    return (int(bool(p.get('key_unit')) and any(z)),
            abs(offset)*r['early' if offset<0 else 'late']+extra*r['extra']+bool(any(z))*r['fixed'],
            int(any(z)),extra,abs(offset))


def combinations(keys,sets,costs):
    """Best-first Cartesian grid. No materialization of all combinations."""
    heap=[]
    seen=set()
    def push(idx):
        if idx in seen:
            return
        seen.add(idx)
        pieces=[costs[p][sets[p][i]] for p,i in zip(keys,idx)]
        heappush(heap,(tuple(map(sum,zip(*pieces))),idx))
    push((0,)*len(keys))
    while heap:
        rank,cur=heappop(heap)
        yield rank,{p:sets[p][cur[i]] for i,p in enumerate(keys)}
        for j,k in enumerate(keys):
            if cur[j]+1<len(sets[k]):
                push(cur[:j]+(cur[j]+1,)+cur[j+1:])


def run(case,request=None):
    req=dict(request or {})
    unexpected=set(req)-{'horizon','max_trials','max_grids','seconds','limit','impact','cap','compare_moves','fixed','edges'}
    if unexpected:raise ValueError('未知调整选项 '+str(unexpected))
    start=perf_counter()
    duration=req.get('seconds',20)
    if type(duration) not in (float,int) or not isfinite(duration) or duration<=0:
        raise ValueError('需要有效计算预算')
    until=start+duration
    trial_limit=integer(req.get('max_trials',100),1)
    grid_limit=integer(req.get('max_grids',10000),1)
    limit=integer(req.get('limit',6),1)
    fixed=req.get('fixed',False)
    if type(fixed)!=bool or type(req.get('compare_moves',False))!=bool:
        raise ValueError('选项须为布尔值')
    if case.get('stage')=='issued' or case.get('issued') or e._executing(case):
        raise ValueError('已下发或在施，改由实绩与锁定流程处理')
    if req.get('edges') and not fixed:
        raise ValueError('临时工序边请使用固定清单，选单应使用节点前置')
    if any(p['begin']<case.get('now',0) for p in case['plans']):
        return dict(status='review',reason='原始停机点已经过去，先确认实绩',options=[],read_only=True)
    if type(case.get('_external_baseline')) is dict:
        raise ValueError('请使用原始计划和外部约束，不能使用序列化后失去原锚的副本')
    anchored=normalize_external(case)
    base=e.normalize(anchored)
    original=v.stamp(case)
    plans={p['plan']:p for p in base['plans']}
    if not plans or len(plans)!=len(case['plans']):
        raise ValueError('计划号为空或重复')
    issues=e.prepare(base)[4]
    if issues:
        return dict(status='review',issues=issues,options=[],read_only=True)
    factors=rates(req,plans)
    sets={k:grid(p,base,req) for k,p in plans.items()}
    costs={k:{z:impact(k,z,p,factors[k]) for z in sets[k]} for k,p in plans.items()}
    for k in sets:
        sets[k].sort(key=lambda z:(costs[k][z],z))
    orders={o['id']:o for p in plans.values() for o in p['orders']}
    keep=mandatory(base)
    out=dict(status='unknown',source=original,read_only=True,management_required=True,write_back=False,
             factors=factors,required=sorted(keep),fixed=fixed,combinations=prod(len(s) for s in sets.values()),
             sizes={k:len(s) for k,s in sets.items()},options=[],screened=0,trials=0,trace=[],grids=0,
             global_optimality_proven=False)
    if not out['combinations']:
        out.update(status='review',empty=[k for k in sets if not sets[k]],reason='明确约束与搜索范围内没有允许的窗口')
        return out
    tried=[]
    def attempt(d,shift,rank,full,label):
        remaining=until-perf_counter()
        if remaining<=0 or out['trials']>=trial_limit:
            return
        out['trials']+=1
        ends={}
        for p in sorted(d['plans'],key=lambda s:s['begin']):
            unit=p['plant'],p['unit']
            if p['begin']<ends.get(unit,0):
                if len(out['trace'])<150:
                    out['trace'].append(dict(label=label,edits=shift,status='同一机组窗口重叠'))
                return
            ends[unit]=p['begin']+p['window']
        external=audit_external(d)
        if not external['ok']:
            out['trace'].append(dict(label=label,edits=shift,status='review',errors=external['errors']))
            return
        s=e.solve(d,mode='shift',fixed=full,cap=req.get('cap'),edges=req.get('edges',[]),
                  seconds=max(.001,min(remaining,duration*.4)))
        if not s['options']:
            if len(out['trace'])<150:
                out['trace'].append(dict(label=label,edits=shift,status=s['status'],last=s['trace'][-1:] ))
            return
        winner=next(z for z in s['options'] if z['id']==s['choices']['fast'])
        m,clock,_=e.audit(d,winner['rows'],winner['briefings'],winner['cap'],req.get('edges',[]),full)
        v.require(m==winner['m'] and keep.isdisjoint(m['postponed']),'必做或统计异常')
        home={w['id']:w['company'] for w in d['workers']}
        cell=[]
        for p in d['plans']:
            k=p['plan']
            roster={o['id'] for o in p['orders']}
            jobs=[x for x in clock['events'] if x['kind']=='work' and x.get('order') in roster]
            borrowed={x['worker'] for x in jobs if home[x['worker']]!=orders[x['order']]['company']}
            cell.append(dict(plan=k,unit=p['unit'],protected=bool(p.get('key_unit')),before=plans[k]['begin'],
                             after=p['begin'],originalEnd=plans[k]['begin']+plans[k]['window'],
                             end=p['begin']+p['window'],resume=m['resume'][k],slack=p['begin']+p['window']-m['resume'][k],
                             loan=len(borrowed),people=len({x['worker'] for x in jobs}),work=sum(x['finish']-x['begin'] for x in jobs)))
        item=dict(stage=label,external=external,planRows=cell,changes=shift,impact=rank[1],keyChanges=rank[0],
                  adjusted=rank[2],extended=rank[3],m=m,cap=winner['cap'],rows=winner['rows'],
                  briefings=winner['briefings'],source=s['source'],fixed=full)
        tried.append(item)
        return item
    zero={k:(0,0) for k in plans}
    before=changed(anchored,zero)
    zero_ok=all((0,0) in x for x in sets.values())
    out['original_allowed']=zero_ok
    out['original_pressure']=required_load(before,set(orders))
    out['mandatory_pressure']=required_load(before,keep)
    initial=None
    if zero_ok:
        initial=attempt(before,zero,(0,)*5,True,'原窗口全量')
        if not initial and not fixed and set(orders)!=keep:
            initial=attempt(before,zero,(0,)*5,False,'原窗口选单')
    if not initial or req.get('compare_moves'):
        for rank,delta in combinations(list(plans),sets,costs):
            if (out['trials']>=trial_limit or out['grids']>=grid_limit or perf_counter()>=until):
                break
            if not any(any(z) for z in delta.values()):
                continue
            out['grids']+=1
            d=changed(anchored,delta)
            lack=required_load(d,set(orders) if fixed else keep)
            if lack:
                if out['screened']<4:
                    out['trace'].append(dict(status='capacity',edits=delta,**lack))
                out['screened']+=1
                continue
            attempt(d,delta,rank,fixed,'联合窗口')
            if len(tried)>=limit*3:
                break
    def rank(r):
        m=r['m']
        return (r['adjusted']>0,r['keyChanges'],-m['levels'][1],-m['levels'][2],
                r['impact'],r['adjusted'],r['extended'],m['stop'],m['finish'],m['loans'],m['people'],m['travel']+m['overtime'])
    tried.sort(key=rank)
    if tried:
        out['status']='feasible'
        out['options']=tried[:limit]
        for j,x in enumerate(out['options'],1):
            x['id']='W%02d'%j
        out['recommended']=out['options'][0]['id']
    out.update(elapsed=round(perf_counter()-start,4),accepted=len(tried),budget=duration,
               grid_exhausted=(out['grids']+int(zero_ok)==out['combinations']))
    out['stop_reason']=('原窗口已可排' if initial and not req.get('compare_moves') else
        '候选数量已足' if len(tried)>=limit*3 else '遍历窗口网格' if out['grid_exhausted'] else
        '试排上限' if out['trials']>=trial_limit else '网格上限' if out['grids']>=grid_limit else '时间预算')
    v.require(v.stamp(case)==original,'输入被修改')
    return out


def demo():
    # Four real schedules compete for the same specialist. Each needs a full hour on site.
    staff=[worker('H01',[[360,1140]],company='检修一部',trade='焊工')]
    d=case([],staff,begin=480,window=120,delivery=30,restart=30)
    d['plans']=[]
    for i,(name,firm) in enumerate(zip(['酸轧','镀锌','精轧','卷取'],['检修一部','检修二部','检修一部','检修三部']),1):
        tasks=[]
        for k in range(4):
            code=f'{i}-{k+1}'
            if k==0:
                tasks.append(order(code,[step('稀缺资质焊接',60,{'焊工':1},split=False,change=False)],firm))
            else:
                who='Q'+str(i)+str(k)
                staff.append(worker(who,[[360,1140]],company=firm))
                tasks.append(order(code,[step('拆卸',30),step('复位',30,start=2,end=3)],firm))
        d['plans'].append(dict(plan=f'J{i}',plant='同一厂部',unit=name,begin=480,window=120,delivery=30,restart=30,
                               allow_night=False,orders=tasks))
    p,q,r,s=d['plans']
    p.update(immovable=True)
    q.update(key_unit=True,offset_range=[-90,180],allowed_windows=[[390,780]])
    r.update(offset_range=[0,240])
    s.update(allowed_windows=[[390,900]])
    d['events']=[dict(worker='Q11',order='待命',step='现场待命',kind='wait',begin=450,finish=660,
                      plant='同一厂部',unit='酸轧',equipment='设备-1-2')]
    return d,dict(horizon=300,limit=5,max_trials=70,seconds=18,impact={'J2':{'early':2,'late':1},'J3':{'late':2}})


def build():
    import csv
    folder=bridge87.HOME/'evidence/移窗'
    folder.mkdir(exist_ok=True,parents=True)
    d,q=demo()
    r=run(d,q)
    v.require(r['status']=='feasible' and len(r['options'])>=2,'四机组试排失败')
    v.save(folder/'输入.json',dict(case=d,request=q))
    v.save(folder/'联合排程.json',r)
    with (folder/'机组逐案对照.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['方案','机组','计划','重点','原停机','新停机','偏移分钟','延长分钟','复机','工期余分钟','本机施工人数','本机借入','全批去重','全批借调','全批转场人时','全批加班人时','影响分'])
        tm=lambda t:f'{t//60:02d}:{t%60:02d}'
        for o in r['options']:
            item=changed(d,o['changes'])
            m,_,_=e.audit(item,o['rows'],o['briefings'],o['cap'],fixed=o['fixed'])
            v.require(m==o['m'],'复验')
            for p in o['planRows']:
                w.writerow([o['id'],p['unit'],p['plan'],p['protected'],tm(p['before']),tm(p['after']),
                            *o['changes'][p['plan']],tm(p['resume']),p['slack'],p['people'],p['loan'],
                            m['people'],m['loans'],m['travel']/60,m['overtime']/60,o['impact']])
    return r

if __name__=='__main__':
    r=build()
    print(r['grids'],r['trials'],r['accepted'],r['elapsed'])
    for o in r['options']:print(o['changes'],o['m']['loans'],o['m']['people'],o['impact'])
