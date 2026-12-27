"""Q99 local, bounded, verified schedule memory. Fixed lists only; never writes operational data."""
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json, math, re, sqlite3, time
from bridge87 import HOME,engine86 as engine,v

ROOT=HOME/'outputs'/'记忆'
VERSION='V87-1'
MAX_ITEMS=32
MAX_BYTES=16*1024*1024


def _stored(namespace, write=False):
    root=ROOT
    if root.is_symlink() or (hasattr(root,'is_junction') and root.is_junction()):
        raise ValueError('拒绝重定向缓存目录')
    if write:
        root.mkdir(exist_ok=True,parents=True)
    path=root/('history-'+namespace+'.sqlite3')
    if path.is_symlink() or path.resolve().parent!=root.resolve():
        raise ValueError('缓存路径非法')
    if not write and not path.exists():
        return None
    con=sqlite3.connect(path,timeout=0.3)
    try:
        con.execute('PRAGMA trusted_schema=OFF')
        if write:
            con.execute('CREATE TABLE IF NOT EXISTS schedules (id TEXT PRIMARY KEY, family TEXT NOT NULL, saved INTEGER NOT NULL, body TEXT NOT NULL, stamp TEXT NOT NULL)')
        else:
            con.execute('PRAGMA query_only=ON')
        return con
    except Exception:
        con.close()
        raise


def _load(ns,key,family,event,source):
    con=_stored(ns)
    if con is None:
        return [],None
    with closing(con):
        rows=con.execute('SELECT id,body,stamp,saved FROM schedules WHERE family=? AND length(cast(body as blob))<=? ORDER BY id=? DESC,saved DESC LIMIT 4',
                         (family,MAX_BYTES,key)).fetchall()
    good=[]
    rejected=None
    for ident,payload,stamp,saved in rows:
        try:
            body=json.loads(payload)
            if (v.stamp(body)!=stamp or body['id']!=ident or body['family']!=family or body['version']!=VERSION
                or not isinstance(body.get('source'),str) or not re.fullmatch(r'[a-f0-9]{64}',body['source'])
                or (ident==key and body['source']!=source)
                or not all(isinstance(body.get(k),dict) for k in ('map','row','quality'))
                or type(body['row'].get('rows'))!=list or type(body['row'].get('briefings'))!=list):
                raise ValueError
            good.append((body,(stamp,saved)))
        except (ValueError,TypeError,KeyError,RecursionError):
            event['rejections'].append('缓存记录损坏')
            if ident==key:
                rejected=(stamp,saved)
    return good,rejected


def _rank(m):
    return (m['stop'],m['finish'],m['loans'],m['overtime']+m['travel']+30*m['people'],m['people'])


