"""One blast furnace, 500 work orders and 700 people. Same inputs for 16 h and 20 h."""
from collections import Counter
from pathlib import Path
from random import Random
from time import perf_counter
import _thread
import json
import threading
import zlib

from planner import multistart
from planner.coordination import signature
from planner.dispatch import prepare
from tools import shared_probe as probe
from tools.shared_scale import _concurrency, _save, _read

TARGET = Path(__file__).resolve().parents[1]/"results"/"furnace_probe"
LIMIT = 840
HOURS = (16,20)
SEED = 20261226


def generate(hours):
    if hours not in HOURS:
        raise ValueError("高炉试算窗口为 16 或 20 小时")
    rng = Random(SEED)
    orders = []
    for n in range(500):
        o = probe._order(rng,"高炉",n,orders)
        zone = rng.choice(["甲区","乙区"])
        o["equipment"] = f"{zone}-设备{rng.randint(1,65):02}"
        o["team"] = o["company"]+"-"+zone+"作业班"
        # 合成工序开放条件，均为绝对分钟。只对首道拆卸设释放时间，后续仍按节点约束。
        o["steps"][0]["earliest"] = 510 if zone=="甲区" else 810
        orders.append(o)
    plan = dict(plan="BF01",plant="炼铁厂",unit="一号高炉",begin=480,delivery=30,restart=30,
                window=60*hours,allow_night=True,orders=orders)
    workers,events = [],[]
    standards = [o["standard"] for o in orders]
    for i in range(700):
        wid = f"F{i+1:03}"
        main = rng.choices(probe.ROLES,[50,20,30])[0]
        trades = {main:rng.choice([1,2,2,3])}
        if rng.random()<0.33:
            trades[rng.choice([t for t in probe.ROLES if t!=main])] = rng.choice([1,2])
        start = rng.choices([420,480,600,780,960,1080],[20,30,10,10,15,15])[0]
        w = dict(id=wid,company=rng.choice(probe.COMPANIES),main=main,trades=trades,
                 history=rng.sample(standards,10),normal=[[start,start+240],[start+360,start+600]],
                 overtime=[[start-60,start],[start+240,start+360],[start+600,start+690]],
                 validity={t:[[0,rng.choice([1080,1320,1440,1740,1800,1800])]] for t in trades})
        if rng.random()<0.15:
            t = start+rng.choice([120,180,240,300])
            w["unavailable"] = [[t,t+60]]
        if start<=480 and rng.random()<0.65:
            plant,unit = rng.choice([("炼铁厂","一号高炉"),("炼铁厂","二号高炉"),("烧结厂","一号烧结机")])
            events.append(dict(order=f"日修-{wid}", worker=wid, step="已排作业",category="日修",
                               kind="work", trade=main, begin=start-60,finish=start,
                               plant=plant,unit=unit,equipment=unit+"日修点",locked=True))
        workers.append(w)
    return dict(seed=SEED,plans=[plan],workers=workers,events=events,tick=30,min_segment=60,
                rules=dict(max_work=600,rest=480,rolling=780,transfer=[15,30,60],
                           handover=30,night=[[0,360],[1320,1440]]))


def _raw(hours, target=TARGET):
    target.mkdir(parents=True,exist_ok=True)
    case = generate(hours)
    _save(target/f"{hours}h.input.json.gz",case)
    alarm = threading.Event()
    first = None

    def capture(snapshot):
        nonlocal first
        received = round(perf_counter()-start,6)
        if first is None:
            first = snapshot
            first["received_seconds"] = received
            _save(target/f"{hours}h.first.json.gz",first)
        print(hours,"小时，改进候选",received,snapshot["best_strategy"],len(snapshot["selected"]),flush=True)

    def interrupt():
        alarm.set()
        _thread.interrupt_main()

    print("开始",hours,"小时，500 单，700 人，前序日修",len(case["events"]),flush=True)
    clock = threading.Timer(LIMIT,interrupt)
    clock.daemon = True
    clock.start()
    start = perf_counter()
    try:
        result = multistart.solve(case,attempts=4,seed=113,seconds=LIMIT,scope="company",on_best=capture)
    except KeyboardInterrupt:
        if not alarm.is_set():
            raise
        result = dict(status="timeout", verified=False, elapsed_seconds=round(perf_counter()-start,6),
                      input_signature=signature(case),seconds_limit=LIMIT,trial_log=[],best_attempt=None,
                      best_strategy=None,optimality_proven=False)
    finally:
        clock.cancel()
    result["captured_first"] = first is not None
    _save(target/f"{hours}h.result.json.gz",result)
    print(hours,"小时，最终",result["status"],result["elapsed_seconds"],
          [(t["strategy"],t["status"],t.get("rank")) for t in result["trial_log"]],flush=True)


