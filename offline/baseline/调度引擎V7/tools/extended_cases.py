"""T05–T07 可复算合成场景。定型班组、五工序模板的构造性可行排班，非通用最优解。"""
from __future__ import annotations

import json
import os
import platform
from collections import Counter, defaultdict
from copy import deepcopy
from graphlib import TopologicalSorter
from pathlib import Path
from random import Random
from time import perf_counter

from planner.timeline import audit_timeline
from planner.verify import check_schedule


# 每日批数、天数、各机组每批的项目数、人员池规模。
SIZES = {
    "T05": (3, 8, [90], 450),
    "T06": (2, 1, [170, 80, 70, 60], 2000),
    "T07": (3, 1, [33] * 12, 2000),
}
DAY, START = 1440, 450  # 首日 07:30 停机，半小时后可开始检修
F, W, E = "钳工", "焊工", "电工"
SEED = 702027


def _steps(rng):
    """第 2、3 道工序并行，汇合后执行第 4 道。所有工序都不拆分。"""
    spec = [
        (1, 2, 30, {F: 3, W: 1, E: 1}),
        (2, 3, 30, {F: 2, W: 1}),
        (2, 3, 30, {F: 1, E: 1}),
        (3, 4, rng.choice((30, 60)), {F: 3, W: 1, E: 1}),
        (4, 5, 30, {F: 3, W: 1, E: 1}),
    ]
    return [dict(id=str(i), start=a, end=b, minutes=n, crew=crew, split=False, change=False,
                 grades={F: [2, 1]} if crew[F] >= 2 else {})
            for i, (a, b, n, crew) in enumerate(spec, 1)]


def _group(index, unit, company, late, days):
    regular = []
    overtime = []
    available = []
    for day in range(days):
        a = day * DAY + (870 if late else 480)  # 14:30 或 08:00
        regular.extend([[a, a + 240], [a + 360, a + 600]])
        overtime.append([a + 240, a + 360])
        available.append([a, a + 600])
    for pos, trade in enumerate((F, F, F, W, E)):
        yield dict(id=f"W{5 * index + pos + 1:04d}", main=trade,
                   trades={trade: 2 if pos == 0 else 1}, team=f"G{index + 1:03d}",
                   company=company, home_unit=unit, normal=regular,
                   available=available, overtime=overtime)


