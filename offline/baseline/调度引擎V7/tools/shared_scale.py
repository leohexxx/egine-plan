"""Single-process shared-roster 500/1,000-order runs. Never split the input by team."""
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from time import perf_counter
import _thread
import gzip
import json
import threading
import zlib

from planner import multistart
from planner.coordination import signature
from planner.dispatch import prepare
from tools import shared_probe as probe


ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "results" / "shared_scale"
SIZES = (500, 1000)
LIMIT = 1500


def generate(n):
    """Reuse the 100-order input generator, with 2 roster records per order in aggregate."""
    if n not in SIZES:
        raise ValueError("大样仅支持 500 或 1000 张委托单")
    rng = Random(probe.SEED)
    plans = []
    for i,(plant,unit) in enumerate(probe.SITES):
        plan = dict(plan=f"J{i+1}", plant=plant, unit=unit, begin=480+i*120, window=600,
                    delivery=30,restart=30,allow_night=i==3,orders=[])
        for j in range(n//len(probe.SITES)):
            plan["orders"].append(probe._order(rng,unit,j,plan["orders"]))
        plans.append(plan)
    workers,events = probe._workers(rng,n*2,[o for p in plans for o in p["orders"]])
    return dict(seed=probe.SEED,tick=30,min_segment=60,workers=workers,events=events,plans=plans,
                rules=dict(max_work=600,rest=480,rolling=780,transfer=[15,30,60],
                           handover=30,night=[[0,360],[1320,1440]]))


def _save(path,data):
    payload = json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf8")
    path.write_bytes(gzip.compress(payload,compresslevel=6,mtime=0))


def _read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def _raw(n,target=TARGET):
    target.mkdir(parents=True,exist_ok=True)
    case = generate(n)
    _save(target/f"{n}.input.json.gz",case)
    print("启动共享池试算",n,"单",len(case["workers"]),"人",len(case["events"]),"条日修",flush=True)
    # Watchdog only, all computation stays on the main thread. Do not start a second solver.
    alarm = threading.Event()

    def interrupt():
        alarm.set()
        _thread.interrupt_main()

    clock = threading.Timer(LIMIT,interrupt)
    clock.daemon = True
    clock.start()
    start = perf_counter()
    try:
        result = multistart.solve(case,attempts=4,seed=113,scope="company",seconds=LIMIT)
    except KeyboardInterrupt:
        if not alarm.is_set():
            raise
        result = dict(status="timeout",verified=False,elapsed_seconds=round(perf_counter()-start,6),
                      input_signature=signature(case),seconds_limit=LIMIT,trial_log=[],best_attempt=None,
                      best_strategy=None,optimality_proven=False)
    finally:
        clock.cancel()
    _save(target/f"{n}.result.json.gz",result)
    print("已保存",n,result["status"],result.get("best_strategy"),result.get("elapsed_seconds"),
          [(v["strategy"],v["status"],v["seconds"]) for v in result["trial_log"]],flush=True)


def _check(value,message):
    if not value:
        raise ValueError(message)


def _concurrency(case,result):
    """Sweep the emitted worker intervals independently of the scheduler."""
    units = {o["id"]:p["plan"] for p in case["plans"] for o in p["orders"]}
    occupancy,by_unit,by_trade = defaultdict(int),defaultdict(Counter),defaultdict(Counter)
    person = defaultdict(list)
    fixed = set()
    for e in result["timeline"]["events"]:
        a,b,worker = e["begin"],e["finish"],e["worker"]
        person[worker].append((a,b))
        oid = e.get("order")
        if e["kind"]=="work" and oid not in units:
            fixed.add((worker,oid,a,b))
        if e["kind"] not in ("work","briefing","transfer"):
            continue
        for t,delta in ((a,1),(b,-1)):
            occupancy[t] += delta
            if e["kind"]=="work" and oid in units:
                by_unit[t][units[oid]] += delta
                by_trade[t][e["trade"]] += delta
    expected = {(e["worker"],e["order"],e["begin"],e["finish"]) for e in case["events"]}
    _check(fixed==expected,"前序占用被移除或移动")
    for wid,spans in person.items():
        spans.sort()
        _check(all(x[1]<=y[0] for x,y in zip(spans,spans[1:])),f"{wid} 出现同时占用")
    units,roles,peaks = Counter(),Counter(),Counter()
    counts,occupied,simultaneous = 0,0,0
    for t in sorted(occupancy):
        counts += occupancy[t]
        occupied = max(occupied,counts)
        units.update(by_unit[t])
        roles.update(by_trade[t])
        simultaneous = max(simultaneous,sum(v>0 for v in units.values()))
        for k,v in roles.items():
            peaks[k] = max(peaks[k],v)
    _check(occupied==max(c["occupied"] for c in result["timeline"]["curves"]),
           "独立扫描所得高峰人数不符")
    return dict(peak_occupied=occupied, simultaneous_working_units=simultaneous,
                construction_peaks=dict(peaks))


def _summarize(n,case,result):
    orders,_,steps,required,defects,*_ = prepare(case)
    _check(len(orders)==n and not defects and required <= orders.keys(),"原始订单或搭接无法核实")
    _check(result["input_signature"]==signature(case),"求解记录和原始输入不匹配")
    status,log = result["status"],result["trial_log"]
    _check(status in ("feasible","unknown","timeout"),f"异常状态 {status}")
    _check(result["optimality_proven"] is False and result["seconds_limit"]==LIMIT,"试算范围不正确")
    _check(result.get("elapsed_seconds",0)>0,"缺运行时间")
    if status!="timeout":
        _check(result.get("attempts")==4 and len(log)==result["evaluated"]==4 and
               result["seed"]==113 and result["scope"]=="company","需完整四策略联合试排")
        for (name,_,order),item in zip(multistart._profiles(case,4,113,"company"),log):
            _check(item["strategy"]==name and item["order"]==order and item["seconds"]>=0,
                   "构造顺序或计时信息不符")
    bound = probe.qualification_bound(case)
    report = dict(status=status,verified=False,seed=case["seed"],plans=len(case["plans"]),
                  orders=n,steps=len(steps),workers=len(case["workers"]),
                  prior_events=len(case["events"]),prior_minutes=sum(
                      e["finish"]-e["begin"] for e in case["events"]),
                  required=len(required),input_priority=dict(Counter(o["priority"] for o in orders.values())),
                  dependencies=sum(len(o.get("requires",[])) for o in orders.values()),
                  multitrade=sum(len(w["trades"])>1 for w in case["workers"]),
                  graded_steps=sum(bool(s.get("grades")) for s in steps.values()),
                  grade3_welders=sum(w["trades"].get("焊工",0)>=3 for w in case["workers"]),
                  grade3_mandatory_steps=len(bound["required_steps"]),
                  grade3_demand=bound["demand_minutes"],grade3_upper=bound["capacity_upper_bound"],
                  grade3_minimum_shortfall=bound["minimum_shortfall"],
                  selected=None,deferred=None,assigned=None,crossed_units=None,crossed_plants=None,
                  borrowed=None,transfer_minutes=None,overtime_minutes=None,briefing_groups=None,
                  by_plan=None,by_priority=None,work_minutes=None,peak_occupied=None,
                  simultaneous_working_units=None,construction_peaks=None,
                  best_strategy=result["best_strategy"],seconds=result["elapsed_seconds"],
                  attempts=len(log) if status!="timeout" else None,accepted=0,
                  original_status=log[0]["status"] if log else None,
                  trials=[{k:item[k] for k in ("strategy","status","seconds","accepted","rank")
                           if k in item} for item in log],
                  input=f"{n}.input.json.gz",solution=f"{n}.result.json.gz")
    if status=="feasible":
        _check(result["verified"] is True and bound["minimum_shortfall"]==0,"成功标记和资源矛盾")
        stats = probe._stats(case,result)
        _check(stats["required"]==len(required) and stats["by_priority"]["P0"]==report["input_priority"]["P0"],
               "漏排必做单或必要前置")
        # 全量工序与未排入清单留在明细，仅在摘要内列数目。
        report.update(stats)
        report.update(_concurrency(case,result))
        report["deferred"] = len(stats["deferred"])
        report["verified"] = True
    else:
        _check(not result["verified"] and result["best_attempt"] is None and result["best_strategy"] is None
               and not any(k in result for k in ("rows","selected","briefings")),"未判定时不得输出可执行方案")
        _check(not any(t["accepted"] or t["status"]=="feasible" or "rows" in t for t in log),
               "失败记录混入可行方案")
    return report


def _review(root):
    cases = {}
    for n in SIZES:
        case = _read(root/f"{n}.input.json.gz")
        _check(case==generate(n),f"{n} 单重建结果与存档不符")
        result = _read(root/f"{n}.result.json.gz")
        cases[str(n)] = _summarize(n,case,result)
    return dict(ok=True,errors=[],cases=cases,all_feasible=all(r["verified"] for r in cases.values()),
                time_limit=LIMIT,optimality_proven=False)


def replay(target=TARGET):
    """Read-only replay. ok describes artifact integrity, all_feasible describes solution status."""
    try:
        root = Path(target)
        result = _review(root)
        stored = json.loads((root/"summary.json").read_text(encoding="utf8"))
        _check(result==stored,"重验指标和摘要不符")
        return result
    except (OSError,EOFError,ValueError,TypeError,IndexError,KeyError,AttributeError,zlib.error) as exc:
        return dict(ok=False,all_feasible=False,cases={},errors=[str(exc)])


def finalize(target=TARGET):
    root = Path(target)
    result = _review(root)
    (root/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return result


def run(target=TARGET):
    root = Path(target)
    for n in SIZES:
        _raw(n,root)
    return finalize(root)


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description="500 和 1000 单全员共享池规模试验")
    parser.add_argument("--replay",action="store_true",help="只读验证存档，不再求解")
    args = parser.parse_args()
    outcome = replay() if args.replay else run()
    print(json.dumps(outcome,ensure_ascii=False,indent=2))
    raise SystemExit(0 if outcome["ok"] else 2)