def _briefing_candidates(builder):
    """Use first-step release times to propose group briefings. Original constraints stay intact."""
    options = {}
    for oid,order in builder.orders.items():
        duration = order.get("briefing",0)
        if not duration:
            continue
        plan = builder.plans[oid]
        group = plan["plan"],order["team"]
        opening = plan["begin"]+plan["delivery"]
        release = order["steps"][0].get("earliest",opening)
        at = max(opening,release-duration)
        if group not in options or at<options[group]["begin"]:
            options[group] = dict(plan=group[0],team=group[1],begin=at,finish=at+duration,workers=[])
    return options


def _comparison(case, capture):
    from planner.dispatch import Builder
    # All dispatch and validation routines operate on the same single-furnace roster.
    log, best, winner = [], None, None
    started = perf_counter()
    for i,(strategy,trial,order) in enumerate(multistart._profiles(case,4,113,"company"),1):
        t = perf_counter()
        b = Builder(trial,"company")
        b.briefings.update(_briefing_candidates(b))
        attempt = b.run()
        entry = dict(strategy=strategy,order=order,status="unknown",accepted=False)
        if attempt is not None:
            rows,briefings,selected = attempt
            briefings = [item for item in briefings if item["workers"]]
            try:
                candidate = multistart._score(case,"time","company",rows,briefings)
                if set(candidate["selected"]) != selected:
                    raise ValueError("实名工序与模型选中的单据不一致")
            except ValueError as exc:
                entry.update(status="review",reason=str(exc))
            else:
                entry.update(status="feasible",accepted=True,rows=rows,briefings=briefings,
                             rank=candidate["rank"])
                if best is None or candidate["rank"]<best["rank"]:
                    best,winner = candidate,i
        entry["seconds"] = round(perf_counter()-t,6)
        log.append(entry)
        print("开放时段交底试验",case["plans"][0]["window"]//60,i,strategy,entry["status"],
              entry["seconds"],entry.get("rank"),flush=True)
        if winner==i and sum(t["accepted"] for t in log)==1:
            snapshot = dict(best,input_signature=signature(case),scope="company",mode="time",
                            attempts=i,seed=113,trial_log=log[:],seconds_limit=LIMIT,interim=True,
                            evaluated=i,best_attempt=i,best_strategy=strategy,optimality_proven=False,
                            construction="release_briefings",requested_attempts=4,
                            elapsed_seconds=round(perf_counter()-started,6))
            capture(snapshot)
    output = best if winner is not None else dict(status="unknown",verified=False)
    output.update(input_signature=signature(case),scope="company",mode="time",attempts=4,
                  seed=113,trial_log=log,seconds_limit=LIMIT,evaluated=len(log),best_attempt=winner,
                  construction="release_briefings",best_strategy=log[winner-1]["strategy"] if winner else None,
                  optimality_proven=False,elapsed_seconds=round(perf_counter()-started,6))
    return output


def _supplement(hours,target=TARGET):
    case = _read(target/f"{hours}h.input.json.gz")
    alarm = threading.Event()
    captured = False
    def capture(snapshot):
        nonlocal captured
        snapshot["received_seconds"] = round(perf_counter()-started,6)
        _save(target/f"{hours}h.release.first.json.gz",snapshot)
        captured = True
    def interrupt():
        alarm.set()
        _thread.interrupt_main()
    clock = threading.Timer(LIMIT,interrupt)
    clock.daemon = True
    clock.start()
    started = perf_counter()
    try:
        result = _comparison(case,capture)
    except KeyboardInterrupt:
        if not alarm.is_set():
            raise
        result = dict(status="timeout",verified=False,elapsed_seconds=round(perf_counter()-started,6),
                      input_signature=signature(case),seconds_limit=LIMIT,trial_log=[],best_attempt=None,
                      best_strategy=None,optimality_proven=False,construction="release_briefings")
    finally:
        clock.cancel()
    result["captured_first"] = captured
    _save(target/f"{hours}h.release.result.json.gz",result)


