"""T03 固定模板的分层下界与可行排班。只对 make_case 生成的等时、同地点样例成立。"""
from collections import Counter
from math import ceil
from pathlib import Path
import json

from planner.intake import inspect_plan
from planner.timeline import audit_rows
from planner.verify import check_schedule

# 所有人员单工种。每步同时使用一组 4 人，五步串行，跨工序允许重新分工。
ROSTER = {"钳工": 70, "焊工": 38, "电工": 42}
CREW = {"钳工": 2, "焊工": 1, "电工": 1}
TICK = 30
LENGTH = 5
BASE_WINDOW = 630  # 07:30 停机至 18:00 复机，含交付和恢复各半小时。
NORMAL = [[30, 270], [390, 630], [1470, 1710], [1830, 2070]]
EXTRA = [[630, 810]]  # 只在延长且允许加班的对照情景中启用。
TIERS = ("P0", "P1", "P2")


def _worker(trade, index, simulated=False):
    prefix = "增援" if simulated else "在册"
    return dict(id=f"{prefix}-{trade}-{index:03d}", trades={trade: 2}, main=trade,
                simulated=simulated, normal=[x[:] for x in NORMAL],
                available=[x[:] for x in NORMAL], overtime=[])


def make_case():
    workers = [_worker(t, i + 1) for t, count in ROSTER.items() for i in range(count)]
    orders = []
    for i in range(1, 151):
        # 低等级前置整单保留，实际只需其第一个节点间工序完成即可开始后续单。
        priority = "P2" if i <= 3 or i > 120 else "P0" if i <= 90 else "P1"
        links = [dict(order=f"O{i-87:03d}", at=1, node=2)] if 88 <= i <= 90 else []
        steps = [dict(id=str(j), start=j, end=j + 1, minutes=TICK, split=False,
                      change=False, crew=CREW.copy(), grades={"焊工": [2, 1]})
                 for j in range(1, LENGTH + 1)]
        orders.append(dict(id=f"O{i:03d}", standard=f"S{i:03d}", priority=priority,
                           equipment="共用作业区设备", requires=links, steps=steps))
    return dict(plan="T03-分层示例", unit="冷轧模拟机组", plant="示例厂", orders=orders,
                start_minute=450, tick=TICK, window=BASE_WINDOW, delivery=30, restart=30,
                allow_night=False, workers=workers, overtime=[],
                rules=dict(max_work=660, rolling=660, rest=480, transfer=[10, 20, 30],
                           night=[[0, 360], [1320, 1440]]))


def _scope(base, tier):
    by_id = {o["id"]: o for o in base["orders"]}
    ids = {oid for oid, o in by_id.items() if o["priority"] <= tier}
    queue = list(ids)
    while queue:
        oid = queue.pop()
        for link in by_id[oid]["requires"]:
            if link["order"] not in ids:
                ids.add(link["order"])
                queue.append(link["order"])
    return [by_id[oid] for oid in sorted(ids)]


def _slots(base, mode):
    intervals = NORMAL + (EXTRA if mode == "adjusted" else [])
    stop = base["window"] - base["restart"] if mode in ("support", "select") else NORMAL[-1][1]
    return [t for a, b in sorted(intervals)
            for t in range(max(a, base["delivery"]), min(b, stop) - TICK + 1, TICK)]


