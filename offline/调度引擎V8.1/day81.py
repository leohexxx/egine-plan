"""Two extra staffed-day examples. Separate 60s/300s checkpoints from the 30 main groups."""
from time import perf_counter,process_time
import gc,sys
import v81base,bench,hybrid
from v81base import HOME
from contest import RUNS,ORIGINAL,sha,read,save,require,digest,stamp
from tools.full_review import hours_case

def tasks():
    return [('T03','v8'),('T03','v81'),('T04','v81'),('T04','v8')]


def run(c,v):
    path=RUNS/'day'/(c+'-'+v+'.json.gz')
    if path.exists():return
    d=hours_case(c)
    signature=digest(d)
    if v=='v81':
        from adaptive import solve
    else:solve=hybrid.solve
    timepoints={}
    def track(e,rows,talks):
        for cap in (60,300):
            if e['at']<=cap:
                timepoints[str(cap)]=dict(event=e,rows=rows,briefings=talks)
    print("START",stamp(),c,v,flush=True)
    gc.collect()
    t=perf_counter()
    cpu=process_time()
    start=stamp()
    q=solve(d,seed=113,seconds=300,progress=track,keep_memory=False)
    q.update(start=start,end=stamp(),cpu=process_time()-cpu,outer_seconds=perf_counter()-t,
           case=c,version=v,core=bench.CORE,observed=timepoints)
    require(digest(d)==signature==q['input'] and q["business_verified"] and not q.get("solver_error"),c)
    require(all(t["event"]["at"]<=int(k) for k,t in timepoints.items()),"deadline")
    save(path,q)
    print("DONE",c,v,q['primary']['rank'],flush=True)


def main():
    import short_hybrid,joint_hybrid
    if bench.prepare()!=ORIGINAL['env']:raise RuntimeError("环境不一致")
    p=RUNS/'day/protocol.json'
    spec=dict(runner=sha(HOME/'day81.py'),trials={v:sha(RUNS/v/'protocol.json') for v in ('v8','v81')},
         tasks=[list(t) for t in tasks()],seed=113,checkpoints=[60,300])
    if p.exists():require(read(p)==spec,'day protocol')
    else:save(p,spec)
    for c,v in tasks():
        if (HOME/'PAUSE').exists():raise SystemExit("暂停")
        run(c,v)
    print("DAY COMPLETED 4")


if __name__=="__main__":main()
