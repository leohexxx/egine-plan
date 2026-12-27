"""Seeded end-to-end shared-pool exercise. Run python -B -X utf8 -m tools.shared_probe.

All crews and task intervals come from dispatch(case, "company") on the entire input.
No per-unit warm start, preassigned personnel, team partition or relaxed retry.
"""

from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
from random import Random

from planner import multistart
from planner.coordination import signature
from planner.dispatch import prepare, validate_dispatch
from planner.qualification import qualified


TARGET = Path(__file__).resolve().parents[1] / "results" / "shared_probe"
SEED = 20261226
SITES = [("冷轧", "酸轧"), ("冷轧", "镀锌"), ("热轧", "精轧"), ("热轧", "卷取")]
ROLES = ["钳工", "焊工", "电工"]
COMPANIES = ["检修一部", "检修二部", "检修三部"]


def _order(rng, site, n, previous):
    """Generate one five-step DAG. Independent branches rejoin before assembly."""
    oid = f"{site}-{n+1:02}"
    priority = rng.choices(["P0", "P1", "P2"], [47, 32, 21])[0]
    company = rng.choice(COMPANIES)
    order = dict(id=oid, standard="维标-"+oid, priority=priority, company=company,
                 equipment=f"{site}-设备{rng.randint(1,9)}", team=company+"作业组",
                 briefing=30 if rng.random()<0.74 else 0, steps=[])

    def step(sid, a, b, crew, duration=30, **fields):
        order["steps"].append(dict(id=sid, start=a, end=b, crew=crew, minutes=duration, **fields))

    step("拆卸", 1, 2, {"钳工": rng.choice([1, 1, 2])}, rng.choice([30, 30, 60]))
    step("检测", 2, 3, {rng.choice(["钳工", "电工"]): 1})
    if rng.random() < 0.25:
        step("自然等待", 2, 3, {}, 60, kind="wait")
    else:
        step("施焊", 2, 3, {"焊工": 1}, rng.choice([30, 60]), split=False,
             change=False, grades={"焊工": [rng.choice([1, 2, 2, 3]), 1]})
    step("装配", 3, 4, {"钳工": rng.choice([1, 2])}, rng.choice([30, 60, 60, 90]),
         split=rng.random() < 0.8, change=rng.random() < 0.7)
    step("试验", 4, 5, {"电工": 1})
    if previous and rng.random() < 0.16:
        source = rng.choice(previous)
        order["requires"] = [dict(at=2, order=source["id"], node=3)]
    return order


def _workers(rng, count, orders):
    standards = [o["standard"] for o in orders]
    workers, prior = [], []
    for i in range(count):
        wid = f"W{i+1:03}"
        main = rng.choices(ROLES, [50, 20, 30])[0]
        trades = {main: rng.choice([1, 2, 2, 3])}
        if rng.random() < 0.33:
            trades[rng.choice([r for r in ROLES if r != main])] = rng.choice([1, 2])
        start = rng.choice([420, 480, 600, 720, 840])
        # 两个四小时班段。班前、班后、午间只有明确许可的分钟可加班。
        normal = [[start, start+240], [start+360, start+600]]
        overtime = [[start-60,start], [start+240,start+360], [start+600,start+690]]
        w = dict(id=wid, company=rng.choice(COMPANIES), main=main, trades=trades,
                 normal=normal, overtime=overtime, history=rng.sample(standards, 10),
                 validity={t:[[0, rng.choice([900, 1140, 1440, 1500, 1500])]] for t in trades})
        if rng.random() < 0.15:
            t = start + rng.choice([120, 180, 240, 300])
            w["unavailable"] = [[t, t+60]]
        if start <= 480 and rng.random() < 0.65:
            plant, unit = rng.choice(SITES)
            prior.append(dict(order=f"日修-{wid}", worker=wid, step="已排作业", category="日修",
                              kind="work", trade=main, begin=start-60, finish=start,
                              plant=plant, unit=unit, equipment=f"{unit}-日修点", locked=True))
        workers.append(w)
    return workers, prior


def generate(seed=SEED):
    rng = Random(seed)
    plans = []
    for i,(plant,unit) in enumerate(SITES):
        plan = dict(plan=f"J{i+1}", plant=plant, unit=unit, begin=480+i*120, window=600,
                    delivery=30, restart=30, allow_night=i==3, orders=[])
        for n in range(25):
            plan["orders"].append(_order(rng,unit,n,plan["orders"]))
        plans.append(plan)
    workers, events = _workers(rng,180,[o for p in plans for o in p["orders"]])
    return dict(seed=seed,tick=30,min_segment=60,workers=workers,events=events,plans=plans,
                rules=dict(max_work=600,rest=480,rolling=780,transfer=[15,30,60],
                           handover=30,night=[[0,360],[1320,1440]]))