def _capacity(numbers):
    return min(numbers[t] // n for t, n in CREW.items())


def _bounds(base, orders):
    available = len(_slots(base, "support"))
    tasks = sum(len(o["steps"]) for o in orders)
    # 工作量 ÷ 单人最大服务量。只有每人均能做满且工种不可互换时才能直接相加。
    needed = {t: ceil(tasks * n / available) for t, n in CREW.items()}
    gaps = {t: max(0, needed[t] - ROSTER[t]) for t in CREW}
    # 任意空闲时间安排都不能让在册人员在同一时刻做超过 groups 道工序。
    groups = _capacity(ROSTER)
    min_slots = ceil(tasks / groups)
    return dict(orders=len(orders), steps=tasks, original_slots=available,
                people_by_trade=needed, people_lower_bound=sum(needed.values()),
                added_by_trade=gaps, added_lower_bound=sum(gaps.values()),
                added_minutes_lower_bound=sum(max(0, tasks * n - available * ROSTER[t])
                                              for t, n in CREW.items()) * TICK,
                simultaneous_capacity=groups, slots_lower_bound=min_slots)


def _staff(base, mode, bounds):
    workers = base["workers"][:]
    if mode == "support":
        for trade, count in bounds["added_by_trade"].items():
            workers.extend(_worker(trade, i + 1, simulated=True) for i in range(count))
        groups = _capacity(bounds["people_by_trade"])
    else:
        groups = bounds["simultaneous_capacity"]
    if mode == "adjusted":
        workers = [dict(w, available=sorted(w["available"] + EXTRA), overtime=EXTRA)
                   for w in workers]
    # 每种工种先取原有人选，后用模拟人，名单不会跨组重复。
    ids = {t: [w["id"] for w in workers if t in w["trades"]] for t in CREW}
    return workers, [{t: ids[t][k * n:(k + 1) * n] for t, n in CREW.items()}
                     for k in range(groups)]


def _support_periods(workers, rows):
    intervals = {w["id"]: [] for w in workers if w["simulated"]}
    for r in rows:
        for group in r["crew"].values():
            for uid in group:
                if uid not in intervals:
                    continue
                periods = intervals[uid]
                if periods and periods[-1][1] == r["begin"]:
                    periods[-1][1] = r["finish"]
                else:
                    periods.append([r["begin"], r["finish"]])
    return [dict(worker=w["id"], trade=w["main"], periods=intervals[w["id"]])
            for w in workers if w["simulated"] and intervals[w["id"]]]


def _witness(base, orders, mode, bounds):
    workers, groups = _staff(base, mode, bounds)
    slots = _slots(base, mode)
    fixed = mode in ("support", "select")
    limit = BASE_WINDOW if fixed else slots[bounds["slots_lower_bound"] - 1] + TICK + base["restart"]
    plan = dict(base, orders=orders, window=limit, workers=workers,
                overtime=EXTRA if mode == "adjusted" else [])
    rows = []
    # 先铺满各单第 1 道，再分配第 2 道，以此类推。节点与资源合法性独立复算。
    for k in range(LENGTH):
        for order in orders:
            slot, lane = divmod(len(rows), len(groups))
            start = slots[slot]
            rows.append(dict(order=order["id"], step=order["steps"][k]["id"],
                             begin=start, finish=start + TICK, crew=groups[lane].copy()))

    ids = {o["id"] for o in orders}
    errors = check_schedule(plan, rows, required=ids)
    audit = audit_rows(plan, rows)
    if errors or not audit["ok"] or audit["warnings"]:
        raise AssertionError((errors[:3], audit["errors"][:3], audit["warnings"][:3]))
    used = {uid for r in rows for group in r["crew"].values() for uid in group}
    support = _support_periods(workers, rows)
    minutes = sum(b - a for w in support for a, b in w["periods"])
    resume = max(r["finish"] for r in rows) + plan["restart"]
    if mode == "support" and (len(used), len(support), minutes) != (
            bounds["people_lower_bound"], bounds["added_lower_bound"],
            bounds["added_minutes_lower_bound"]):
        raise AssertionError("固定窗口见证未达到下界")
    if not fixed and resume != limit:
        raise AssertionError("原人员见证未达到复机下界")
    metrics = dict(mode=mode, verified=True, people=len(used),
                   added=len(support), added_minutes=minutes, resume=resume,
                   extension=max(0, resume - BASE_WINDOW),
                   overtime=audit["totals"]["overtime"],
                   max_round=max(w["peak_round"] for w in audit["workers"].values()),
                   max_24=max(w["peak_24"] for w in audit["workers"].values()))
    return dict(plan=plan, rows=rows, support=support, summary=metrics)

def measure():
    """从同一原始样例独立构造每层三套方案，另算固定人员和窗口时可承接的组合。"""
    base = make_case()
    original = inspect_plan(base)
    if original["errors"]:
        raise AssertionError(original["errors"][:2])
    files = {"T03": base}
    report = dict(scope="同设备、单工种、统一日历、等长工序的结构化合成例，仅在此范围验证下界。",
                  roster=ROSTER.copy(), window=BASE_WINDOW, start_minute=base["start_minute"],
                  tiers=[])
    for tier in TIERS:
        orders = _scope(base, tier)
        bounds = _bounds(base, orders)
        raw = {o["id"] for o in orders if o["priority"] <= tier}
        extra = sorted(o["id"] for o in orders if o["id"] not in raw)
        item = dict(scope=tier, extra_prerequisites=extra, bounds=bounds)
        for mode in ("support", "normal", "adjusted"):
            result = _witness(base, orders, mode, bounds)
            files[f"{tier}-{mode}"] = result
            item[mode] = result["summary"]
        report["tiers"].append(item)

    # 原窗口共 35 × 15 个工序岗位，5 道为一整单。P0 的 3 张 P2 必要前置先扣除。
    maximum = _capacity(ROSTER) * len(_slots(base, "select")) // LENGTH
    must = set(original["required"])
    optional = [o for o in sorted(base["orders"], key=lambda o: o["priority"]) if o["id"] not in must]
    chosen = must | {o["id"] for o in optional[:maximum - len(must)]}
    orders = [o for o in base["orders"] if o["id"] in chosen]
    if len(orders) != maximum or not must <= chosen:
        raise AssertionError("原窗口选择未达到满载上界或遗漏必要前置")
    selected = _witness(base, orders, "select", _bounds(base, orders))
    files["select"] = selected
    report["selection"] = dict(capacity_upper_bound=maximum,
                               counts=dict(Counter(o["priority"] for o in orders)),
                               selected=sorted(chosen),
                               deferred=[o["id"] for o in base["orders"] if o["id"] not in chosen],
                               **selected["summary"])
    files["summary"] = report
    return files


def main():
    folder = Path(__file__).resolve().parents[1] / "results" / "tiered"
    folder.mkdir(parents=True, exist_ok=True)
    files = measure()
    for key, obj in files.items():
        data = json.dumps(obj, ensure_ascii=False, indent=2 if key == "summary" else None)
        (folder / f"{key}.json").write_text(data + "\n", encoding="utf-8")
    for item in files["summary"]["tiers"]:
        print(item["scope"], "单量", item["bounds"]["orders"],
              "固定窗口至少", item["support"]["people"], "人，增援", item["support"]["added"],
              "人，原人延长", item["normal"]["extension"], "分钟，调整加班后延长",
              item["adjusted"]["extension"], "分钟")
    print("原窗口原人数最多实施", files["summary"]["selection"]["counts"])


if __name__ == "__main__":
    main()
