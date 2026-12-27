"""三机组手算校准。所有支援岗位同时争用同一批人员，枚举乙的调时及两处请求的联合匹配。

本模块只负责单日、每张单一道单人焊接工序的校准样例。乙保留原人，仅能移动
未锁定的工序。未满足的岗位始终以缺口保留，未配齐的测算不作为可执行班表。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations, product

MODES = ("isolated", "unit", "direct", "company")
WELD = "焊工"


def sample(plus=False):
    """同一清单两套在册场景。每个场景内四种方法共享完全一致的输入。"""
    plans, orders = [], []
    for j, unit, prefix, count in [(1, "甲", "A", 3), (2, "乙", "B", 3), (3, "丙", "C", 2)]:
        pid, company = f"J{j}", f"检修{unit}部"
        plans.append(dict(plan=pid, unit=unit, plant="热轧" if j == 3 else "冷轧",
                          begin=510, window=210, delivery=30, restart=30))
        for k in range(1, count + 1):
            oid = f"{prefix}{k:02d}"
            donor = j == 2
            locked = donor and k == 1
            step = dict(id="焊接", minutes=60, start=1, end=2, crew={WELD: 1})
            orders.append(dict(id=oid, plan=pid, company=company, priority="P0",
                               standard=f"维标-{oid}", equipment=f"{unit}机组-{k}号设备",
                               steps=[step], begin=540, latest_finish=690 if donor and not locked else 600,
                               locked=locked, assigned=f"B{k:03d}" if donor else "", grade=2))
    workers = [dict(id=f"B{i:03d}", company="检修乙部", main=WELD, trades={WELD: 2},
                    validity={WELD: [[420, 720]]}, normal=[[480, 720]], overtime=[[420, 480]],
                    unavailable=[]) for i in range(1, 7 if plus else 6)]
    return dict(id="triPlus" if plus else "tri", title="三机组 · 乙有六人" if plus else "三机组 · 乙有五人",
                plans=plans, workers=workers, orders=orders,
                rules=dict(max_work=600, rest=480, rolling=780, transfer=[0, 0, 0]),
                description="甲、丙在 09:00–10:00 同时需要 3 和 2 名焊工。乙锁定 1 人、两道工序可后移。"
                            "手算例的转场设为 0，所有人均在乙部名册中。")


def transfer(left, right, times):
    if left["order"] == right["order"] or left["equipment"] == right["equipment"]:
        return 0
    level = 2 if left["plant"] != right["plant"] else int(left["unit"] != right["unit"])
    return times[level]


def _span(intervals, start, end):
    """按半开区间并集计算覆盖分钟数，避免重叠出勤被重复扣减。"""
    covered = 0
    for lo, hi in sorted(intervals):
        lo, hi = max(lo, start), min(hi, end)
        if hi > lo:
            covered += hi - lo
            start = hi
    return covered


def _overtime(worker, start, end):
    length = end - start
    if start < 0 or end > 1440 or length <= 0:
        raise ValueError("仅支持单日有效时间段")
    if _span(worker["unavailable"], start, end):
        raise ValueError("人员不可用")
    if _span(worker["normal"] + worker["overtime"], start, end) != length:
        raise ValueError("超出班次或加班范围")
    return length - _span(worker["normal"], start, end)


def route(worker, work, rules):
    """从全部施工段重建一条个人时间轴，逐分钟端点校验去程与后续任务。"""
    events = []
    for job in sorted(work, key=lambda e: e["begin"]):
        start, end = job["begin"], job["finish"]
        if worker["trades"].get(WELD, -1) < job["grade"]:
            raise ValueError(f'{worker["id"]} 焊工资格或等级不足')
        if _span(worker["validity"].get(WELD, []), start, end) != end - start:
            raise ValueError(f'{worker["id"]} 证件未覆盖施工全程')
        if events:
            prev = events[-1]
            minutes = transfer(prev, job, rules["transfer"])
            if prev["finish"] > start:
                raise ValueError(f'{worker["id"]} 重复占用')
            if start - minutes < prev["finish"]:
                raise ValueError(f'{worker["id"]} 转场不足 {prev["finish"] + minutes - start} 分钟')
            if minutes:
                events.append(dict(job, begin=start - minutes, finish=start,
                                   worker=worker["id"], kind="transfer", trade="",
                                   source=prev["order"], step="转场",
                                   overtime=_overtime(worker, start - minutes, start)))
        events.append(dict(job, worker=worker["id"], kind="work", trade=WELD,
                           overtime=_overtime(worker, start, end)))
    # 整个校准样例在同一自然日，所有工时均处在一个滚动 24 小时窗口内。
    rolling = continuous = 0
    last = None
    for e in events:
        if last is not None and e["begin"] - last >= rules["rest"]:
            continuous = 0
        minutes = e["finish"] - e["begin"]
        continuous += minutes
        rolling += minutes
        if continuous > rules["max_work"] or rolling > rules["rolling"]:
            raise ValueError(f'{worker["id"]} 工时超限')
        last = e["finish"]
    return events


def _job(order, plan, begin):
    step = order["steps"][0]
    end = begin + step["minutes"]
    if begin < max(order["begin"], plan["begin"] + plan["delivery"]) or end > min(
            order["latest_finish"], plan["begin"] + plan["window"] - plan["restart"]):
        raise ValueError(f'{order["id"]} 不满足施工窗口')
    return dict(order=order["id"], plan=plan["plan"], step=step["id"], begin=begin, finish=end,
                grade=order["grade"], equipment=order["equipment"], unit=plan["unit"], plant=plan["plant"])


def _match(demand, candidates, workers, occupied, rules):
    """并发需求的精确匹配。每个候选先与原时间轴一起复验，再把同一人限制在一个岗位。"""
    if max(j["begin"] for j in demand) >= min(j["finish"] for j in demand):
        raise ValueError("手算模型只接受共同时间段内的支援请求")
    eligible = {}
    for job in demand:
        ids = []
        for wid in candidates[job["order"]]:
            try:
                route(workers[wid], [*occupied.get(wid, []), job], rules)
            except ValueError:
                continue
            ids.append(wid)
        eligible[job["order"]] = ids
    chosen = {}
    used = set()

    def search(k):
        if k == len(demand):
            yield chosen.copy()
            return
        oid = demand[k]["order"]
        for wid in eligible[oid]:
            if wid not in used:
                chosen[oid] = wid
                used.add(wid)
                yield from search(k + 1)
                used.remove(wid)
                del chosen[oid]
        yield from search(k + 1)

    yield from search(0)


def _trial(mode, demands, orders, workers, occupied, rules):
    if mode == "isolated":
        # 假设各机组只看到本机组安排与业务硬锁定。各机组重复选择同一空闲人员会形成冲突。
        choices = []
        locks = {w: [j for j in jobs if orders[j["order"]]["locked"]] for w, jobs in occupied.items()}
        ids = sorted(workers, key=lambda w: (bool(occupied.get(w)), w))
        for plan in sorted(set(j["plan"] for j in demands)):
            demand = [j for j in demands if j["plan"] == plan]
            matches = _match(demand, {j["order"]: ids for j in demand}, workers, locks, rules)
            choices.append(max(matches, key=len))
        yield {k: v for match in choices for k, v in match.items()}
        return
    allowed = {j["order"]: [w for w in sorted(workers)
                            if mode != "unit" or workers[w]["company"] == orders[j["order"]]["company"]]
               for j in demands}
    yield from _match(demands, allowed, workers, occupied, rules)


def _priority(orders):
    protected = {o for o, item in orders.items() if item["priority"] == "P0"}
    pending = list(protected)
    while pending:
        for src in orders[pending.pop()].get("requires", []):
            if src not in protected:
                protected.add(src)
                pending.append(src)
    return {o: "P0" if o in protected else item["priority"] for o, item in orders.items()}


def _variants(case, mode):
    plans = {pl["plan"]: pl for pl in case["plans"]}
    orders = {o["id"]: o for o in case["orders"]}
    workers = {w["id"]: w for w in case["workers"]}
    rules = case["rules"]
    priority = _priority(orders)
    donors = [o for o in orders.values() if o["assigned"]]
    demands = [_job(o, plans[o["plan"]], o["begin"]) for o in orders.values() if not o["assigned"]]
    by_plan = Counter(j["plan"] for j in demands)
    keys = sorted(by_plan)
    if not demands or len(keys) != 2:
        raise ValueError("需要两台接收机组")
    options = []
    for order in donors:
        begins = [order["begin"]]
        if mode == "company" and not order["locked"]:
            latest = order["latest_finish"] - order["steps"][0]["minutes"]
            begins = range(order["begin"], latest + 1, 30)
        options.append([_job(order, plans[order["plan"]], t) for t in begins])
    for donor_jobs in product(*options):
        occupied = defaultdict(list)
        for job in donor_jobs:
            occupied[orders[job["order"]]["assigned"]].append(job)
        try:
            for wid, jobs in occupied.items():
                route(workers[wid], jobs, rules)
        except ValueError:
            continue
        starts = {j["order"]: j for j in (*donor_jobs, *demands)}
        pinned = {o["id"]: o["assigned"] for o in donors}
        elapsed = sum(j["begin"] - orders[j["order"]]["begin"] for j in donor_jobs)
        for match in _trial(mode, demands, orders, workers, occupied, rules):
            staff = {**pinned, **match}
            if any(src not in staff or starts[src]["finish"] > starts[o]["begin"]
                   for o in staff for src in orders[o].get("requires", [])):
                continue
            filled = Counter(priority[o] for o in match)
            covered = Counter(orders[o]["plan"] for o in match)
            # 同等覆盖下优先兼顾两个接收方，再尽量少动乙的原安排。
            balance = min(covered[p] / by_plan[p] for p in keys)
            counts = tuple(covered[p] for p in keys)
            score = filled["P0"], filled["P1"], filled["P2"], balance, -elapsed
            yield score, counts, staff, starts


def solve(case, mode):
    """返回每个工序、实派人、空缺岗位、个人占用和同覆盖量的其他分配。"""
    if mode not in MODES:
        raise ValueError("不支持的模式")
    orders = {o["id"]: o for o in case["orders"]}
    priority = _priority(orders)
    workers = {w["id"]: w for w in case["workers"]}
    proposals = {}
    for score, counts, staff, starts in _variants(case, mode):
        prior = proposals.get(counts)
        if prior is None or prior[0] < score:
            proposals[counts] = score, staff, starts
    if not proposals:
        raise ValueError("乙的锁定安排或必要前置不满足，无法生成借调候选")
    chosen = max(proposals, key=lambda k: proposals[k][0])
    score, staff, starts = proposals[chosen]
    alternatives = [dict(J1=a, J3=c) for (a, c), item in sorted(proposals.items())
                    if item[0][:3] == score[:3]]
    rows, events, gaps, conflicts = [], [], [], []
    assigned = defaultdict(list)
    for oid, order in orders.items():
        job = starts[oid]
        times = {k: job[k] for k in ("order", "step", "begin", "finish")}
        person = staff.get(oid)
        rows.append({**times, "crew": {WELD: [person] if person else []}})
        if person:
            assigned[person].append(job)
        else:
            gaps.append(dict(times, trade=WELD, count=1, priority=priority[oid]))
    for wid, jobs in sorted(assigned.items()):
        if mode == "isolated":
            for job in jobs:
                events.extend(route(workers[wid], [job], case["rules"]))
            for a, b in combinations(jobs, 2):
                start, end = max(a["begin"], b["begin"]), min(a["finish"], b["finish"])
                if start < end:
                    conflicts.append(dict(worker=wid, order=a["order"], other=b["order"],
                                          begin=start, finish=end, reason="同一人重复指派"))
        else:
            events.extend(route(workers[wid], jobs, case["rules"]))
    moved = [o for o in orders if starts[o]["begin"] != orders[o]["begin"]]
    shortage = len(gaps)
    need = sum(not o["assigned"] for o in orders.values())
    feasible = not gaps and not conflicts and mode != "isolated"
    if mode == "isolated":
        message = f"各机组单独选人，叠加后 {len({c['worker'] for c in conflicts})} 人重复指派。仅用于定位冲突。"
    else:
        move = f"乙部后移 {len(moved)} 道工序，" if moved else "保留乙部原排班，"
        message = move + f"甲获 {chosen[0]} 人，丙获 {chosen[1]} 人，合计 {sum(chosen)}/{need} 人。"
        message += f"仍缺 {shortage} 人，不能执行整批。" if shortage else "全部岗位配齐。"
    return dict(rows=rows, events=events, gaps=gaps, conflicts=conflicts, feasible=feasible,
                moved=moved, covered=sum(chosen) if mode != "isolated" else None,
                shortage=shortage if mode != "isolated" else None,
                alternatives=alternatives if mode != "isolated" else [],
                deferral_candidates=[g["order"] for g in gaps if priority[g["order"]] == "P2"],
                message=message)


def build():
    cases = []
    for plus in (False, True):
        case = sample(plus)
        variants = {mode: solve(case, mode) for mode in MODES}
        cases.append(dict(case, variants=variants))
    return cases


if __name__ == "__main__":
    for example in build():
        print(example["title"])
        for method, result in example["variants"].items():
            print(method, result["message"], result["alternatives"])
