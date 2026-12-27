"""Fixed-core prospective test plan. A changed plan can only read its predecessor's V8 output."""
from time import perf_counter,process_time
import gc, json,hashlib
from copy import deepcopy
from bench import ROOT,V7,read,save,prepare,stamp,dataset,digest,CASES,SEEDS,CORE
import hybrid
OUT=ROOT/'trials'
OLD=ROOT.parent/'baseline'/'调度算法对照'
E=OLD/'evidence'
PARENTS={
 'S150N':'S150','S150F':'S150','S500N':'S500','S500F':'S500',
 'S1000N':'S1000','S1000F':'S1000','J100K':'J100','J500D':'J500','J1000D':'J1000'}
MODULES=('boot','bench','hybrid','short_search','short_exact','short_hybrid',
         'joint_search','joint_exact','joint_hybrid','race')


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def cases():
    return [(g["case"],g["seed"],g["budget"]) for g in read(E/'report.json')['groups']]


def data_for(name):
    if name in CASES:return dataset(name)
    orig=PARENTS[name]
    if name.startswith("S"):
        return read(V7/f'results/ga/paired/{orig[1:]}/input-{10 if name[-1]=="N" else 40}.json')
    # A separate, declared sensitivity test, not a change to the original 30 groups.
    d=dataset(orig)
    p=d["plans"][2]
    o=next(o for o in p["orders"] if o["priority"]=="P2" and not o.get("requires"))
    step=next(s for s in o["steps"] if s.get("crew") and s.get("kind")!="briefing")
    step["minutes"]+=d["tick"]
    o["version"]="r4-duration-revision"
    return d


def schedule():
    trials=[]
    seen=set()
    for c,s,t in cases():
        trials.extend([("cold",c,s,t),("repeat",c,s,t)])
        seen.add((c,s))
    for c,parent in PARENTS.items():
        for s in (SEEDS if not c.endswith('D') else (113,)):
            t=CASES[parent][1]
            if (c,s) not in seen and s==227:trials.append(("change",c,s,t))
            if (c,s) not in seen:trials.append(("controls",c,s,t))
            if (c,s) in seen or s!=227:trials.append(("change",c,s,t))
    for c in ('S150N','S150F','S500N','S500F','S1000N','S1000F'):
        trials.append(('legacy',c,113,CASES[PARENTS[c]][1]))
    return trials


def file(tag,c,s):return OUT/tag/c/(str(s)+'.json.gz')


def snapshots():
    return dict(sources={k:sha(ROOT/(k+'.py')) for k in MODULES},
            engine={p.name:sha(p) for p in sorted((V7/'planner').glob("*.py"))},
            old=sha(E/'report.json'),inputs={c:digest(data_for(c)) for c in dict.fromkeys(t[1] for t in schedule())})


def protocol():
    env=prepare()
    baseline=read(OUT/'reference/protocol.json')
    info=snapshots()
    if info['engine']!=baseline['source'] or env!=baseline['environment']:
        raise RuntimeError('参照环境与本试验不一致')
    for name in CASES:
        if info["inputs"][name]!=next(r['input'] for r in read(E/'report.json')['evidence'] if r['case']==name):
            raise RuntimeError('基准输入变化 '+name)
    doc=dict(tasks=[list(q) for q in schedule()],env=env,**info)
    p=OUT/'protocol.json'
    if p.exists() and read(p)!=doc:raise RuntimeError("快照变更，不能混写旧试验")
    save(p,doc)
    return doc


def one(tag,c,s,t,spec):
    p=file(tag,c,s)
    if p.exists():
        prev=read(p)
        if prev["input"]!=spec["inputs"][c] or prev["budget"]!=t or prev["tag"]!=tag:raise ValueError(p)
        return
    parent=c if tag=='repeat' else PARENTS.get(c) if tag in ('change','legacy') else None
    path=file('memory',parent,s) if parent else None
    if tag=='legacy':path=V7/'results/ga/paired'/parent[1:]/'parent.json'
    if path and not path.exists():raise RuntimeError(f'缺少独立生成的历史 {parent} {s}')
    d=data_for(c)
    if digest(d)!=spec["inputs"][c]:raise RuntimeError("输入漂移")
    first=None
    def track(event,rows,talks):
        nonlocal first
        if first is None:first=dict(rows=rows,briefings=talks)
    gc.collect()
    print('START',stamp(),tag,c,s,t,flush=True)
    start=stamp()
    cpu=process_time()
    then=perf_counter()
    history=dict(v7_data=dataset(parent),v7_record=read(path)) if tag=='legacy' else path
    out=hybrid.solve(d,seconds=max(.00001,t-(perf_counter()-then)),seed=s,history=history,progress=track)
    offset=t-out['budget']
    for x in out['trace']:x['at']+=offset
    for key in ('first_at','best_at'):
        if out.get(key) is not None:out[key]+=offset
    out.update(budget=t,read_seconds=offset)
    elapsed,used=perf_counter()-then,process_time()-cpu
    end=stamp()
    if digest(d)!=spec["inputs"][c]:raise RuntimeError("输入被改变")
    out.update(tag=tag,case=c,core=CORE,start=start,end=end,outer_seconds=elapsed,cpu=used,first=first,
               parent=parent,history_sha=sha(path) if parent else None)
    cache=out.pop("memory",None)
    if out.get("solver_error"):raise RuntimeError(out["solver_error"])
    if out.get("trace") and out["trace"][-1]["at"]>t:raise RuntimeError("超时提交")
    if tag=='cold' and cache:
        before=perf_counter()
        memory=file('memory',c,s)
        save(memory,cache)
        out.update(write_seconds=perf_counter()-before,memory_size=memory.stat().st_size)
    save(p,out)
    print('DONE',tag,c,s,round(elapsed,2),out.get("history"),out.get('primary',{}).get('rank'),out.get('reason',''),flush=True)


def main():
    import short_hybrid,joint_hybrid,short_exact,joint_exact
    spec=protocol()
    expected=len(read(OUT/'reference/protocol.json')["tasks"])
    if len(list((OUT/'reference').glob("*/*.json.gz")))!=expected:raise RuntimeError("参照试验尚未结束")
    for k in schedule():
        if (ROOT/'PAUSE').exists():raise SystemExit("暂停")
        one(*k,spec)
    if snapshots()['sources']!=spec['sources']:raise RuntimeError("源码变化")
    print('ALL COMPLETED',len(schedule()))

if __name__=='__main__':main()