def scenarios():
    base = generate()
    focus = deepcopy(base)
    focus["plans"][2]["key_unit"] = True
    shortage = deepcopy(base)
    # 同批资格到期的压力测试。保留一名有效期最短的高级焊工，其他证书到首个停机点截止。
    welders = [w for w in shortage["workers"] if w["trades"].get("焊工", 0) >= 3]
    retained = min(welders, key=lambda w:w["validity"]["焊工"][0][1])
    start = min(p["begin"] for p in shortage["plans"])
    for w in welders:
        if w is not retained:
            w["validity"]["焊工"] = [[0, start]]
    return dict(base=base,focus=focus,shortage=shortage)


def qualification_bound(case):
    """Necessary condition, independent of the schedule produced by the heuristic."""
    orders,plans,steps,required,defects,*_ = prepare(case)
    if defects or not required <= orders.keys():
        raise ValueError("存在未核实的必做项目，不能用该项目集计算资格时长下界")
    demand = 0
    keys = []
    for (oid,sid),step in steps.items():
        grade,count = step.get("grades",{}).get("焊工",(0,0))
        if oid in required and grade>=3:
            demand += step["minutes"]*count
            keys.append([oid,sid])
    low = min(plans[o]["begin"] + plans[o]["delivery"] for o in required)
    high = max(plans[o]["begin"] + plans[o]["window"] - plans[o]["restart"] for o in required)
    capacity = {}
    for w in case["workers"]:
        if w["trades"].get("焊工",0)<3:
            continue
        # 上界只按证书有效分钟并集计算，连休息、其他任务和转场均未扣减。
        cursor, total = low,0
        for a,b in sorted(w.get("validity",{}).get("焊工",[[low,high]])):
            total += max(0,min(b,high)-max(a,cursor))
            cursor = max(cursor,b)
        if total:
            capacity[w["id"]] = total
    upper = sum(capacity.values())
    return dict(demand_minutes=demand,capacity_upper_bound=upper,eligible_minutes=capacity,
                minimum_shortfall=max(0,demand-upper),window=[low,high],required_steps=keys)


def _assert(condition,message):
    if not condition:
        raise ValueError(message)


def _stats(case,result):
    replayed = multistart.replay(case,result)
    _assert(replayed["ok"],str(replayed["errors"]))
    rows,briefings = result["rows"],result["briefings"]
    check = validate_dispatch(case,rows,briefings)
    _assert(check["ok"] and not check["defects"] and not check["timeline"]["warnings"],"原输入复核未通过")
    timeline = check["timeline"]
    staff = {w["id"]:w for w in case["workers"]}
    prior = sum(e["finish"]-e["begin"] for e in case["events"])
    for e in case["events"]:
        _assert(qualified(staff[e["worker"]],e["trade"],e["begin"],e["finish"]),"既有日修资格不符")
    orders = {o["id"]:o for p in case["plans"] for o in p["orders"]}
    plans = {o["id"]:p for p in case["plans"] for o in p["orders"]}
    selected = set(result["selected"])
    by_worker,plants = defaultdict(set),defaultdict(set)
    minutes = matched = 0
    for r in rows:
        oid = r["order"]
        for crew in r["crew"].values():
            for w in crew:
                by_worker[w].add(plans[oid]["plan"])
                plants[w].add(plans[oid]["plant"])
                minutes += r["finish"]-r["begin"]
                if orders[oid]["standard"] in staff[w]["history"]:
                    matched += r["finish"]-r["begin"]
    totals = timeline["totals"]
    _assert(minutes+prior==totals["work"],"在册作业和前序工时不一致")
    _assert(sum((b["finish"]-b["begin"])*len(b["workers"]) for b in briefings)==totals["briefing"],
            "集体交底人分钟不一致")
    travels = [e for e in timeline["events"] if e["kind"]=="transfer"]
    tier_minutes = Counter()
    for e in travels:
        tier_minutes[e["tier"]] += e["finish"]-e["begin"]
    _assert(sum(tier_minutes.values())==totals["transfer"],"转场明细与累计不一致")
    per_plan = {p["plan"]:sum(o["id"] in selected for o in p["orders"]) for p in case["plans"]}
    cross = {k:sorted(v) for k,v in by_worker.items() if len(v)>1}
    example = min(cross, key=lambda w:(-len(cross[w]),w)) if cross else None
    return dict(status=result["status"],best_strategy=result["best_strategy"],
                original_status=result["trial_log"][0]["status"],accepted=replayed["checked"],
                attempts=result["evaluated"],seconds=result["elapsed_seconds"],
                selected=len(selected),deferred=result["deferred"],required=len(result["required"]),
                by_priority=dict(Counter(orders[k]["priority"] for k in sorted(selected))),
                by_plan=per_plan,resume=result["resume"],assigned=len(by_worker),
                crossed_units=len(cross),crossed_plants=sum(len(v)>1 for v in plants.values()),
                example_worker=example,example_plans=cross.get(example,[]),
                borrowed=len({r["worker"] for r in result["borrowed"]}),
                work_minutes=minutes,history_matched_minutes=matched,prior_minutes=prior,
                briefing_groups=len(briefings),briefing_minutes=totals["briefing"],
                transfer_minutes=totals["transfer"],transfer_counts=dict(Counter(e["tier"] for e in travels)),
                transfer_by_tier=dict(tier_minutes),overtime_minutes=totals["overtime"],
                splits=check["splits"],replacements=check["replacements"],
                peak_round=max(r["peak_round"] for r in timeline["workers"].values()),
                peak_24=max(r["peak_24"] for r in timeline["workers"].values()))


