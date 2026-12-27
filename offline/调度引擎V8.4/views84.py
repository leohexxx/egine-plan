"""Turn named joint witnesses into comparable plant, order and employee timelines."""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
from time import perf_counter

HOME = Path(__file__).resolve().parent
ROOT = HOME.parent
SAMPLE = ROOT / '调度引擎V8.2/班表示例/J100K'
OLD = ROOT / '调度引擎V8.1/runs/v81/cold/J100K/113.json.gz'
sys.path.insert(0, str(ROOT / '调度引擎V8.1'))
import adaptive
import joint_search
from planner.timeline import _travel


def load():
    return json.loads((SAMPLE / '原输入.json').read_bytes())


def stamp(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':')).encode()).hexdigest()


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == '.gz' else raw)


def read(path):
    b = Path(path).read_bytes()
    return json.loads(gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def isolated(data):
    """Four independent proposals, each given the entire shared roster.
    Only the individual dispatches are verified here. Merging them is diagnostic."""
    pieces = []
    start = perf_counter()
    for p in data['plans']:
        d = adaptive.context(dict(data, plans=[p]))
        wanted = {o['id'] for o in p['orders']}
        for _, z in joint_search.seed_solutions(d, 113, perf_counter()+12):
            if set(z['selected']) == wanted:
                pieces.append(z)
                break
        else:
            raise ValueError('独立初排未排满 '+p['unit'])
    return dict(rows=sum([x['rows'] for x in pieces], []),
                briefings=sum([x['briefings'] for x in pieces], []),
                elapsed=round(perf_counter()-start, 3))


def history():
    return {'v81':read(OLD)['primary'],
            'v82':read(SAMPLE/'诊断.json.gz')['choices']['primary']['release']['fixed']['result']}


def fixture(data):
    orders = [dict(o, plan=p['plan']) for p in data['plans'] for o in p['orders']]
    return dict(id='four', title='四机组联合定修', description='J100K · 2 个厂部 · 3 个检修单位',
                plans=[{k:v for k,v in p.items() if k!='orders'} for p in data['plans']],
                workers=data['workers'], rules=data['rules'], orders=orders, variants={},
                source=stamp(data))


def check_joint(data, sol, scope, edges=()):
    d = adaptive.context(dict(data, scope=scope))
    z = joint_search.recheck(d, deepcopy(sol['rows']), deepcopy(sol['briefings']))
    required = {o['id']:o for p in d['plans'] for o in p['orders']}
    require(set(z['selected'])==required.keys() and not z['deferred'], '委托单清单不一致')
    staff = {w['id']:w['company'] for w in data['workers']}
    times = defaultdict(list)
    for r in z['rows']:
        times[r['order'],r['step']].append((r['begin'],r['finish']))
        if scope=='unit':
            for crew in r['crew'].values():
                require(all(staff[w]==required[r['order']]['company'] for w in crew),'单位自排违规借人')
    for edge in edges:
        left = times[edge['from'],edge['end']]
        right = times[edge['to'],edge['start']]
        require(left and right and max(b for a,b in left)<=min(a for a,b in right),'新增搭接未生效')
    require(all(z['resume'][p['plan']]<=p['begin']+p['window'] for p in d['plans']), '超出窗口')
    require(z['timeline']['ok'] and not z['timeline']['warnings'],'人员时间轴不完整')
    return z


def convert(data, sol, key, edges=()):
    """Recompute travel, work and overtime from source, including all locked daily orders."""
    solo = key=='isolated'
    rows, talks = sol['rows'],sol['briefings']
    if solo:
        events = []
        for i,p in enumerate(data['plans']):
            ids = {o['id'] for o in p['orders']}
            part = dict(rows=[r for r in rows if r['order'] in ids],
                        briefings=[m for m in talks if m['plan']==p['plan']])
            z = check_joint(dict(data,plans=[p]),part,'company')
            events.extend(e for e in z['timeline']['events'] if not i or not e.get('locked'))
    else:
        z = check_joint(data,sol,'unit' if key=='unit' else 'company',edges)
        events=z['timeline']['events']
    ev = [dict(worker=e['worker'], order=e['order'], step=e['step'], kind=e['kind'],
               unit=e.get('unit'),plant=e.get('plant'),equipment=e.get('equipment'),
               trade=e.get('trade','') if e['kind']=='work' else '',
               begin=e['begin'],finish=e['finish'],locked=e.get('locked',False),
               overtime=e['overtime_minutes'], tier=e.get('tier'),origin=e.get('from_order')) for e in events]
    require(sum(e['locked'] for e in ev)==len(data.get('events',[])),'日修占用丢失或重复')
    return dict(rows=rows,briefings=talks,events=ev,gaps=[],solverTime=sol.get('elapsed'),
                message=sol.get('message',''), verified=not solo)


def clashes(events, rules):
    """Count unique overlapping non-travel tasks, then insufficient travel between adjacent tasks.
    A route from an isolated unit is obsolete once that employee also works elsewhere."""
    result=[]
    by=defaultdict(list)
    for e in events:
        if e['kind'] not in ('transfer','wait'):
            by[e['worker']].append(e)
    for worker,tasks in sorted(by.items()):
        tasks.sort(key=lambda e:(e['begin'],e['finish']))
        for i,a in enumerate(tasks):
            for b in tasks[i+1:]:
                if b['begin']>=a['finish']:
                    break
                result.append(dict(worker=worker,begin=b['begin'],finish=min(a['finish'],b['finish']),
                                   a=a['order'],b=b['order'],left=a['step'],right=b['step'],reason='重复占用'))
            if i+1<len(tasks) and rules:
                b=tasks[i+1]
                if b['begin']>=a['finish'] and a.get('unit')!=b.get('unit'):
                    need,_=_travel(a,b,rules)
                    gap=b['begin']-a['finish']
                    if need>gap:
                        result.append(dict(worker=worker,begin=b['begin']-need,finish=a['finish'],
                                           a=a['order'],b=b['order'],left=a['step'],right=b['step'],
                                           reason='转场少 '+str(need-gap)+' 分'))
    return sorted(result,key=lambda r:(r['begin'],r['worker']))


def peak(events):
    seen=Counter()
    last={}
    for e in sorted(events,key=lambda r:r['begin']):
        w=e['worker']
        start=max(e['begin'],last.get(w,e['begin']))
        if e['finish']>start:
            seen[start]+=1
            seen[e['finish']]-=1
            last[w]=e['finish']
    n=high=0
    for t in sorted(seen):
        n+=seen[t]
        high=max(high,n)
    return high


def compute(case, variant, name):
    """Never sum headcounts across plans. A hole in a post has no fictitious employee."""
    orders={o['id']:o for o in case['orders']}
    plans={p['plan']:p for p in case['plans']}
    byunit={p['unit']:p['plan'] for p in case['plans']}
    staff={w['id']:w for w in case['workers']}
    gaps=variant['gaps']
    events=variant['events']
    steps={(oid,s['id']):s for oid,o in orders.items() for s in o['steps']}
    minutes=Counter()
    missing=Counter()
    labor=Counter()
    for r in variant['rows']:
        oid=r['order']
        r['plan']=orders[oid]['plan']
        k=(oid,r['step'])
        minutes[k]+=r['finish']-r['begin']
        require(k in steps,'工序未定义')
        p=plans[r['plan']]
        require(p['begin']+p['delivery']<=r['begin']<r['finish']<=p['begin']+p['window']-p['restart'],'工序越窗')
        for tr,count in steps[k]['crew'].items():
            ids=r['crew'].get(tr,[])
            require(len(ids)<=count and len(ids)==len(set(ids)), '工种人数或人员重复')
            for w in ids:
                require(w in staff and (name!='unit' or staff[w]['company']==orders[oid]['company']), '单位范围不符')
                labor[w,oid,k[1],tr,r['begin'],r['finish']]+=1
            if len(ids)<count:
                missing[oid,k[1],tr,r['begin'],r['finish']]+=count-len(ids)
    require(minutes==Counter({k:v['minutes'] for k,v in steps.items()}),'原工序或工时发生变化')
    declared=Counter()
    for g in gaps:
        declared[g['order'],g['step'],g['trade'],g['begin'],g['finish']]+=g['count']
    require(missing==declared,'缺口未如实列出')
    for e in events:
        oid=e['order']
        e['plan']=None if e.get('locked') else orders[oid]['plan'] if oid in orders else e.get('plan') or byunit.get(e.get('unit'))
        require(e.get('locked') or e['plan'] in plans,'占用未关联机组')
        require(e['worker'] in staff and e['finish']>e['begin'] and 0<=e['overtime']<=e['finish']-e['begin'],'人员时段无效')
        e['borrow']=e['kind']=='work' and oid in orders and staff[e['worker']]['company']!=orders[oid]['company']
    actual=Counter((e['worker'],e['order'],e['step'],e['trade'],e['begin'],e['finish'])
                   for e in events if e['kind']=='work' and not e.get('locked'))
    require(labor==actual,'人员时间轴和工序派工不一致')
    conf=clashes(events,case.get('rules') if case['id']=='four' else None)
    if name!='isolated':
        require(not conf,'调整后仍有冲突 '+str(conf[:2]))
        for w in staff:
            end=-1
            for e in sorted((e for e in events if e['worker']==w),key=lambda r:r['begin']):
                require(e['begin']>=end, '施工、交底或转场时间重叠 '+w)
                end=e['finish']
    incident={x.get(k) for x in conf for k in ('a','b')}
    for c in conf:
        for oid in (c['a'],c['b']):
            if oid in orders:
                continue
            for e in events:
                if e['kind']!='work' or e.get('locked') or e['worker']!=c['worker']:
                    continue
                order=orders[e['order']]
                if order.get('briefing') and oid=='交底-'+order['plan']+'-'+order['team']:
                    incident.add(e['order'])
    incident.update(g['order'] for g in gaps)
    if name=='local':
        loans=[e for e in events if e['borrow']]
        require(len({e['worker'] for e in loans})<=2 and all(
            e['plan'] in ('J1','J2') and e['trade']=='焊工' and
            steps[e['order'],e['step']].get('grades',{}).get('焊工',[0])[0]>=3
            for e in loans),'少借调仅允许前两台机组的三级焊工岗位，最多 2 人')
    passed=variant.get('verified',variant.get('feasible',False))
    if name!='isolated' and not gaps:
        require(passed,'班表缺少复核记录')
    variant.update(conflicts=conf,incident=sorted(incident & set(orders)), executable=bool(passed and name!='isolated' and not gaps and not conf))
    def group(pid=None):
        selected={k for k,o in orders.items() if pid is None or o['plan']==pid}
        occ=[e for e in events if e['plan'] and (not pid or e['plan']==pid)]
        work=[e for e in occ if e['kind']=='work']
        people=sorted({e['worker'] for e in work})
        def duration(kind):
            return sum(e['finish']-e['begin'] for e in occ if e['kind']==kind)
        end=max(r['finish'] for r in variant['rows'] if r['order'] in selected)
        borrowed=sorted({e['worker'] for e in work if e['borrow']})
        return dict(people=len(people),ids=people,peak=peak(work),busyPeak=peak(occ),loans=len(borrowed),
                    borrowed=borrowed,work=duration('work'),travel=duration('transfer'),brief=duration('briefing'),
                    overtime=sum(e['overtime'] for e in occ),wait=duration('wait'),count=len(selected),
                    holes=sum(g['count'] for g in gaps if g['order'] in selected),affected=len(incident & selected),
                    finish=end+plans[pid]['restart'] if pid else None)
    per={k:group(k) for k in plans}
    allstats=group()
    assigned=[set(v['ids']) for v in per.values()]
    allstats.update(stop=sum(per[k]['finish']-p['begin'] for k,p in plans.items()),
                    finish=max(v['finish'] for v in per.values()),cross=sum(sum(w in s for s in assigned)>1 for w in staff))
    allstats['span']=allstats['finish']-min(p['begin'] for p in plans.values())
    variant.update(metrics=allstats,byPlan=per)
    return variant


def finish_case(c):
    for k,x in c['variants'].items():
        compute(c,x,k)
    return c