def make_case(code: str) -> dict:
    """返回包含全年修或同期机组的完整需求，时间为首日零点起的绝对分钟。"""
    if code not in SIZES:
        raise ValueError("仅支持 T05、T06、T07")
    rounds, days, loads, workforce = SIZES[code]
    seed = SEED + int(code[1:])
    rng = Random(seed)
    plans, workers = [], []
    for u, size in enumerate(loads):
        unit = f"U{u+1:02d}"
        company = f"C{u % 3 + 1}"
        orders = []
        plan = dict(plan=f"{code}-{unit}", unit=unit, plant=f"P{u//2+1}",
                    category="年修" if days > 1 else "定修", begin=START,
                    window=days * DAY if days > 1 else 960, delivery=30,
                    restart=30, allow_night=True, orders=orders)
        for i in range(size):
            workers.extend(_group(len(workers) // 5, unit, company, i % 2, days))
        previous = []
        for batch in range(rounds * days):
            current = []
            for i in range(size):
                serial = f"{unit}-{batch:02d}-{i:03d}"
                links = []
                if previous:
                    links.append(dict(at=1, order=previous[i], node=5))
                    if i % 7 == 0:
                        links.append(dict(at=1, order=previous[(i + 2) % size], node=5))
                # 每天首尾回到原设备，次日第一次到场不产生跨日转场。
                equipment = f"{unit}-D{i:03d}-{batch % rounds % 2}"
                orders.append(dict(id=f"O{serial}", standard=f"S{serial}", equipment=equipment,
                                   priority=rng.choice(("P0", "P0", "P1", "P2")), company=company,
                                   requires=links, steps=_steps(rng)))
                current.append(orders[-1]["id"])
            previous = current
        rng.shuffle(orders)
        plans.append(plan)
    # 额外五人组可用但未固定负责上述机组，不强制把他们计入施工人数。
    while len(workers) < workforce:
        workers.extend(_group(len(workers) // 5, None, "C3", False, days))
    rng.shuffle(workers)
    return dict(code=code, seed=seed, tick=30, min_segment=30, rounds_per_day=rounds,
                rules=dict(max_work=540, rest=480, rolling=600,
                           transfer=[10, 20, 30], night=[[0, 360], [1320, 1440]]),
                plans=plans, workers=workers)


def _waves(plan):
    """由前置单拓扑分层，不读取输入行号或把已排工序写回需求。"""
    items = {o["id"]: o for o in plan["orders"]}
    dag = TopologicalSorter({oid: {r["order"] for r in o["requires"]}
                             for oid, o in items.items()})
    dag.prepare()
    while dag.is_active():
        ready = sorted(dag.get_ready())
        yield [items[oid] for oid in ready]
        dag.done(*ready)


def _schedule_order(order, crew, start):
    # 同起点的两道工序分用同一五人组，按要求把高级钳工给两人钳工岗位。
    starts = {1: start}
    for step in order["steps"]:
        at = starts[step["start"]]
        finish = at + step["minutes"]
        assigned = {}
        for trade, n in step["crew"].items():
            ids = crew[trade]
            assigned[trade] = ids[-n:] if trade == F and n == 1 else ids[:n]
        yield dict(order=order["id"], step=step["id"], begin=at, finish=finish, crew=assigned)
        node = step["end"]
        starts[node] = max(finish, starts.get(node, finish))


def construct(case):
    """仅适用于本文件的工序模板。中间批次每个机组的前四组改由相邻机组支援。"""
    waves = [list(_waves(plan)) for plan in case["plans"]]
    groups = defaultdict(lambda: defaultdict(list))
    homes = defaultdict(set)
    clock = {}
    for worker in sorted(case["workers"], key=lambda w: (-w["trades"][w["main"]], w["id"])):
        team = worker["team"]
        groups[team][worker["main"]].append(worker["id"])
        homes[worker["home_unit"]].add(team)
        clock[team] = worker["normal"][0][0]
    rosters = [sorted(homes[p["unit"]]) for p in case["plans"]]
    rows = []
    for depth in range(len(waves[0])):
        day, pos = divmod(depth, case["rounds_per_day"])
        for i, layers in enumerate(waves):
            orders = layers[depth]
            if len(orders) != len(rosters[i]):
                raise ValueError("当前批次数量不符合定型班组构造条件")
            for j, order in enumerate(orders):
                source = (i - 1) % len(waves) if pos == 1 and j < 4 else i
                team = rosters[source][j]
                start = day * DAY + clock[team] + pos * 180
                rows.extend(_schedule_order(order, groups[team], start))
    return rows


def _coverage(case, rows):
    """与构造器独立，按原始单号、工序号查覆盖，再逐机组校验维标和依赖。"""
    errors = []
    expected = Counter()
    lookup = {}
    for p in case["plans"]:
        for o in p["orders"]:
            oid = o["id"]
            if oid in lookup:
                errors.append(f"重复单号 {oid}")
            lookup[oid] = p, o
            expected.update((oid, s["id"]) for s in o["steps"])
    actual = Counter((r["order"], r["step"]) for r in rows)
    for key in sorted(set(expected) | set(actual)):
        if expected[key] != 1 or actual[key] != 1:
            errors.append(f"覆盖异常 {key} 需求 {expected[key]} 排入 {actual[key]}")
    by_plan = defaultdict(list)
    for row in rows:
        if row["order"] in lookup:
            p = lookup[row["order"]][0]
            by_plan[p["plan"]].append(dict(row, begin=row["begin"] - p["begin"],
                                           finish=row["finish"] - p["begin"]))
    for p in case["plans"]:
        workers = [dict(w, available=[[a - p["begin"], b - p["begin"]] for a, b in w["available"]])
                   for w in case["workers"]]
        local = dict(p, tick=case["tick"], workers=workers)
        errors.extend(check_schedule(local, by_plan[p["plan"]], required={o["id"] for o in p["orders"]}))
    return errors, lookup


def _events(rows, lookup):
    for row in rows:
        if row["order"] not in lookup:
            continue
        plan, order = lookup[row["order"]]
        for trade, ids in row["crew"].items():
            for wid in ids:
                yield dict(worker=wid, order=row["order"], step=row["step"], trade=trade,
                           begin=row["begin"], finish=row["finish"], plant=plan["plant"],
                           unit=plan["unit"], equipment=order["equipment"],
                           allow_night=plan["allow_night"])


def verify(case, rows):
    """在统一时间轴补算真实转场，再对照工时、休息、可用区间、夜间、加班许可。"""
    errors, lookup = _coverage(case, rows)
    timeline = audit_timeline(dict(workers=case["workers"], rules=case["rules"],
                                   events=list(_events(rows, lookup))))
    errors.extend(timeline["errors"])
    warnings = timeline["warnings"]
    return dict(verified=not errors and not warnings, errors=errors, warnings=warnings,
                timeline=timeline)

def _counterexamples(case, rows):
    """刻意删一道工序、提前到汇合前、重复占用一人，分别验证对应检查。"""
    missing = rows[1:]
    order_end = next(r for r in rows if r["order"] == rows[0]["order"] and r["step"] == "4")
    early = list(rows)
    early[rows.index(order_end)] = dict(order_end, begin=order_end["begin"] - 30,
                                       finish=order_end["finish"] - 30)
    probes = {}
    for tag, broken, expected in (("missing", missing, "覆盖异常"), ("early", early, "前置")):
        errors, _ = _coverage(case, broken)
        probes[tag] = next((e for e in errors if expected in e), None)

    lookup = {o["id"]: (p, o) for p in case["plans"] for o in p["orders"]}
    first = rows[0]
    target = next(i for i, row in enumerate(rows) if row["begin"] == first["begin"]
                  and row["step"] == first["step"] and row["order"] != first["order"]
                  and (len(case["plans"]) == 1 or lookup[first["order"]][0] is not lookup[row["order"]][0]))
    double = list(rows)
    double[target] = deepcopy(rows[target])
    double[target]["crew"][F][0] = first["crew"][F][0]
    check = audit_timeline(dict(workers=case["workers"], rules=case["rules"],
                                events=list(_events(double, lookup))))
    probes["double_assignment"] = next((e for e in check["errors"] if "OVERLAP" in e), None)
    return probes


def _stats(case, rows, result):
    audit = result["timeline"]
    days, units, people = defaultdict(set), defaultdict(set), set()
    travel = Counter()
    for event in audit["events"]:
        if event["kind"] == "transfer":
            travel[event["tier"]] += event["minutes"]
        if event["kind"] != "work":
            continue
        wid = event["worker"]
        people.add(wid)
        units[event["unit"]].add(wid)
        for day in range(event["begin"] // DAY, (event["finish"] - 1) // DAY + 1):
            days[day].add(wid)
    ends = {p["plan"]: p["begin"] for p in case["plans"]}
    lookup = {o["id"]: p for p in case["plans"] for o in p["orders"]}
    for r in rows:
        p = lookup[r["order"]]
        ends[p["plan"]] = max(ends[p["plan"]], r["finish"] + p["restart"])
    plans = [dict(plan=p["plan"], orders=len(p["orders"]), people=len(units[p["unit"]]),
                  resume=ends[p["plan"]], deadline=p["begin"] + p["window"])
             for p in case["plans"]]
    return dict(code=case["code"], seed=case["seed"], plans=plans, pool=len(case["workers"]),
                orders=len(lookup), steps=sum(len(o["steps"]) for p in case["plans"] for o in p["orders"]),
                scheduled_rows=len(rows), participants=len(people),
                daily=[len(days[i]) for i in sorted(days)],
                peak_actual=max((c["construction"] for c in audit["curves"]), default=0),
                peak_occupied=max((c["occupied"] for c in audit["curves"]), default=0),
                peak_round=max((w["peak_round"] for w in audit["workers"].values()), default=0),
                peak_24=max((w["peak_24"] for w in audit["workers"].values()), default=0),
                totals=audit["totals"], transfer_minutes=dict(travel), verified=result["verified"],
                errors=result["errors"], warnings=result["warnings"])


def _write(path, data, indent=None):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=indent,
                               separators=(",", ":") if not indent else None) + "\n",
                    encoding="utf-8")


def run(code, folder):
    start = perf_counter()
    case = make_case(code)
    generated = perf_counter()
    rows = construct(case)
    built = perf_counter()
    result = verify(case, rows)
    audited = perf_counter()
    probes = _counterexamples(case, rows)
    tested = perf_counter()
    summary = _stats(case, rows, result)
    summary["negative_rejections"] = probes
    summary["seconds"] = dict(generate=round(generated - start, 6),
                              construct=round(built - generated, 6),
                              audit=round(audited - built, 6),
                              negative_checks=round(tested - audited, 6))
    if not result["verified"] or not all(probes.values()):
        raise RuntimeError(f"{code} 正例或反例校验未达预期 {result['errors'][:5]} {probes}")
    _write(folder / f"{code}.json", case)
    _write(folder / f"{code}-result.json", dict(status="feasible", method="template_construction",
                                                rows=rows, curves=result["timeline"]["curves"],
                                                summary=summary))
    return summary


def main():
    folder = Path(__file__).resolve().parents[1] / "results" / "extended"
    folder.mkdir(exist_ok=True, parents=True)
    report = dict(method="定型班组构造与独立校验，未做全局优化，非现场实绩",
                  python=platform.python_version(), system=platform.platform(),
                  cpu=platform.processor(), logical_cpus=os.cpu_count(), cases=[])
    for code in SIZES:
        summary = run(code, folder)
        report["cases"].append(summary)
        print(code, summary["orders"], summary["steps"], summary["daily"], summary["seconds"])
    _write(folder / "summary.json", report, indent=2)


if __name__ == "__main__":
    main()
