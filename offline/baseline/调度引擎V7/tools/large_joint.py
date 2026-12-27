"""Single-process dispatch load tests. Run python -B -X utf8 -m tools.large_joint.

The input deliberately contains isolated responsibility groups sharing one certified
inspector per pair. All work intervals are produced by planner.dispatch.dispatch.
No proof of optimality or general partitioner is claimed.
"""

from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
from time import perf_counter

from planner.dispatch import dispatch, validate_dispatch

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "results" / "large_joint"
UNITS = (("冷轧", "酸轧"), ("冷轧", "镀锌"), ("热轧", "粗轧"), ("炼钢", "连铸"))


def _operation(key, start, end, crew, duration=30, **conditions):
    return dict(id=str(key), start=start, end=end, minutes=duration, crew=crew, **conditions)


def _group(pair, side, plan):
    """Five orders with an actual AND join, dependency, interruption, handover and night job."""
    prefix = f"G{pair+1:03d}-{side+1}"
    company = f"检修{1+(pair+side)%3}"
    device = lambda key: f"{prefix}-设备{key}"
    team = prefix + "-班"
    standards = [f"标-{prefix}-{key}" for key in "ABCDE"]
    orders, workers = [], []

    def job(key, steps, *, briefing=0, priority="P0", **attrs):
        assert len(steps) == 5
        idx = "ABCDE".index(key)
        orders.append(dict(id=prefix+key, standard=standards[idx], priority=priority,
                           company=company, team=team, equipment=device(key), briefing=briefing,
                           steps=steps, pool=pair, side=side, **attrs))

    job("A", [_operation(1, 1, 2, {"钳工":2}, grades={"钳工":[3,1]}),
              _operation(2, 1, 2, {"焊工":1}),
              _operation(3, 2, 3, {"电工":1}),
              _operation(4, 3, 4, {}, duration=30*(1+(pair+side)%2), kind="wait"),
              _operation(5, 4, 5, {"钳工":1})], briefing=30)
    job("B", [_operation(1, 1, 2, {"钳工":1}),
              _operation(2, 2, 3, {"焊工":1}),
              _operation(3, 3, 4, {"钳工":1}),
              _operation(4, 4, 5, {"电工":1}),
              _operation(5, 5, 6, {"钳工":1})], briefing=30,
        requires=[dict(at=1, order=prefix+"A", node=2)])
    # One pair in five has a naturally staggered release. It need not be re-optimized.
    release = 750 if side == 1 and pair % 5 == 0 else 600
    job("C", [_operation(1, 1, 2, {"振动检测":1}, duration=120, earliest=release,
                         split=True, change=False),
              _operation(2, 2, 3, {"无损检测":1}, duration=60 if pair%4 == 0 else 30,
                         grades={"无损检测":[3,1]}),
              _operation(3, 3, 4, {"电工":1}),
              _operation(4, 4, 5, {"钳工":1}),
              _operation(5, 5, 6, {"焊工":1})])
    job("D", [_operation(1, 1, 2, {"仪表工":1}, duration=180 if pair%3 == 0 else 150,
                         earliest=870+30*(pair%2),
                         split=False, change=True),
              _operation(2, 2, 3, {"装配工":2}),
              _operation(3, 3, 4, {"仪表工":1}),
              _operation(4, 4, 5, {}, kind="wait"),
              _operation(5, 5, 6, {"装配工":1})], priority="P1")
    job("E", [_operation(i, i, i+1, {"装配工":1}, **({"earliest": 1260} if i == 1 else {}))
              for i in range(1, 6)], priority="P2")
    duties = [("钳工",3), ("钳工",1), ("焊工",2), ("电工",2), ("振动检测",2),
              ("仪表工",2), ("仪表工",2), ("装配工",2), ("装配工",2)]
    for i, (trade, level) in enumerate(duties):
        late = i >= 6
        normal = [[930,1380]] if late else [[420,960 if i == 5 else 1020]]
        name = "晚班" if late else "早班"
        w = dict(id=f"{prefix}-W{i+1}", pool=pair, side=side, company=company,
                 main=trade, trades={trade:level}, history=standards[:],
                 shifts={name:normal}, shift=name, overtime=[[1380,1410]] if late else [])
        if i == 4:
            w["unavailable"] = [[660,720]]
        if i == 2:
            w["validity"] = {"焊工":[[420,1020]]}
        workers.append(w)
    history = dict(worker=workers[0]["id"], begin=420, finish=480, order=f"{prefix}-日修",
                   kind="work", trade="钳工", equipment=device("A"),
                   plant=plan["plant"], unit=plan["unit"])
    return orders, workers, history


