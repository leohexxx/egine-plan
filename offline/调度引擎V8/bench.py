"""One processor, no cross-run incumbent. Time is measured before any solver preprocessing."""
from __future__ import annotations
import boot
from boot import ROOT,V7
from pathlib import Path
from time import perf_counter,process_time
from datetime import datetime
from collections import Counter
import os, sys, json, random, gzip, hashlib, ctypes, platform, argparse, traceback, gc, math

CORE=6
CASES={
    "T01H":("examples/T01_hours.json",1.5),
    "T02":("examples/T02.json",4),
    "S150":("results/ga/paired/150/input-0.json",12),
    "S150L":("results/ga/paired/150/input-0.json",60),
    "S500":("results/ga/paired/500/input-0.json",20),
    "S1000":("results/ga/paired/1000/input-0.json",30),
    "S500N":("results/ga/paired/500/input-10.json",20),
    "S1000F":("results/ga/paired/1000/input-40.json",30),
    "J30":("examples/T02_joint.json",4),
    "J100":("results/shared_probe/base.input.json",25),
    "J100K":("results/shared_probe/focus.input.json",25),
    "J500":("results/shared_scale/500.input.json.gz",120),
    "J1000":("results/shared_scale/1000.input.json.gz",360),
    "F500":("results/furnace_probe/16h.input.json.gz",240),
}
SEEDS=(113,227,409)
ONE={"J500","J1000","F500","S500N","S1000F","S150L"}
MAIN=('SGS','GA','SA','TS','ALNS','CP','MIP','GA_ALNS','ALNS_CP')
SHORT=MAIN+('GA_CP','ALNS_MIP')
OUT=ROOT/'evidence'


def bind(core):
    if os.name=='nt':
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        h=ctypes.c_void_p(-1)
        a,b=ctypes.c_size_t(),ctypes.c_size_t()
        if not k.SetProcessAffinityMask(h,ctypes.c_size_t(1<<core)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not k.GetProcessAffinityMask(h,ctypes.byref(a),ctypes.byref(b)) or a.value!=1<<core:
            raise RuntimeError("未能固定在指定逻辑处理器")
    else:
        os.sched_setaffinity(0,{core})
        if os.sched_getaffinity(0)!={core}:raise RuntimeError("affinity")


def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)


def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    b=json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    tmp=path.with_suffix(path.suffix+'.pending')
    tmp.write_bytes(gzip.compress(b,4,mtime=0) if path.suffix=='.gz' else b)
    tmp.replace(path)