def _summarize(inputs,results):
    case = inputs["base"]
    jobs = [o for p in case["plans"] for o in p["orders"]]
    stats = dict(plans=len(case["plans"]),orders=len(jobs),steps=sum(len(o["steps"]) for o in jobs),
                 workers=len(case["workers"]),prior_events=len(case["events"]),seed=case["seed"],
                 by_priority=dict(Counter(o["priority"] for o in jobs)),
                 dependencies=sum(len(o.get("requires",[])) for o in jobs),
                 multitrade=sum(len(w["trades"])>1 for w in case["workers"]))
    a = _stats(case,results["base"])
    b = _stats(inputs["focus"],results["focus"])
    diff = dict(added=sorted(set(a["deferred"])-set(b["deferred"])),
                removed=sorted(set(b["deferred"])-set(a["deferred"])),
                selected=b["selected"]-a["selected"],
                transfer_minutes=b["transfer_minutes"]-a["transfer_minutes"],
                overtime_minutes=b["overtime_minutes"]-a["overtime_minutes"],
                resume={k:b["resume"][k]-a["resume"][k] for k in a["resume"]})
    severe = inputs["shortage"]
    bound = qualification_bound(severe)
    _assert(bound["minimum_shortfall"]>0,"当前数据无法证明三级焊工资格时长不足")
    r = results["shortage"]
    _assert(r["input_signature"]==signature(severe) and r["status"]=="unknown"
            and not r["verified"] and r["best_attempt"] is None
            and not any(t["accepted"] for t in r["trial_log"]),"资格不足时不应给出推荐")
    reused = validate_dispatch(severe,results["base"]["rows"],results["base"]["briefings"])
    _assert(not reused["ok"] and any("资格" in e for e in reused["errors"]),"不应复用失效证照")
    return dict(ok=True,errors=[],input=stats,base=a,focus=b,delta=diff,
                shortage=dict(**bound,solver_status=r["status"],old_rows_rejected=not reused["ok"],
                              seconds=r["elapsed_seconds"]),optimality_proven=False)


def _read(path):
    return json.loads(path.read_text(encoding="utf8"))


def replay(target=TARGET):
    """Only load and verify witnesses and the independent shortage certificate. No solve or write."""
    try:
        root = Path(target)
        inputs,results = {},{}
        for name,c in scenarios().items():
            stored = _read(root/f"{name}.input.json")
            _assert(stored==c,f"{name} 输入与固定种子重建结果不一致")
            inputs[name],results[name] = stored,_read(root/f"{name}.result.json")
        summary = _summarize(inputs,results)
        _assert(summary==_read(root/"summary.json"),"重算指标与实测摘要不一致")
        return summary
    except (AttributeError,IndexError,KeyError,OSError,TypeError,ValueError) as exc:
        return dict(ok=False,errors=[str(exc)])


def run(target=TARGET):
    root = Path(target)
    inputs = scenarios()
    results = {name:multistart.solve(c) for name,c in inputs.items()}
    summary = _summarize(inputs,results)
    root.mkdir(parents=True,exist_ok=True)
    for name,c in inputs.items():
        (root/f"{name}.input.json").write_text(json.dumps(c,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        (root/f"{name}.result.json").write_text(json.dumps(results[name],ensure_ascii=False,
                                                          separators=(",",":"))+"\n",encoding="utf8")
    (root/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return summary


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description="共享人员池四机组联合试算")
    parser.add_argument("--replay",action="store_true",help="只复核留存结果，不求解、不写文件")
    args = parser.parse_args()
    output = replay() if args.replay else run()
    print(json.dumps(output,ensure_ascii=False,indent=2))
    raise SystemExit(0 if output["ok"] else 2)