def generate(orders):
    """Every ten work orders add two crews, one shared specialist and one reserve."""
    if type(orders) is not int or orders < 10 or orders % 10:
        raise ValueError("扩容样例须为正整十张委托单")
    plans = [dict(plan=f"P{i+1}", plant=plant, unit=unit, allow_night=True,
                  begin=480, delivery=30, restart=30, window=960, orders=[])
             for i, (plant,unit) in enumerate(UNITS)]
    workers, events = [], []
    for pair in range(orders//10):
        for side in (0,1):
            p = plans[(pair%2)*2 + side]
            jobs, local, event = _group(pair, side, p)
            p["orders"].extend(jobs)
            workers.extend(local)
            events.append(event)
        for kind, reserve in (("共享", False), ("保驾", True)):
            workers.append(dict(id=f"G{pair+1:03d}-{kind}", pool=pair, side=None,
                                reserve=reserve, company="检测中心", main="无损检测",
                                trades={"无损检测":3}, normal=[[480,1020]],
                                validity={"无损检测":[[480,1020]]}))
    return dict(tick=30, min_segment=60, workers=workers, events=events,
                plans=[p for p in plans if p["orders"]],
                rules=dict(max_work=540, rest=480, rolling=660, transfer=[15,30,60],
                           handover=30, night=[[0,360],[1320,1440]]))


def _partitions(case):
    """The fixture explicitly supplies the closed set of workers for each responsibility pair."""
    pools = {}
    seen = {}
    for w in case["workers"]:
        pool = pools.setdefault(w["pool"], dict(case, plans=[], events=[], workers=[]))
        pool["workers"].append(w)
        if w["id"] in seen:
            raise ValueError("人员跨责任组重复登记")
        seen[w["id"]] = w["pool"]
    for event in case["events"]:
        pools[seen[event["worker"]]]["events"].append(event)
    for plan in case["plans"]:
        local = defaultdict(list)
        for order in plan["orders"]:
            local[order["pool"]].append(order)
        for key, orders in local.items():
            pools[key]["plans"].append(dict(plan, orders=orders))
    return list(pools.values())


def _single(case, side):
    workers = [w for w in case["workers"] if w["side"] in (side,None)]
    ids = {w["id"] for w in workers}
    plans = []
    for p in case["plans"]:
        orders = [o for o in p["orders"] if o["side"] == side]
        if orders:
            plans.append(dict(p, orders=orders))
    return dict(case, workers=workers, plans=plans, events=[e for e in case["events"] if e["worker"] in ids])


def _dispatch(case):
    result = dispatch(case, scope="company")
    if (result.get("status") != "feasible" or result.get("verified") is not True
            or result.get("deferred") or result.get("timeline", {}).get("warnings")):
        raise ValueError("当前构造未覆盖全部清单 " + str({k:result.get(k) for k in
                         ("status","message","errors","defects","deferred")}))
    return result["rows"], result["briefings"]


def audit(case, rows, briefings):
    result = validate_dispatch(case, rows, briefings)
    requested = {o["id"]:o["pool"] for p in case["plans"] for o in p["orders"]}
    workers = {w["id"]: w["pool"] for w in case["workers"]}
    missing = requested.keys() - {r["order"] for r in rows}
    if missing:
        result["errors"].append(f"扩容固定清单有 {len(missing)} 张未排单")
    for row in rows:
        for crew in row["crew"].values():
            if any(workers.get(wid) != requested.get(row["order"]) for wid in crew):
                result["errors"].append(f"{row['order']} 存在责任组外人员")
    result["ok"] = not (result["errors"] or result["defects"] or result["timeline"]["warnings"])
    return result


def search(case):
    """Independent first passes, then joint dispatch only for conflicting pairs."""
    started = perf_counter()
    rows, briefings, records = [], [], []
    independent_seconds = conflict_seconds = 0.0
    calls = conflicts = 0
    for pool in _partitions(case):
        t = perf_counter()
        initial, talks = [], []
        for side in (0,1):
            r, b = _dispatch(_single(pool, side))
            calls += 1
            initial.extend(r)
            talks.extend(b)
        check = audit(pool, initial, talks)
        independent_seconds += perf_counter() - t
        stats = dict(pool=pool["workers"][0]["pool"], initial_accepted=check["ok"],
                     initial_errors=check["errors"][:2])
        if check["ok"]:
            final, final_talks = initial, talks
        else:
            conflicts += 1
            t = perf_counter()
            final, final_talks = _dispatch(pool)
            calls += 1
            conflict_seconds += perf_counter() - t
        rows.extend(final)
        briefings.extend(final_talks)
        records.append(stats)
    t = perf_counter()
    checked = audit(case, rows, briefings)
    if not checked["ok"]:
        raise ValueError(f"全局复核失败 {checked['errors'][:2]}")
    audit_seconds = perf_counter() - t
    timeline = checked["timeline"]
    totals = timeline["totals"]
    actual_staff = {wid for row in rows for crew in row["crew"].values() for wid in crew}
    transfers = Counter()
    for event in timeline["events"]:
        if event["kind"] == "transfer":
            transfers[event["tier"]] += event["minutes"]
    summary = dict(status="feasible", verified=True, optimality_proven=False,
                   orders=sum(len(p["orders"]) for p in case["plans"]), workers=len(case["workers"]),
                   steps=sum(len(o["steps"]) for p in case["plans"] for o in p["orders"]),
                   plans=len(case["plans"]), dispatch_calls=calls, conflict_pairs=conflicts,
                   elapsed_seconds=round(perf_counter()-started, 4),
                   independent_seconds=round(independent_seconds, 4),
                   conflict_seconds=round(conflict_seconds, 4), audit_seconds=round(audit_seconds, 4),
                   crew_count=len(records)*2, assigned_workers=len(actual_staff), history_events=len(case["events"]),
                   output_rows=len(rows), briefings=len(briefings),
                   briefing_minutes=totals["briefing"], splits=checked["splits"], replacements=checked["replacements"],
                   transfer_minutes=totals["transfer"], transfer_by_tier=dict(transfers),
                   overtime_minutes=totals["overtime"], night_minutes=totals["night"],
                   peak_work=max(w["peak_round"] for w in timeline["workers"].values()),
                   peak_24=max(w["peak_24"] for w in timeline["workers"].values()))
    return dict(summary=summary, rows=rows, briefings=briefings, groups=records)


def _negative_checks(case, result):
    reduced = deepcopy(case)
    reduced["rules"]["max_work"] = result["summary"]["peak_work"] - 1
    blocked = audit(reduced, result["rows"], result["briefings"])
    uncovered = audit(case, result["rows"], result["briefings"][1:])
    if blocked["ok"] or uncovered["ok"]:
        raise AssertionError("工时越界或交底缺失未被全局复核拒绝")
    return dict(over_limit=blocked["errors"][:1], missing_briefing=uncovered["errors"][:1])


def _save(path, record):
    path.write_text(json.dumps(record, ensure_ascii=False, separators=(",",":"))+"\n", encoding="utf8")


def main():
    TARGET.mkdir(parents=True, exist_ok=True)
    report = dict(status="passed", processes=1, cases=[],
                  scope="四机组、成对责任班组，先独立排、冲突组联排再全局复核。结构化合成试验，不证明最优性。")
    for n in (500,1000):
        case = generate(n)
        result = search(case)
        summary = result["summary"]
        summary["negative_checks"] = _negative_checks(case, result)
        summary.update(input=f"input_{n}.json", solution=f"solution_{n}.json")
        _save(TARGET/summary["input"], case)
        _save(TARGET/summary["solution"], result)
        report["cases"].append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    (TARGET/"summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