def digest(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def dataset(name):
    d=read(V7/CASES[name][0])
    if 'plans' in d:
        d["briefing_strategy"]="release"
    return d


def suite():
    # Cyclic order rotates each algorithm's position, without giving previous results to any solver.
    tasks=[]
    for name,(_,seconds) in CASES.items():
        methods=list(MAIN if name.startswith(("J","F")) else SHORT)
        rng=random.Random("V7.matched."+("S150" if name=="S150L" else name))
        rng.shuffle(methods)
        for i,seed in enumerate(SEEDS[:1] if name in ONE else SEEDS):
            start=4*i%len(methods)
            for method in methods[start:]+methods[:start]:
                tasks.append((name,method,seed,seconds))
    return tasks


def path_for(base,name,method,seed):
    return base/name/(str(seed)+'-'+method+'.json.gz')


def score(d,rows,briefs):
    if "plans" in d:
        from planner.multistart import _score
        s=_score(d,"time","company",rows,briefs)
        cost=s["costs"]
        return dict(rank=list(s["rank"]),count=len(s["selected"]),people=s["people"],
               required=len(s["required"]),transfer=cost["transfer"],overtime=cost["overtime"])
    from planner.memory_ga import validate
    from planner.scoring import rank,metrics
    from planner.intake import inspect_plan
    bad=validate(d,rows)
    if bad or briefs:raise ValueError(("不合格候选",bad[:3]))
    s=metrics(d,rows)
    return dict(rank=list(rank(s)),count=len(s["selected"]),people=s["people"],
            required=len(inspect_plan(d)["required"]),transfer=None,overtime=None)


def run_one(name,method,seed,seconds,base=OUT,force=False):
    import short_search
    from planner.memory_ga import clean
    is_joint=name.startswith(("J","F"))
    if is_joint:
        if method in ("CP","MIP","ALNS_CP"):
            from joint_exact import run as runner
        else:
            from joint_search import run as runner
    else:
        if method in ("CP","MIP","ALNS_CP","GA_CP","ALNS_MIP"):
            import short_exact
        runner=short_search.run
    path=path_for(base,name,method,seed)
    raw=dataset(name)
    fingerprint=digest(raw)
    if path.is_file() and not force:
        saved=read(path)
        if saved['input']!=fingerprint or saved["budget"]!=seconds or saved['method']!=method:
            raise ValueError("已有结果与本次输入不符")
        return
    gc.collect()
    submitted=[]
    late=0
    def emit(rows,briefs,info):
        nonlocal late
        t=perf_counter()-start
        if t>seconds:
            late+=1
            return
        submitted.append((t,rows,briefs,info))
    print("START",stamp(),name,method,seed,seconds,flush=True)
    report=dict(case=name,method=method,seed=seed,budget=seconds,core=CORE,
            input=fingerprint,source=CASES[name][0],start=stamp(),family="joint" if is_joint else "short")
    cpu=process_time()
    start=perf_counter()
    data=raw if is_joint else clean(raw)
    stats=runner(data,method,seed,start+seconds,emit)
    elapsed=perf_counter()-start
    report.update(elapsed=elapsed,cpu=process_time()-cpu,end=stamp(),stats=stats,late=late)
    if digest(raw)!=fingerprint or fingerprint!=digest(dataset(name)) or digest(data)!=digest(raw if is_joint else clean(raw)):
        raise ValueError('输入被修改')
    # Rescore on the untouched input. A submitted schedule that fails here invalidates the run.
    ref=dataset(name)
    ref=ref if is_joint else clean(ref)
    trace=[]
    first=best=None
    for t,rows,briefs,metadata in submitted:
        q=score(ref,rows,briefs)
        if trace and q["rank"]>=trace[-1]["rank"]:continue
        sol=dict(rows=rows,briefings=briefs)
        trace.append(dict(at=t,meta=metadata,sha=digest(sol),**q))
        if first is None:first=sol
        best=sol
    sources=["boot","bench","joint_search" if is_joint else "short_search"]
    if method in ("CP","MIP","GA_CP","ALNS_CP","ALNS_MIP"):
        sources.append("joint_exact" if is_joint else "short_exact")
        if not is_joint and (ROOT/"short_pool.py").exists() and not stats.get("local_calls"):
            sources.append("short_pool")
    report["code"]={k:hashlib.sha256((ROOT/(k+".py")).read_bytes()).hexdigest() for k in sources}
    report.update(trace=trace,verified=bool(trace),first=first,best=best,
        submitted=len(submitted),status="verified" if trace else "no_witness")
    save(path,report)
    print("DONE",stamp(),name,method,seed,round(elapsed,2),
          trace[-1]["rank"] if trace else str(stats)[:180],flush=True)
    return report

def prepare():
    bind(CORE)
    import numpy,scipy,ortools,threadpoolctl
    from ortools.sat.python import cp_model
    from scipy.optimize import milp
    from planner.multistart import _score
    from planner.memory_ga import clean
    threadpoolctl.threadpool_limits(limits=1)
    cpu=platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER")
    if os.name=="nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
    return dict(python=platform.python_version(),platform=platform.platform(),
      cpu=cpu,logical=os.cpu_count(),core=CORE,ortools=ortools.__version__,
      scipy=scipy.__version__,numpy=numpy.__version__,blas=[[k["internal_api"],k["num_threads"]]
      for k in threadpoolctl.threadpool_info()],mode="串行进程，每次仅一个求解任务")


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--cases",nargs="+",choices=CASES)
    p.add_argument("--methods",nargs="+",choices=SHORT)
    p.add_argument("--seeds",type=int,nargs="+",choices=SEEDS)
    p.add_argument("--smoke",type=float,help="另存试运行，每路统一秒数")
    p.add_argument("--force",action="store_true")
    args=p.parse_args()
    env=prepare()
    base=ROOT/"smoke" if args.smoke else OUT
    manifest=dict(tasks=[list(t) for t in suite()],environment=env,
        engine_manifest=hashlib.sha256((V7/"results/manifest.sha256").read_bytes()).hexdigest(),
        source_sha256={k:hashlib.sha256((ROOT/(k+".py")).read_bytes()).hexdigest() for k in
             ("boot","bench","short_search","short_exact","joint_exact","joint_search","oracle_challenge")})
    if base==OUT:
        path=base/"protocol.json"
        if path.exists() and read(path)!=manifest:raise ValueError("机器或试验协议已变化，禁止混写")
        save(path,manifest)
    for name,m,s,t in suite():
        if ((args.cases and name not in args.cases) or (args.methods and m not in args.methods)
              or (args.seeds and s not in args.seeds)):continue
        if (ROOT/"PAUSE").exists():
            raise RuntimeError("按文件 PAUSE 请求在本次试验前停止，可断点续跑")
        run_one(name,m,s,args.smoke or t,base,force=args.force or bool(args.smoke))


if __name__=="__main__":main()
