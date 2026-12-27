"""T04 固定批次独立验收。只读取原输入和历史承接单号，不依赖引擎的判断或指标。"""
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "调度引擎V8.2/班表示例/T04/原输入.json"
HISTORY = ROOT / "调度引擎V8.1/runs/day/T04-v81.json.gz"


def _load():
    data = json.loads(SOURCE.read_text(encoding="utf-8-sig"))
    with gzip.open(HISTORY, "rt", encoding="utf-8") as file:
        history = json.load(file)
    snapshot = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if hashlib.sha256(snapshot.encode()).hexdigest() != history["input"]:
        raise ValueError("T04 原输入与 V8.1 基线不匹配，不能跨批次比较")
    selected = frozenset(history["primary"]["selected"])
    if len(selected) != 359 or {r["order"] for r in history["primary"]["rows"]} != selected:
        raise ValueError("T04 基线承接清单异常")
    return data, selected


DATA, SELECTED = _load()
ORDERS = {o["id"]: o for o in DATA["orders"]}
WORKERS = {w["id"]: w for w in DATA["workers"]}
STEPS = {(o, s["id"]): s for o in ORDERS for s in ORDERS[o]["steps"]}
REQUIRED = frozenset(k for k in STEPS if k[0] in SELECTED)
FIELDS = {"from", "end", "to", "start"}


def base_links():
    """按前端的标准项目排序，生成可编辑的初始关系。重排后仅以传入关系为准。"""
    orders = sorted(ORDERS.values(), key=lambda o: o["standard"])
    local = [{"from": o["id"], "end": a["id"], "to": o["id"], "start": b["id"]}
             for o in orders for b in o["steps"] for a in o["steps"]
             if a["end"] == b["start"]]
    cross = [{"from": r["order"], "end": f"n{r['node']}",
              "to": o["id"], "start": f"n{r['at']}"}
             for o in orders for r in o.get("requires", [])]
    return local + cross


def _resolve(order, point, side):
    if order not in ORDERS:
        raise ValueError(f"委托单不存在 {order}")
    if (order, point) in STEPS:
        return [point]
    ids = [s["id"] for s in ORDERS[order]["steps"] if f"n{s[side]}" == point]
    if not ids:
        name = "结束" if side == "end" else "开始"
        raise ValueError(f"{order} 未找到工序或{name}节点 {point}")
    return ids


def expand(links):
    """前置结束节点和后置开始节点展开为笛卡尔积，连同未承接单一起验环。"""
    if not isinstance(links, list):
        raise ValueError("关系底表必须是数组")
    pairs = {}
    graph = TopologicalSorter()
    for i, link in enumerate(links, 1):
        if (not isinstance(link, dict) or link.keys() != FIELDS
                or not all(isinstance(x, str) and x for x in link.values())):
            raise ValueError(f"第{i}条关系必须且只能含四个非空文本字段 from/end/to/start")
        left, right = link["from"], link["to"]
        ends = _resolve(left, link["end"], "end")
        starts = _resolve(right, link["start"], "start")
        for end in ends:
            for start in starts:
                a, b = (left, end), (right, start)
                if a == b:
                    raise ValueError(f"工序不能依赖自身 {left}/{end}")
                if (a, b) in pairs:
                    raise ValueError(f"第{pairs[a, b]}、{i}条关系重复或部分重复 "
                                     f"{left}/{end} → {right}/{start}")
                pairs[a, b] = i
                graph.add(b, a)
    try:
        graph.prepare()
    except CycleError as exc:
        path = " → ".join("/".join(k) for k in exc.args[1])
        raise ValueError(f"形成循环依赖 {path}") from None
    return [{"from": a, "end": x, "to": b, "start": y} for (a, x), (b, y) in pairs]


