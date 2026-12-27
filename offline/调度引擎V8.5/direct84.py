"""Direct V8.4 controls on unchanged V7 shared-scale inputs.

Use python -B -X utf8 direct84.py on Windows. Experimental CLI, not a modified
solver. Set one logical processor per run, protect other experiments by monitoring
only our own child, and preserve unknown or interrupted outcomes.
"""
import ctypes
import csv
import threading
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
OUT = HERE / "evidence/direct"
V84 = HERE.parent / "调度引擎V8.4"
DATA = HERE.parent / "调度引擎V7/results/shared_scale"
SEED = 113
BUDGET = 300
CPU = 15
MIB = 2**20
RESERVE_MIB = 1100
LIMIT_MIB = 3350


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def stage(n, scope):
    raw = (DATA / f"{n}.input.json.gz").read_bytes()
    data = json.loads(gzip.decompress(raw))
    plans = data["plans"]
    orders = [o for p in plans for o in p["orders"]]
    steps = [s for o in orders for s in o["steps"]]
    rare = sum(s.get("grades", {}).get("焊工", [0])[0] >= 3 for s in steps)
    skilled = sum(w["trades"].get("焊工", 0) >= 3 for w in data["workers"])
    groups = len({(p["plan"], o["team"]) for p in plans for o in p["orders"] if o.get("briefing")})
    if len(orders) != n or len({o["id"] for o in orders}) != n:
        raise RuntimeError("Unexpected order count")
    info = dict(case=n, scope=scope, seed=SEED, budget=BUDGET, engine="V8.4 joint84.solve",
                cpu=CPU, threads=1, history=False, plans=len(plans), orders=n, steps=len(steps),
                workforce=len(data["workers"]), locked=len(data["events"]), rare=rare, skilled=skilled,
                pairs_constraint_upper_bound_company=skilled*(rare+groups)*(rare+groups-1),
                sha256=hashlib.sha256(raw).hexdigest(),
                engine_sha256=hashlib.sha256((V84/"joint84.py").read_bytes()).hexdigest())
    return data, info


def solve(n, scope):
    def protection():
        while True:
            if free_memory() < RESERVE_MIB or usage(ctypes.c_void_p(-1)) > LIMIT_MIB:
                os._exit(12)
            time.sleep(.1)
    threading.Thread(target=protection, daemon=True).start()
    sys.path.insert(0, str(V84))
    import joint84
    import views84
    import bench
    bench.bind(CPU)
    data, info = stage(n, scope)
    marker = f"{n}-{scope}"
    source = views84.stamp(data)
    start = time.perf_counter()
    result = joint84.solve(data, scope=scope, seconds=BUDGET, seed=SEED)
    wall = time.perf_counter()-start
    info.update(solver_wall=round(wall, 3), source=source)
    for key in ("status", "message", "elapsed", "attempts", "approved", "last_stage",
                "rejection", "trace", "signature"):
        if key in result:
            info[key] = result[key]
    if views84.stamp(data) != source:
        raise ValueError("Solver changed input")
    if result["status"] == "feasible":
        verified = views84.check_joint(data, result, scope)
        audit = joint84.audit(joint84.Schedule(data, scope, []), result["rows"], result["briefings"])
        witness = {key: result[key] for key in ("rows", "briefings")}
        witness["source"] = source
        events = verified["timeline"]["events"]
        scheduled = [e for e in events if not e.get("locked")]
        work = [e for e in scheduled if e["kind"] == "work"]
        staff = {w["id"]: w["company"] for w in data["workers"]}
        owners = {o["id"]: o["company"] for p in data["plans"] for o in p["orders"]}
        loans = {e["worker"] for e in work if staff[e["worker"]] != owners[e["order"]]}
        if len(verified["selected"]) != n or sorted(loans) != audit["loan_ids"]:
            raise RuntimeError("Independent audit mismatch")
        info.update(verified=True, completed=n, people=len({e["worker"] for e in work}),
                    loans=len(loans), stop=audit["finish"], resume=verified["resume"],
                    overtime=sum(e["overtime_minutes"] for e in scheduled),
                    travel=sum(e["finish"]-e["begin"] for e in scheduled if e["kind"]=="transfer"),
                    labor=sum(e["finish"]-e["begin"] for e in work))
        views84.save(OUT/(marker+".json.gz"), witness)
    info["worker_peak_mib"] = usage(ctypes.c_void_p(-1))
    write(OUT/(marker+".json"), info)