def _save(namespace,item,rejected=None):
    text=json.dumps(item,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    if len(text.encode())>MAX_BYTES:
        return '超过单条容量'
    with closing(_stored(namespace,True)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        previous=c.execute('SELECT body,stamp,saved FROM schedules WHERE id=? AND length(cast(body as blob))<=?',(item['id'],MAX_BYTES)).fetchone()
        # Only bypass quality comparison for the exact rejected revision. A simultaneous
        # writer may have supplied a newer, better solution while this solve ran.
        repair=bool(previous and previous[1:]==rejected)
        if previous and not repair:
            try:
                old=json.loads(previous[0])
                if (isinstance(old,dict) and v.stamp(old)==previous[1]
                        and all(old.get(k)==item[k] for k in ('id','family','source','version'))
                        and _rank(old['quality'])<=_rank(item['quality'])):
                    return '保留已有优解'
            except (ValueError,TypeError,KeyError,RecursionError):
                pass
        c.execute('INSERT OR REPLACE INTO schedules VALUES (?,?,?,?,?)',
                  (item['id'],item['family'],time.time_ns(),text,v.stamp(item)))
        c.execute('DELETE FROM schedules WHERE id NOT IN (SELECT id FROM schedules ORDER BY saved DESC LIMIT ?)',(MAX_ITEMS,))
    return '替换失效记录' if repair else '写入'


def _index(case):
    """Map plant/unit and the actual standard project, not order numbers or personal contact data."""
    axis={p['plan']:(v.stamp([p['plant'],p['unit']]),p['begin']) for p in case['plans']}
    ids={o['id']:v.stamp([axis[p['plan']][0],o['standard'],o['equipment']])
         for p in case['plans'] for o in p['orders']}
    plans={p['plan']:dict(site=axis[p['plan']][0],begin=p['begin']) for p in case['plans']}
    orders={}
    for p in case['plans']:
        for o in p['orders']:
            links=[dict(r,order=ids.get(r['order'])) for r in o.get('requires',[])]
            info={k:t for k,t in o.items() if k not in ('id','requires')}
            orders[o['id']]=dict(project=ids[o['id']],shape=v.stamp([info,links]),plan=p['plan'])
    occupied=defaultdict(list)
    for e in case.get('events',[]):
        occupied[e['worker']].append(e)
    workers={w['id']:v.stamp([w,occupied[w['id']]]) for w in case['workers']}
    return dict(plans=plans,orders=orders,workers=workers)


def _align(case,old,fresh):
    """Move relative times to the new outage. All dependencies and travel are rechecked afterwards."""
    source=old['map']
    unique=lambda pairs:len(pairs)==len(set(pairs))
    for ix in (fresh,source):
        if not unique([p['site'] for p in ix['plans'].values()]) or not unique([o['project'] for o in ix['orders'].values()]):
            raise ValueError('重复机组或项目，跳过近似复用')
    plans={p['site']:key for key,p in fresh['plans'].items()}
    projects={o['project']:key for key,o in fresh['orders'].items()}
    dirty={w for w,stamp in source['workers'].items() if fresh['workers'].get(w)!=stamp}
    def move(row,pid):
        p=source['plans'][pid]
        new=plans[p['site']]
        delta=fresh['plans'][new]['begin']-p['begin']
        return new,dict(row,begin=row['begin']+delta,finish=row['finish']+delta)
    changed=set()
    moved=[]
    for row in old['row']['rows']:
        src=source['orders'][row['order']]
        oid=projects.get(src['project'])
        if not oid:
            continue
        if (src['shape']!=fresh['orders'][oid]['shape'] or any(w in dirty for crew in row['crew'].values() for w in crew)):
            changed.add(oid)
        _,r=move(row,src['plan'])
        moved.append(dict(r,order=oid))
    talks=[]
    for b in old['row']['briefings']:
        new,r=move(b,b['plan'])
        talks.append(dict(r,plan=new))
    changed.update(fresh['orders'].keys()-{r['order'] for r in moved})
    # Changing a predecessor can invalidate the entire downstream chain.
    dependents=defaultdict(set)
    for p in case['plans']:
        for o in p['orders']:
            for link in o.get('requires',[]):
                dependents[link['order']].add(o['id'])
    pending=list(changed)
    while pending:
        more=dependents[pending.pop()]-changed
        changed.update(more)
        pending.extend(more)
    stable=[r for r in moved if r['order'] not in changed]
    return dict(rows=moved,briefings=talks),stable,sorted(changed)


def _substitutions(case,item,index,trial):
    """Change one existing worker only. Full audit, not this filter, validates every trial."""
    used={w for r in trial['rows'] for ids in r['crew'].values() for w in ids}
    dirty={w for w in used if item['map']['workers'].get(w)!=index['workers'].get(w)}
    if len(dirty)!=1:
        return
    original=next(iter(dirty))
    workers={x['id']:x for x in case['workers']}
    company=workers.get(original,{}).get('company')
    needs={k for r in trial['rows'] for k,ids in r['crew'].items() if original in ids}
    steps=[r for r in trial['rows'] if any(original in ids for ids in r['crew'].values())]
    talks=[r for r in trial['briefings'] if original in r['workers']]
    def available(w):
        if w['id'] in used or not w.get('dispatchable',True) or w.get('reserve') or w.get('simulated'):
            return False
        if not needs<=w['trades'].keys():
            return False
        if 'shifts' in w or 'roster86' in w:
            return True
        return all(any(a<=r['begin'] and r['finish']<=b for a,b in w.get('normal',[])+w.get('overtime',[]))
                   for r in steps+talks)
    busy={x['worker'] for x in case.get('events',[])}
    people=sorted((w for w in workers.values() if available(w)),
                  key=lambda x:(x['company']!=company,x['id'] in busy,x['id']))
    for candidate in people[:4]:
        replacement=candidate['id']
        def swap(ids):
            return [replacement if w==original else w for w in ids]
        new=deepcopy(trial)
        for r in new['rows']:
            r['crew']={k:swap(ids) for k,ids in r['crew'].items()}
        for r in new['briefings']:
            r['workers']=swap(r['workers'])
        yield new,original,replacement


def _guard(case):
    branches=[case,*case['plans']]
    branches.extend(o for p in case['plans'] for o in p['orders'])
    branches.extend(s for p in case['plans'] for o in p['orders'] for s in o['steps'])
    return any(x.get('stage') in ('issued','executing') or
               any(x.get(k) for k in ('published_rows','locks','actual_rows','actual_briefings','published_briefings',
                                     'issued','locked','lock_workers','lock_time','lock_order','lock_scope','scanned',
                                     'started','completed','executed')) or x.get('now') is not None for x in branches)


def run(case,request=None):
    """Return verified V8.6-compatible options. Refuse schedule reuse in execution or after issue."""
    options=dict(request or {})
    ns=options.pop('namespace','local')
    learn=options.pop('learn',True)
    use=options.pop('use_memory',True)
    refine=options.pop('refine',False)
    seconds=options.pop('seconds',60)
    seed=options.pop('seed',113)
    cap=options.pop('cap',None)
    edges=options.pop('edges',[])
    if (options or not isinstance(ns,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,48}',ns)
            or type(seed)!=int or any(type(x)!=bool for x in (learn,use,refine))
            or type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0
            or cap is not None and (type(cap)!=int or cap<0)):
        raise ValueError('参数错误，须提供合法命名、预算、种子、上限及布尔开关')
    start=time.perf_counter()
    elapsed=lambda:time.perf_counter()-start
    limit=min(cap,len(case['workers'])) if cap is not None else len(case['workers'])
    stamp=v.stamp(case)
    info=dict(route='重算',rejections=[],storage='未写入',reused=0,changed=[],total_orders=sum(len(p['orders']) for p in case['plans']))
    meta=dict(source=stamp,version='8.6',memory_version='8.7',memory=info,options=[],choices={},first=None,
              budget=seconds,limit=limit,seed=seed,edges=list(edges),fixed=True,status='unknown',route='记忆核验')
    if _guard(case) or engine._executing(case):
        info.update(route='转现场核实')
        meta.update(status='review',elapsed=round(elapsed(),5))
        return meta
    key=v.stamp([VERSION,stamp,cap,edges])
    family=v.stamp([VERSION,sorted((p['plant'],p['unit']) for p in case['plans'])])
    index=_index(case)
    candidates=[]
    rejected=None
    if use:
        try:
            candidates,rejected=_load(ns,key,family,info,stamp)
        except (OSError,sqlite3.Error,ValueError):
            info['rejections'].append('记忆库不可读')
    info['lookup_seconds']=round(elapsed(),5)
    pins=[]
    patch=None
    cache=None
    first=None
    issues=(ValueError,TypeError,KeyError,IndexError,AttributeError,AssertionError)
    def verify(row):
        m,_,completed=engine.audit(case,row['rows'],row['briefings'],limit,edges)
        return dict(rows=row['rows'],briefings=row['briefings'],m=m,prepared=completed,cap=limit)
    for item,revision in candidates:
        if elapsed()>=seconds*.45:
            break
        try:
            exact=item['id']==key
            if exact:
                trial=item['row']
                stable=trial['rows']
                changed=[]
            else:
                trial,stable,changed=_align(case,item,index)
                if len(stable)>len(pins):
                    pins=stable
                    patch=item,trial
                    info['changed']=changed
            checked=verify(trial)
            if exact and any(item['quality'].get(k)!=checked['m'][k] for k in ('stop','finish','loans','overtime','travel','people')):
                rejected=revision
                info['rejections'].append('忽略失效历史评分，使用复核指标')
            cache=checked
            first=elapsed()
            info.update(route='精确复用' if exact else '整表重验',reused=len({r['order'] for r in stable}),
                        changed=changed,matched=item['source'])
            break
        except issues as exc:
            if exact:
                rejected=revision
            info['rejections'].append('历史无效 '+str(exc)[:120])
    if cache is None and patch and len(pins)>1000:
        try:
            for candidate,old,new in _substitutions(case,patch[0],index,patch[1]):
                if elapsed()>=seconds*.45:
                    break
                try:
                    cache=verify(candidate)
                    first=elapsed()
                    info.update(route='原时刻局部替换',reused=len({r['order'] for r in pins}),
                                matched=patch[0]['source'],swapped=[old,new])
                    break
                except issues as exc:
                    info['rejections'].append('替换未通过 '+str(exc)[:90])
        except issues as exc:
            info['rejections'].append('替换不可用 '+str(exc)[:90])
    if cache is None and pins and len(pins)<=1000 and seconds-elapsed()>.10:
        local=deepcopy(case)
        local['published_rows']=[dict(r,lock_time=True,lock_workers=True) for r in pins]
        try:
            repair=engine.solve(local,seconds=(seconds-elapsed())*.42,mode='shift',seed=seed,cap=cap,edges=edges)
            if repair['options']:
                cache=verify(next(t for t in repair['options'] if t['id']==repair['choices']['fast']))
                first=elapsed()
                info.update(route='局部修复',reused=len({r['order'] for r in pins}))
            else:
                info['rejections'].append('局部修复失败')
        except issues as exc:
            info['rejections'].append('局部修复拒绝 '+str(exc)[:120])
    if not cache or refine:
        offset=elapsed()
        if seconds>offset:
            ans=engine.solve(case,seconds=seconds-offset,seed=seed,cap=cap,edges=edges)
            if ans['options']:
                proposed=next(t for t in ans['options'] if t['id']==ans['choices']['fast'])
                checked=verify(proposed)
                if not cache or _rank(checked['m'])<_rank(cache['m']):
                    if cache:
                        info.update(route='重算改进',reused=0)
                    cache=checked
                info.update(search_options=len(ans['options']),search_elapsed=ans['elapsed'])
                if first is None:
                    first=offset+ans['first']
            elif not cache and ans['status']=='review':
                meta.update(status='review',issues=ans.get('issues',[]))
    if cache and first<=seconds:
        cache.update(id='H01',phase=info['route'],at=round(first,5))
        meta.update(options=[cache],status='feasible',first=round(first,5),choices={'fast':'H01'})
        if learn:
            item=dict(version=VERSION,id=key,source=stamp,family=family,map=index,
                      row=dict(rows=cache['rows'],briefings=cache['briefings']),
                      quality={k:cache['m'][k] for k in ('stop','finish','loans','overtime','travel','people')})
            try:
                info['storage']=_save(ns,item,rejected)
            except (OSError,sqlite3.Error,ValueError):
                info['storage']='写入失败，已保留核验结果'
    meta['elapsed']=round(elapsed(),5)
    return meta

def benchmark(cpu=6,seconds=60,repeats=2):
    import bench,csv,tempfile,samples86
    bench.bind(cpu)
    evidence=HOME/'evidence/记忆'
    evidence.mkdir(parents=True,exist_ok=True)
    records=[]
    columns=['场景','组','调用','输入指纹','逻辑核','预算秒','种子','状态','路径','首解秒','含复核读写总秒','工序方案数','人数','借调','台分','最晚复机分钟','转场人分','加班人分','施工人分','派工指纹','保留委托','首解倍数','返回倍数','说明']
    global ROOT
    previous=ROOT
    try:
        with tempfile.TemporaryDirectory(dir=evidence) as temp:
            ROOT=Path(temp)
            for name in ('500','1000','七天年修'):
                d=engine.base.sample(int(name)) if name.isdigit() else samples86.large()
                for turn in range(repeats):
                    pair=[]
                    for label in (['冷','热'] if turn==0 else ['热','冷']):
                        ns='mem'+str(turn)
                        if label=='热' and turn and not pair:
                            # Read previous round's committed witness, not an unrecorded priming run.
                            ns='mem'+str(turn-1)
                        r=run(d,dict(namespace=ns,seconds=seconds,use_memory=label=='热',seed=113))
                        m=r['options'][0]['m'] if r['options'] else {}
                        sig=v.stamp([(x['rows'],x['briefings']) for x in r['options']])
                        q=r['memory']
                        fields=['people','loans','stop','finish','travel','overtime','work']
                        row=[name,turn+1,label,r['source'],cpu,seconds,113,r['status'],q['route'],r['first'],r['elapsed'],
                             q.get('search_options',len(r['options'])),*[m.get(k) for k in fields],sig,q['reused'],'','',' / '.join(q['rejections'])]
                        pair.append(row)
                        v.save(evidence/f'{name}-{turn+1}-{label}.json.gz',r)
                        print(name,turn+1,label,r['first'],r['elapsed'],q['route'],m.get('people'),m.get('loans'),flush=True)
                    cold=next(x for x in pair if x[2]=='冷')
                    hot=next(x for x in pair if x[2]=='热')
                    if cold[9] and hot[9]:
                        hot[21]=round(cold[9]/hot[9],2)
                        hot[22]=round(cold[10]/hot[10],2)
                    records.extend(pair)
                    with (evidence/'冷热实测.csv').open('w',encoding='utf-8-sig',newline='') as f:
                        writer=csv.writer(f,lineterminator='\n')
                        writer.writerow(columns)
                        writer.writerows(records)
    finally:
        ROOT=previous


def changed_benchmark(cpu=6,seconds=30):
    """Targeted stress examples. First borrowed-free baseline, then one person is absent."""
    import bench,csv,tempfile
    bench.bind(cpu)
    evidence=HOME/'evidence/记忆'
    records=[]
    columns=['委托','临时停用','调用','变更后输入','核','预算秒','种子','状态','路径','首解秒','含复核读写总秒','人数','借调','台分','最晚复机','转场人分','加班人分','施工人分','保留委托','替代工号','说明']
    global ROOT
    previous=ROOT
    try:
        with tempfile.TemporaryDirectory(dir=evidence) as temp:
            ROOT=Path(temp)
            for size,absent in [(500,'W002'),(500,'W008'),(1000,'W001')]:
                ns='m'+str(size)+absent
                d=engine.base.sample(size)
                observed=v.read(evidence/f'{size}-1-冷.json.gz')
                v.require(observed['source']==v.stamp(d),'底表签名')
                row=observed['options'][0]
                metrics=engine.audit(d,row['rows'],row['briefings'],0)[0]
                v.require(any(absent in ids for x in row['rows'] for ids in x['crew'].values()),'缺席者未施工')
                key=v.stamp([VERSION,observed['source'],0,[]])
                family=v.stamp([VERSION,sorted((p['plant'],p['unit']) for p in d['plans'])])
                _save(ns,dict(version=VERSION,id=key,source=observed['source'],family=family,map=_index(d),
                     row=dict(rows=row['rows'],briefings=row['briefings']),
                     quality={k:metrics[k] for k in ('stop','finish','loans','overtime','travel','people')}))
                next(w for w in d['workers'] if w['id']==absent)['dispatchable']=False
                for label in ['热','冷']:
                    r=run(d,dict(namespace=ns,seconds=seconds,use_memory=label=='热',learn=False,cap=0,seed=113))
                    x=r['memory']
                    m={}
                    if r['options']:
                        opt=r['options'][0]
                        m=engine.audit(d,opt['rows'],opt['briefings'],0)[0]
                        v.require(m==opt['m'] and all(absent not in g for y in opt['rows'] for g in y['crew'].values()),'受限人员或复核失败')
                    record=[size,absent,label,r['source'],cpu,seconds,113,r['status'],x['route'],r['first'],r['elapsed'],
                        *[m.get(k) for k in ['people','loans','stop','finish','travel','overtime','work']],x['reused'],
                        x.get('swapped',['',''])[1],' / '.join(x['rejections'])]
                    records.append(record)
                    print(size,absent,label,r['status'],x['route'],r['elapsed'],m.get('people'),flush=True)
                    v.save(evidence/f'{size}-{absent}-{label}.json.gz',r)
                    with (evidence/'变更对照.csv').open('w',encoding='utf-8-sig',newline='') as f:
                        writer=csv.writer(f,lineterminator='\n')
                        writer.writerow(columns)
                        writer.writerows(records)
    finally:
        ROOT=previous


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--cpu',type=int,default=6)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--repeat',type=int,default=2)
    parser.add_argument('--changed',action='store_true')
    args=parser.parse_args()
    if args.changed:
        changed_benchmark(args.cpu,args.seconds)
    else:
        benchmark(args.cpu,args.seconds,args.repeat)
