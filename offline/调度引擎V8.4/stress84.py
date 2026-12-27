"""Test the inherited multi-plan path on large lists. Run in isolated one-core workers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse, os, json, csv, sys, subprocess, gzip, time
from hashlib import sha256

HERE = Path(__file__).resolve().parent
OUT = HERE / "evidence/regression/压力"
TMP = HERE / "outputs/regression"
DATA = HERE.parent / "调度引擎V7/results/shared_scale"


def evaluate(n, scope, seconds, cpu):
    sys.path.insert(0, str(HERE.parent / "调度引擎V8.1"))
    import v81base
    import bench
    bench.bind(cpu)
    import adaptive

    filename = f"{n}-{scope}"
    datafile = DATA / f"{n}.input.json.gz"
    raw = datafile.read_bytes()
    data = json.loads(gzip.decompress(raw))
    plans = data["plans"]
    original = adaptive.fingerprint(data)
    ids = sorted(o["id"] for p in plans for o in p["orders"])
    if len(ids) != n or len(set(ids)) != n or len(plans)!=4:
        raise ValueError("test input mismatch")
    summary = {"case":n,"scope":scope,"plans":len(plans),"workers":len(data["workers"]),
               "steps":sum(len(o["steps"]) for p in plans for o in p["orders"]),
               "seed":113, "budget":seconds, "cpu":cpu,
               "input":original, "sha256":sha256(raw).hexdigest(), "engine":"V8.1/adaptive.solve",
               "fixed":True}
    def progress(event, rows, briefings):
        print(filename, {k:v for k,v in event.items() if k!='checksum'},flush=True)
    result = adaptive.solve(data,seconds=seconds,seed=113,scope=scope,objective="time",
                            fixed=True,keep_memory=False,progress=progress)
    if original != adaptive.fingerprint(data) or raw != datafile.read_bytes():
        raise ValueError("original mutated")
    summary.update(status=result["status"], elapsed=round(result["elapsed"],3),
                   first=result.get("first_at"), route=result.get("decision",{}).get("route"),
                   reason=result.get('reason',''),verified=False)
    if result["status"]=="feasible":
        primary=result["primary"]
        z=adaptive.score(adaptive.context(data),primary["rows"],primary["briefings"],"time",scope)
        if (not result["business_verified"] or sorted(z["selected"])!=ids or z["deferred"]
                or not z["hours_checked"] or any(z["resume"][p["plan"]]>p["begin"]+p["window"] for p in plans)):
            raise ValueError("复验不通过")
        summary.update(verified=True,**{k:z[k] for k in ("count","people","transfer","overtime","finish","resume")})
        witness=dict(rows=primary["rows"],briefings=primary["briefings"])
        payload=gzip.compress(json.dumps(witness,ensure_ascii=False,separators=(',',':')).encode(),mtime=0)
        (OUT/(filename+".json.gz")).write_bytes(payload)
        summary["witness_sha256"]=sha256(payload).hexdigest()
    print(filename,summary,flush=True)
    (OUT/(filename+".json")).write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")


def all_runs(seconds):
    TMP.mkdir(parents=True,exist_ok=True)
    OUT.mkdir(parents=True,exist_ok=True)
    def task(n,scope,cpu):
        cmd=[sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),"--case",str(n),"--scope",scope,
             "--cpu",str(cpu),"--seconds",str(seconds)]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
                   TMP=str(TMP), TEMP=str(TMP), TMPDIR=str(TMP))
        for key in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS']:
            env[key] = '1'
        name=f"{n}-{scope}"
        with (TMP/f"{name}.log").open('w',encoding="utf8") as f:
            subprocess.run(cmd,env=env,cwd=HERE,stdout=f,stderr=subprocess.STDOUT,check=True)
        return json.loads((OUT/f"{name}.json").read_bytes())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=[pool.submit(task,n,s,cpu) for n,s,cpu in [
            (500,'unit',4),(500,'company',6),(1000,'unit',8),(1000,'company',10)]]
        data=[x.result() for x in results]
    with (OUT/'固定清单联合压力复验.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow('单量 范围 机组 名册 工序 预算秒 耗时秒 首解秒 结果 复核 完成单量 施工人数 停机台分钟 转场人分 含日修加班人分 说明'.split())
        for z in data:
            w.writerow([z['case'],{'unit':'单位','company':'公司'}[z['scope']],z['plans'],z['workers'],z['steps'],
                        seconds,z['elapsed'],z['first'],z['status'],z['verified'],z.get('count'),z.get('people'),
                        z.get('finish'),z.get('transfer'),z.get('overtime'),z['reason']])
    print('完成压力复验',[(z['case'],z['scope'],z['status']) for z in data])



def supplement(n=1000,cpu=8,limit=300):
    """Try a dependency-first construction. Never overwrite cold-start results."""
    sys.path.insert(0,str(HERE.parent / '调度引擎V8.1'))
    import v81base,bench
    bench.bind(cpu)
    import adaptive
    from planner.dispatch import dispatch
    started=time.perf_counter()
    raw=(DATA / f"{n}.input.json.gz").read_bytes()
    data=json.loads(gzip.decompress(raw))
    orders={o['id']:o for p in data['plans'] for o in p['orders']}
    def high(o):
        return max((g[0] for s in o['steps'] for g in s.get('grades',{}).values()),default=0)
    def closure(targets):
        marked=set(targets)
        q=list(marked)
        while q:
            for k in orders[q.pop()].get('requires',[]):
                if k['order'] not in marked:
                    q.append(k['order'])
                    marked.add(k['order'])
        return marked
    important=closure(k for k,o in orders.items() if high(o)>0 and o.get('requires'))
    highset=closure(k for k,o in orders.items() if high(o)>0)
    pre=closure(k for k,o in orders.items() if o.get('requires'))
    summary=dict(case=n,scope="unit",engine="V7 dependency-first, V8.1 replay",
                 seed=None,budget=limit,cpu=cpu,input=adaptive.fingerprint(data),sha256=sha256(raw).hexdigest(),
                 status="unknown",verified=False,attempts=[])
    for priority in ('critical','grade','chain','original_and_grade','plain'):
        if time.perf_counter()-started>=limit-1:break
        case=adaptive.context(data)
        case['briefing_strategy']='release'
        def rank(o):
            key=o['id']
            return {'critical':(key not in important,key not in highset,not o.get('briefing')),
                    'grade':(key not in highset, not o.get('briefing')),
                    'chain':(key not in important,key not in pre,not high(o)),
                    'original_and_grade':(key not in important,not high(o)),
                    'plain':(key not in important,)}[priority]
        for p in case['plans']:
            p['orders'].sort(key=rank)
            for o in p['orders']:o['priority']='P0'
        res=dispatch(case,'unit',deadline=started+limit)
        summary['attempts'].append(dict(strategy=priority,status=res['status'],at=time.perf_counter()-started))
        print(summary['attempts'][-1],flush=True)
        if not res.get('verified') or res['status']!='feasible':continue
        z=adaptive.score(adaptive.context(data),res['rows'],res['briefings'],'time','unit')
        if (not z['hours_checked'] or sorted(z['selected'])!=sorted(orders) or z['deferred']
                or any(z["resume"][p["plan"]]>p["begin"]+p["window"] for p in data['plans'])):
            raise ValueError("复验不通过")
        summary.update(status='feasible',verified=True,**{k:z[k] for k in ('count','people','transfer','overtime','finish','resume')})
        witness=dict(rows=res["rows"],briefings=res["briefings"])
        payload=gzip.compress(json.dumps(witness,ensure_ascii=False,separators=(',',':')).encode(),mtime=0)
        (OUT/f"{n}-unit-extra.json.gz").write_bytes(payload)
        summary["witness_sha256"]=sha256(payload).hexdigest()
        break
    summary.update(elapsed=round(time.perf_counter()-started,3))
    print(summary,flush=True)
    (OUT/f"{n}-unit-extra.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')


def held_skill(data):
    """Find the thinnest high-grade pool needed by both overlapping plans."""
    from collections import Counter
    first, following = sorted(data['plans'], key=lambda p:p['begin'])[:2]
    if first['begin']+first['window'] <= following['begin']:
        raise ValueError("本策略针对重叠的前两次停机")
    def demand(p):
        needs=Counter()
        for order in p['orders']:
            if not order.get('briefing'):
                continue
            for step in order['steps']:
                for trade, (grade, amount) in step.get('grades',{}).items():
                    needs[order['company'],trade,grade]+=amount*step['minutes']
        return needs
    a,b=demand(first),demand(following)
    options=[]
    for company,trade,grade in sorted(a.keys() & b.keys()):
        qualified=[w for w in data['workers'] if w['company']==company and
                   not w.get('reserve') and w['trades'].get(trade,0)>=grade]
        fresh={w['id'] for w in qualified if w['normal'][0][0]==following['begin']}
        if fresh and len(qualified)>len(fresh):
            options.append((len(qualified),company,trade,grade,fresh))
    count,company,trade,grade,fresh=min(options)
    return dict(plan=first['plan'],next=following['plan'],company=company,trade=trade,
                grade=grade,count=count,held=sorted(fresh))


def repair(n=1000,cpu=8,limit=300):
    """A separate diagnostic, never mixed into the cold-start comparison."""
    sys.path.insert(0,str(HERE.parent / '调度引擎V8.1'))
    import v81base,bench
    bench.bind(cpu)
    import adaptive
    from planner.dispatch import Builder
    started=time.perf_counter()
    raw=(DATA / f"{n}.input.json.gz").read_bytes()
    data=json.loads(gzip.decompress(raw))
    order_unit={o['id']:o['company'] for p in data['plans'] for o in p['orders']}
    worker_unit={w['id']:w['company'] for w in data['workers']}
    candidate=held_skill(data)
    print('candidate',candidate,flush=True)
    class Protected(Builder):
        def __init__(self,source,scope,hold):
            super().__init__(source,scope,deadline=started+limit)
            self.hold=hold
            self.thin={trade:[w for w in ids if w not in candidate['held']]
                       for trade,ids in self.by_trade.items()}
            self.blocked=None

        def _try_step(self,key,ready):
            old=self.by_trade
            if self.hold and self.plans[key[0]]['plan']==candidate['plan']:
                self.by_trade=self.thin
            try:
                ok=super()._try_step(key,ready)
                if not ok:
                    self.blocked=dict(order=key[0],step=key[1],release=ready)
                return ok
            finally:
                self.by_trade=old

    info=dict(case=n,scope="unit",engine="V7 Builder + tier reservation, V8.1 replay",
              budget=limit,cpu=cpu,input=adaptive.fingerprint(data),sha256=sha256(raw).hexdigest(),
              reservation=candidate,status="unknown",verified=False,attempts=[])
    for hold in (False,True):
        case=adaptive.context(data)
        case['briefing_strategy']='release'
        def rank(o):
            grade=max((s.get("grades",{}).get(candidate['trade'],[0,0])[0] for s in o['steps']),default=0)
            return -grade,int(not o.get('briefing'))
        for p in case['plans']:
            for o in p['orders']:o['priority']='P0'
            p['orders'].sort(key=rank)
        t=time.perf_counter()
        draft=Protected(case,'unit',hold)
        proposed=draft.run()
        reserved={w for r in draft.rows if draft.plans[r['order']]['plan']==candidate['plan']
                  for ids in r['crew'].values() for w in ids if w in candidate['held']}
        attendance={w for (p,team),talk in draft.briefings.items() if p==candidate['next']
                    for w in talk['workers'] if w in candidate['held']}
        brief=dict(hold=hold,construction=round(time.perf_counter()-t,3),assigned_to_first=sorted(reserved),
                   attended_next=sorted(attendance),blocked=draft.blocked)
        print(brief,flush=True)
        info['attempts'].append(brief)
        if not proposed:
            continue
        rows,talks,picked=proposed
        z=adaptive.score(adaptive.context(data),rows,talks,'time','unit')
        people={w for r in rows for ws in r['crew'].values() for w in ws}
        borrowed={w for r in rows for ws in r['crew'].values() for w in ws if worker_unit[w]!=order_unit[r['order']]}
        if (not z['hours_checked'] or sorted(z['selected'])!=sorted(order_unit) or z['deferred'] or borrowed
                or len(people)!=z['people'] or adaptive.fingerprint(data)!=info['input']
                or any(z["resume"][p["plan"]]>p["begin"]+p["window"] for p in data['plans'])):
            raise ValueError("补充试算复核不通过")
        info.update(status='feasible',verified=True,borrowed=0,**{k:z[k] for k in ('count','people','transfer','overtime','finish','resume')})
        witness=dict(rows=rows,briefings=talks)
        payload=gzip.compress(json.dumps(witness,ensure_ascii=False,separators=(',',':')).encode(),mtime=0)
        (OUT/f"{n}-unit-repair.json.gz").write_bytes(payload)
        info["witness_sha256"]=sha256(payload).hexdigest()
        break
    info['elapsed']=round(time.perf_counter()-started,3)
    print(info,flush=True)
    (OUT/f"{n}-unit-repair.json").write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8')


def verify_results():
    """Replay each delivered witness from unmodified input, including booked daily work."""
    sys.path.insert(0, str(HERE.parent / '调度引擎V8.1'))
    import v81base
    import adaptive
    from planner.dispatch import validate_dispatch
    lines=[]
    for n,scope,kind in [(500,'unit',''),(500,'company',''),(1000,'unit',''),
                          (1000,'company',''),(1000,'unit','-extra'),(1000,'unit','-repair')]:
        name=f'{n}-{scope}{kind}'
        meta=OUT/f'{name}.json'
        if kind and not meta.exists():
            continue
        result=json.loads(meta.read_bytes())
        raw=(DATA/f'{n}.input.json.gz').read_bytes()
        data=json.loads(gzip.decompress(raw))
        if result['input']!=adaptive.fingerprint(data) or result['sha256']!=sha256(raw).hexdigest():
            raise ValueError('输入不符 '+name)
        if result['status']=='unknown':
            if result['verified'] or 'count' in result or 'people' in result or (OUT/f'{name}.json.gz').exists():
                raise ValueError('未确认状态不可有班表指标 '+name)
            continue
        packed=(OUT/f'{name}.json.gz').read_bytes()
        if sha256(packed).hexdigest()!=result['witness_sha256']:
            raise ValueError('班表不符 '+name)
        witness=json.loads(gzip.decompress(packed))
        rows,meetings=witness['rows'],witness['briefings']
        d=adaptive.context(data)
        z=adaptive.score(d,rows,meetings,"time",scope)
        ids={o['id']:o['company'] for p in data['plans'] for o in p['orders']}
        workers={w['id']:w['company'] for w in data['workers']}
        posts=[(r['order'],w) for r in rows for names in r['crew'].values() for w in names]
        loans={w for o,w in posts if workers[w]!=ids[o]}
        headcount=len({w for o,w in posts})
        if (result['status']!='feasible' or not result['verified'] or not z['hours_checked']
              or sorted(ids)!=sorted(z['selected']) or len(ids)!=n or z['deferred']
              or (scope=='unit' and loans) or z['people']!=headcount
              or any(z[k]!=result[k] for k in ('count','people','transfer','overtime','finish','resume'))
              or any(z['resume'][p['plan']]>p['begin']+p['window'] for p in data['plans'])):
            raise ValueError('清单、范围、停机时间或统计复核失败 '+name)
        check=validate_dispatch(d,rows,meetings,scope)
        timeline=check['timeline']
        daily={e['order']for e in data['events'] if e['category']=='日修'}
        duplicate=lambda e:e['order'] in daily and e['kind']=='work'
        daily_ot=sum(e['overtime_minutes'] for e in timeline['events'] if duplicate(e))
        work=sum(e['minutes'] for e in timeline['events'] if e['kind']=='work' and not duplicate(e))
        events=sorted((t,change) for r in rows for crew in r['crew'].values() for _ in crew
                      for t,change in ((r['begin'],1),(r['finish'],-1)))
        running=peak=0
        for t,delta in events:
            running+=delta
            peak=max(peak,running)
        if not timeline['ok'] or not check['ok'] or timeline['totals']['overtime']!=z['overtime']:
            raise ValueError('时间复算失败 '+name)
        line=[name,n,headcount,peak,len(loans),work,z['finish'],z['transfer'],z['overtime'],daily_ot,z['overtime']-daily_ot]
        lines.append(line)
        print('PASS',line,flush=True)
    with (OUT/'班表逐人复核.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow('见证 完成单量 施工去重人数 施工峰值 跨单位借调去重人数 直接施工人分 停机台分钟 转场人分 全部加班人分 日修施工加班人分 定修相关加班人分'.split())
        w.writerows(lines)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument('--case',type=int,choices=(500,1000))
    p.add_argument('--cpu',type=int)
    p.add_argument('--scope',choices=('unit','company'))
    p.add_argument('--seconds',type=int,default=300)
    p.add_argument('--supplement',action='store_true')
    p.add_argument('--repair',action='store_true')
    p.add_argument('--verify',action='store_true')
    args=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    if args.verify:
        verify_results()
    elif args.repair:
        repair(limit=args.seconds)
    elif args.supplement:
        supplement(limit=args.seconds)
    elif args.case:
        evaluate(args.case,args.scope,args.seconds,args.cpu)
    else:
        all_runs(args.seconds)