def _crew(row, step, label):
    crew = row.get("crew")
    if not isinstance(crew, dict) or crew.keys() != step["crew"].keys():
        raise ValueError(f"{label} 工种与维标不符")
    for trade, n in step["crew"].items():
        names = crew[trade]
        if not isinstance(names, list) or len(names) != n:
            raise ValueError(f"{label} {trade} 应安排 {n} 人")
        levels = []
        for name in names:
            if not isinstance(name, str) or name not in WORKERS:
                raise ValueError(f"{label} 人员编号无效 {name}")
            w = WORKERS[name]
            if trade not in w["trades"]:
                raise ValueError(f"{label} {name} 缺少{trade}资质")
            levels.append(w["trades"][trade])
            for field in ("available", "normal"):
                if not any(a <= row["begin"] and row["finish"] <= b for a, b in w[field]):
                    raise ValueError(f"{label} {name} 超出可用时间或正常班次")
        needs = step.get("grades", {}).get(trade, [1] * n)
        if any(x < y for x, y in zip(sorted(levels), sorted(needs))):
            raise ValueError(f"{label} {trade} 技能等级不足")
        for name in names:
            yield name, trade


def check(rows, edges):
    """T04 每道工序一个连续段，同区无转场，单日白班不允许加班。返回重算指标。"""
    if not isinstance(rows, list):
        raise ValueError("班表必须是数组")
    deps = expand(edges)
    events = Counter()
    times = {}
    busy = defaultdict(list)
    jobs = defaultdict(list)
    tick = DATA["tick"]
    minutes = cost = 0
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("order", "step")):
            raise ValueError(f"第{i}行委托单或工序编号无效")
        order, operation = row["order"], row["step"]
        key = order, operation
        label = f"{order}/{operation}"
        if key not in REQUIRED:
            raise ValueError(f"{label} 不属于原承接清单或工序不存在")
        if key in times:
            raise ValueError(f"{label} 工序重复")
        step = STEPS[key]
        b, e = row.get("begin"), row.get("finish")
        if type(b) is not int or type(e) is not int or b % tick or e % tick:
            raise ValueError(f"{label} 起止时间必须是 {tick} 分钟的整数倍")
        if e - b != step["minutes"]:
            raise ValueError(f"{label} 工时不符合维标")
        if b < DATA["delivery"] or e > DATA["window"] - DATA["restart"]:
            raise ValueError(f"{label} 超出交付检修至试车前的施工窗口")
        times[key] = (b, e)
        jobs[order].append((b, e))
        for name, trade in _crew(row, step, label):
            busy[name].append((b, e, label))
            events[b] += 1
            events[e] -= 1
            minutes += e - b
            worker = WORKERS[name]
            cost += 2 * (ORDERS[order]["standard"] not in worker["history"]) + (trade != worker["main"])

    missing = REQUIRED - times.keys()
    if missing:
        raise ValueError(f"缺少 {len(missing)} 道工序，如 {'/'.join(min(missing))}")
    active = 0
    for dep in deps:
        a, b = (dep["from"], dep["end"]), (dep["to"], dep["start"])
        if b in times:
            if a not in times:
                raise ValueError(f"{'/'.join(b)} 缺少前置工序 {'/'.join(a)}，无法保持原承接清单")
            if times[a][1] > times[b][0]:
                raise ValueError(f"违反搭接 {'/'.join(a)} 必须在 {'/'.join(b)} 开工前完成")
            active += 1
    for a, b in DATA["mutex"]:
        if any(x < v and u < y for x, y in jobs[a] for u, v in jobs[b]):
            raise ValueError(f"互斥委托单 {a} 和 {b} 同时施工")

    # T04 的整个窗口不超过 24 小时，且小于有效休息后再开工所需跨度。
    # 逐人求和即为最大滚动工时和连续累计工时，无须假设午休能清零。
    for person, timeline in busy.items():
        timeline.sort()
        for prev, now in zip(timeline, timeline[1:]):
            if prev[1] > now[0]:
                raise ValueError(f"{person} 重复占用 {prev[2]} 和 {now[2]}")
        work = sum(e - b for b, e, _ in timeline)
        if work > min(DATA["rules"]["max_work"], DATA["rules"]["rolling"]):
            raise ValueError(f"{person} 超出工时限制")
    peak = count = 0
    for t in sorted(events):
        count += events[t]
        peak = max(peak, count)
    return {"people": len(busy), "peak": peak, "minutes": minutes,
            "finish": max(events) + DATA["restart"], "cost": cost,
            "orders": len(SELECTED), "steps": len(times), "active_edges": active}