def _check(ok,message):
    if not ok:
        raise ValueError(message)


def _diagnostic(case):
    """A separate reproduction of where mandatory-first construction stops, not an infeasibility proof."""
    from planner.dispatch import Builder

    class Trace(Builder):
        failure = None

        def _try_step(self,key,ready):
            success = super()._try_step(key,ready)
            if not success:
                order = self.orders[key[0]]
                group = (self.plans[key[0]]["plan"],order["team"])
                self.failure = dict(order=key[0],step=key[1],ready=ready,team=order["team"],
                                    briefing=self.briefings.get(group),
                                    scheduled=[r for r in self.rows if r["order"]==key[0]],
                                    groups={g[1]:b["begin"] for g,b in self.briefings.items()})
            return success

    builder = Trace(case,"company")
    builder.schedule_group(builder.required)
    return builder.failure


def _clock_evidence(case,trace):
    """A conservative time-window upper bound conditional on an observed partial construction."""
    if not trace or not trace.get("briefing"):
        return None
    plan = case["plans"][0]
    order = next(o for o in plan["orders"] if o["id"]==trace["order"])
    step = next(s for s in order["steps"] if s["id"]==trace["step"])
    briefing = trace["briefing"]
    _check(briefing["team"]==order["team"] and briefing["plan"]==plan["plan"]
           and briefing["finish"]-briefing["begin"]==order["briefing"],"交底与受阻订单不匹配")
    predecessors = {s["id"] for s in order["steps"] if s["end"]==step["start"]}
    ends = [r["finish"] for r in trace["scheduled"] if r["step"] in predecessors]
    if ends:
        _check(max(ends)<=trace["ready"],"前置未完成不能开工")
    eligible = {}
    for trade in step["crew"]:
        pool = [w for w in case["workers"] if trade in w["trades"]]
        # 有意不扣其他作业、资格到期、请假、转场和工时上限，得到乐观上界。
        possible_ends = []
        for w in pool:
            periods = sorted(w["normal"] + w["overtime"])
            end = briefing["begin"]
            for a,b in periods:
                if a<=end<b:
                    end=b
            if end>=briefing["finish"]:
                possible_ends.append(max(b for _,b in periods))
        eligible[trade] = dict(in_roster=len(pool),can_brief_at_most=len(possible_ends),
                               last_finish=max(possible_ends,default=None),
                               can_work_after_ready_at_most=sum(b>trace["ready"] for b in possible_ends))
    return dict(order=order["id"],step=step["id"],earliest=trace["ready"],
                briefing=briefing["begin"],groups=trace["groups"],bounds=eligible)


def _verify_one(case,target,hours,release):
    stem = f"{hours}h" + (".release" if release else "")
    name = stem+".result.json.gz"
    result = _read(target/name)
    log,status = result["trial_log"],result["status"]
    _check(result["input_signature"]==signature(case),"输入、窗口或人员与存档不一致")
    _check(status in ("feasible","timeout","unknown","review"),f"异常求解状态 {status}")
    _check((result.get("construction")=="release_briefings")==release,"试验与生产策略标记混淆")
    if status!="timeout":
        _check(len(log)==result["evaluated"]==result["attempts"]==4 and
               result["scope"]=="company" and result["seed"]==113,"应使用四策略和完整人员池")
        for item,(label,_,order) in zip(log,multistart._profiles(case,4,113,"company")):
            _check(item["order"]==order and item["strategy"]==label and item["seconds"]>=0,
                   "试排顺序或用时记录不符")
    report = dict(status=status,verified=False,solution=name,seconds=result["elapsed_seconds"],
                  first_seconds=None,first_selected=None,first_attempt=None,attempts=len(log),
                  accepted=0,selected=None,assigned=None,resume_minute=None,night_minutes=None,
                  required=len(prepare(case)[3]),best_strategy=result.get("best_strategy"),
                  trials=[{k:t[k] for k in ("strategy","status","seconds","rank") if k in t} for t in log])
    if result["captured_first"]:
        first_name = stem+".first.json.gz"
        first = _read(target/first_name)
        checked = multistart.replay(case,first)
        _check(checked["ok"],"首解未通过原始数据复核")
        pos = first["best_attempt"]
        _check(first["elapsed_seconds"]<=first["received_seconds"]<=report["seconds"],"首解计时错误")
        _check(pos==first["evaluated"] and not any(t["accepted"] for t in first["trial_log"][:-1]),
               "首解顺序错误")
        if status!="timeout":
            _check(first["trial_log"]==log[:pos],"首解和最终记录不匹配")
        report.update(first_seconds=first["received_seconds"],first_selected=len(first["selected"]),
                      first_attempt=pos,first_solution=first_name)
    if status!="feasible":
        _check(not (result["verified"] or any(t["accepted"] for t in log) or result.get("rows")
                    or result.get("selected")),"缺乏可靠结果时不能发布")
        return report
    _check(result["captured_first"],"找到可行解但缺少首解记录")
    report.update(probe._stats(case,result))
    report.update(_concurrency(case,result))
    report.update(verified=True,resume_minute=result["resume"]["BF01"],
                  night_minutes=result["timeline"]["totals"]["night"],
                  groups={b["team"]:b["begin"] for b in result["briefings"]})
    if release:
        from planner.dispatch import Builder
        options = _briefing_candidates(Builder(case,"company"))
        for t in log:
            if t["accepted"]:
                _check(all(options[x["plan"],x["team"]]["begin"]==x["begin"]
                           for x in t["briefings"]),"试验交底候选未按工序开放时间选取")
    return report