def free_memory():
    state = (ctypes.c_ulonglong*8)()
    state[0] = ctypes.sizeof(state)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        raise ctypes.WinError()
    return int(state[2]//MIB)


def usage(handle):
    size = ctypes.c_size_t
    class Mem(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (k, size) for k in "peak working a b c d e f private".split()]
    mem = Mem()
    mem.cb = ctypes.sizeof(mem)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(mem), mem.cb):
        return 0
    return int(max(mem.peak,mem.private)//MIB)


def watch(n, scope):
    path = OUT/f"{n}-{scope}.json"
    _, info = stage(n, scope)
    free = free_memory()
    env = dict(os.environ, PYTHONHASHSEED="0", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
               OPENBLAS_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1")
    cap = min(LIMIT_MIB, max(0, free-RESERVE_MIB))
    print(n, scope, "free",free,"MiB, child cap",cap,"MiB",flush=True)
    start = time.perf_counter()
    reason = None
    peak = 0
    base = getattr(sys, "_base_executable",sys.executable)
    if base!=sys.executable:
        # Start the worker itself, not the Windows venv launcher.
        env["__PYVENV_LAUNCHER__"] = sys.executable
    with subprocess.Popen([base, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                           "--one", str(n), scope], cwd=HERE, env=env, stderr=subprocess.PIPE) as p:
        while p.poll() is None:
            peak = max(peak,usage(ctypes.c_void_p(int(p._handle))))
            if peak > cap or free_memory()<RESERVE_MIB:
                reason = "memory_guard"
            if time.perf_counter()-start>BUDGET+60:
                reason = "external_time_guard"
            if reason:
                p.terminate()
                break
            time.sleep(.10)
        err = p.communicate()[1].decode("utf-8","replace")
        if p.returncode or reason:
            info.update(status=reason or ("memory_guard" if p.returncode==12 else "run_error"), error=err[-600:].replace(str(HERE),"V8.5").replace(str(V84),"V8.4"))
        else:
            info = json.loads(path.read_bytes())
    info.update(peak_estimate_mib=peak,guard_mib=cap,free_start_mib=free,
                process_wall=round(time.perf_counter()-start,3))
    write(path, info)
    print(n,scope,info["status"],info["process_wall"],peak,info.get("last_stage"),flush=True)


def shapes():
    """Count the exact pairwise disjunctions in each unchanged reserve() model."""
    from collections import Counter
    from math import ceil
    sys.path.insert(0, str(V84))
    import joint84
    import bench
    bench.bind(14)
    result = {}
    for count in (500,1000):
        data, _ = stage(count, None)
        for mode in ("company","unit"):
            model = joint84.Schedule(data,mode,[])
            q = model.q
            eligible = Counter()
            meetings = set()
            for j,step in model.steps.items():
                if step.get("grades",{}).get(joint84.WELD,[0])[0]<3:
                    continue
                low = ceil(model.early[j]/q)
                last = model.late[j]//q
                length = model.length[j]
                for w in model.pool[j,joint84.WELD]:
                    if model.groups.get(j[0]):
                        meetings.add((w,model.groups[j[0]]))
                    if any(joint84.qualified(model.ws[w],joint84.WELD,t*q,t*q+length)
                           and model.bill(w,model.history[w]+[(t*q,t*q+length,*model.events[j])]) is not None
                           for t in range(low,last+1)):
                        eligible[w]+=1
            jobs = sum(eligible.values())
            for w,g in meetings:
                a,b,length,*site=model.brief[g]
                if any(model.bill(w,model.history[w]+[(t*q,t*q+length,*site)]) is not None
                       for t in range(ceil(a/q),(b-length)//q+1)):
                    eligible[w]+=1
            pairs=sum(n*(n-1)//2 for n in eligible.values())
            result[f"{count}-{mode}"] = dict(eligible_welding_options=jobs,
                eligible_briefing_options=sum(eligible.values())-jobs,
                pairwise_order_booleans=pairs, pairwise_order_constraints=2*pairs,
                release_patterns=len(list(model.releases())),inner_max_time_seconds=2,
                max_deterministic_time=0.36)
    write(OUT/"shapes.json",result)
    print(result)

def summarize():
    shapes_path = OUT/"shapes.json"
    if not shapes_path.exists():
        return
    models = json.loads(shapes_path.read_bytes())
    records = []
    for n in (500,1000):
        for mode in ("unit","company"):
            p = OUT/f"{n}-{mode}.json"
            if not p.exists():
                return
            result = json.loads(p.read_bytes())
            _, meta=stage(n,mode)
            if not all(result[k]==v for k,v in meta.items()):
                raise RuntimeError("Input or solver fingerprint mismatch")
            model=models[p.stem]
            records.append([n,mode,result["seed"],result["budget"],result.get("solver_wall"),
                            result["status"],result.get("last_stage"),result.get("attempts"),
                            model["pairwise_order_constraints"],model["release_patterns"],
                            result.get("source"),p.name])
    with (OUT/"原始接口复跑.csv").open("w",encoding="utf-8-sig",newline="") as f:
        out=csv.writer(f)
        out.writerow("单量 范围 种子 预算秒 求解秒 状态 最后阶段 完整候选数 单个预排模型成对次序约束数 交底时段方案数 样例签名 原始记录".split())
        out.writerows(records)


if __name__=="__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    if sys.argv[1:]==["--shapes"]:
        shapes()
        summarize()
    elif len(sys.argv)==4 and sys.argv[1]=="--one":
        solve(int(sys.argv[2]),sys.argv[3])
    else:
        for mode in ("company","unit"):
            for count in (500,1000):
                if len(sys.argv)==1 or f"{count}-{mode}" in sys.argv[1:]:
                    watch(count,mode)
        summarize()