def _review(target):
    cases = {}
    for hours in HOURS:
        path = f"{hours}h.input.json.gz"
        case = _read(target/path)
        _check(case==generate(hours),"固定种子输入重建不一致")
        orders,_,steps,required,defects,*_ = prepare(case)
        _check(not defects and len(orders)==500 and len(steps)==2500,"原始委托单异常")
        report = dict(hours=hours,input=path,plans=1,orders=len(orders),steps=len(steps),
                      workers=len(case["workers"]),prior_events=len(case["events"]),
                      required=len(required),priorities=dict(Counter(o["priority"] for o in orders.values())),
                      dependencies=sum(len(o.get("requires",[])) for o in orders.values()),
                      grade3_demand=probe.qualification_bound(case)["demand_minutes"],
                      multitrade=sum(len(w["trades"])>1 for w in case["workers"]),
                      original=_verify_one(case,target,hours,False),
                      release=_verify_one(case,target,hours,True))
        if report["original"]["trials"] and report["original"]["trials"][0]["status"]=="unknown":
            trace = _read(target/f"{hours}h.trace.json.gz")
            report["first_block"] = _clock_evidence(case,trace)
        cases[str(hours)] = report
    return dict(ok=True,errors=[],cases=cases,seed=SEED,optimality_proven=False,
                original_all_feasible=all(c["original"]["verified"] for c in cases.values()),
                release_all_feasible=all(c["release"]["verified"] for c in cases.values()))


def replay(target=TARGET):
    """No schedule construction. Verify original inputs, first solution and every accepted witness."""
    try:
        root = Path(target)
        summary = _review(root)
        _check(summary==json.loads((root/"summary.json").read_text(encoding="utf8")),"摘要与重验不一致")
        return summary
    except (OSError,EOFError,ValueError,KeyError,IndexError,TypeError,AttributeError,StopIteration,zlib.error) as exc:
        return dict(ok=False,errors=[str(exc)],cases={})


def finalize(target=TARGET):
    root = Path(target)
    for hours in HOURS:
        original = _read(root/f"{hours}h.result.json.gz")
        if original["trial_log"] and original["trial_log"][0]["status"]=="unknown":
            _save(root/f"{hours}h.trace.json.gz",_diagnostic(_read(root/f"{hours}h.input.json.gz")))
    summary = _review(root)
    (root/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return summary


def run(target=TARGET):
    root = Path(target)
    for hours in HOURS:
        _raw(hours,root)
        _supplement(hours,root)
    return finalize(root)


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description="单台高炉 500 张单，比较开工交底时段")
    parser.add_argument("--replay",action="store_true",help="复核存档，不重新排程或写入")
    args = parser.parse_args()
    out = replay() if args.replay else run()
    print(json.dumps(out,ensure_ascii=False,indent=2))
    raise SystemExit(0 if out["ok"] else 2)
