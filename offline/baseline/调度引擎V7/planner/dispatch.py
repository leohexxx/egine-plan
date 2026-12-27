"""Resource-feasible construction on a common, absolute minute axis.

This path permits splitting, replacing people and travel. Failure to construct
means UNDECIDED: the heuristic never proves infeasibility.
"""
from collections import defaultdict
from copy import deepcopy
from math import ceil
from .intake import inspect_plan
from .heuristics import _match
from .scoring import penalty
from .timeline import audit_timeline
from .qualification import qualified
from .protection import _executing, execution_snapshot, _locked_steps, _policy_errors


def prepare(case):
    """Align independent plan clocks. Order numbers are unique in this import."""
    orders, plans, steps, required, defects = {}, {}, {}, set(), []
    predecessors, incoming = defaultdict(set), defaultdict(set)
    conflicts = defaultdict(set)
    tick = case["tick"]
    if type(tick) is not int or tick < 1 or type(case["min_segment"]) is not int or case["min_segment"] < 1:
        raise ValueError("时间粒度和最小施工段需为正整数分钟")
    seen, plan_ids = set(), set()
    for plan in case["plans"]:
        if plan["plan"] in plan_ids:
            raise ValueError("计划号重复")
        plan_ids.add(plan["plan"])
        if any(type(plan[k]) is not int or plan[k] < 0 for k in ("delivery", "restart", "window")):
            raise ValueError("停机窗口或预留不合法")
        if plan["window"] <= plan["delivery"] + plan["restart"]:
            raise ValueError("检修可用窗口不足")
        if "allowed_windows" in plan and not all(
                isinstance(w, (list,tuple)) and len(w)==2 and
                type(w[0]) is type(w[1]) is int and w[0]<w[1] for w in plan["allowed_windows"]):
            raise ValueError("允许停机窗口必须提供先后有序的整数时间对")
        normalized = []
        for raw in plan["orders"]:
            order = dict(raw)
            if order.get("has_briefing") is True and "briefing" not in order:
                order["briefing"] = 30
            seq = order.get("steps")
            marked = [s for s in seq if isinstance(s,dict) and s.get("kind")=="briefing"] if isinstance(seq,list) else []
            if marked:
                if (len(marked)!=1 or marked[0]!=seq[0] or len(seq)<2
                    or any(s.get("end")==seq[0].get("start") for s in seq[1:])
                    or any(d.get("at")==seq[0].get("start") for d in order.get("requires",[]))):
                    raise ValueError("仅支持显式标记在首道、无前置且存在后续作业的集中交底")
                duration=seq[0].get("minutes",30)
                if type(duration) is not int or duration<=0 or order.get("briefing",duration)!=duration:
                    raise ValueError("交底时长错误或重复标注不一致")
                order.update(briefing=duration,steps=seq[1:])
            normalized.append(order)
        checked = inspect_plan(dict(plan, tick=tick,orders=normalized))
        required.update(checked["required"])
        defects.extend(checked["errors"])
        defects.extend(dict(order=k, field="requires", message="受前置异常阻断")
                       for k in checked["blocked"])
        local = {o["id"] for o in plan["orders"]}
        if seen & local:
            raise ValueError("联合样例的委托单号须全局唯一")
        seen |= local
        for a, b in plan.get("mutex", []):
            if a == b or a not in local or b not in local:
                raise ValueError("计划内互斥引用无效")
            conflicts[a].add(b)
            conflicts[b].add(a)
        for o in checked["data"]["orders"]:
            oid = o["id"]
            if oid not in checked["ready"]:
                continue
            if o.get("briefing") and not o.get("team"):
                raise ValueError(f"{oid} 交底缺少派工班组")
            val = o.get("briefing", 0)
            if type(val) is not int or val < 0:
                raise ValueError(f"{oid} 交底需为非负分钟")
            if not o.get("equipment"):
                raise ValueError(f"{oid} 缺设备编码，无法判断转场")
            orders[oid] = o
            plans[oid] = plan
            for s in o["steps"]:
                key = (oid, s["id"])
                if any(type(s.get(f, True)) is not bool for f in ("split", "change")):
                    raise ValueError(f"{key} 中断或换人标记需布尔值")
                if (any(type(s.get(f, 0)) is not int for f in ("earliest", "latest_finish"))
                        or ("earliest" in s and "latest_finish" in s
                            and s["latest_finish"] <= s["earliest"])):
                    raise ValueError(f"{key} 施工时窗须为起止有序的整数分钟")
                steps[key] = s
                incoming[oid, s["end"]].add(key)
    for (oid, sid), step in steps.items():
        preds = predecessors[oid, sid]
        preds.update(incoming[oid, step["start"]])
        for d in orders[oid].get("requires", []):
            if d["at"] == step["start"]:
                preds.update(incoming[d["order"], d["node"]])
    return orders, plans, steps, required, defects, predecessors, conflicts


def _overlap(rows, start, end):
    return any(a < end and start < b for a, b in rows)


class Builder:
    def __init__(self, case, scope):
        self.case, self.scope = case, scope
        self.tick = case["tick"]
        self.minimum = case["min_segment"]
        (self.orders, self.plans, self.steps, self.required, self.defects,
         self.pred, self.conflicts) = prepare(case)
        self.staff = {w["id"]: w for w in case["workers"] if not w.get("reserve")}
        self.history = defaultdict(list)
        for row in case.get("events", []):
            self.history[row["worker"]].append(row)
        self.by_order, self.briefings, self.end = defaultdict(list), {}, {}
        self.briefing_at = {}
        strategy=case.get("briefing_strategy","early")
        if strategy not in ("early","release"):
            raise ValueError("交底安排方式须选 early 或 release")
        if strategy=="release":
            for oid,order in self.orders.items():
                duration=order.get("briefing",0)
                if not duration or not order.get("steps"):
                    continue
                plan=self.plans[oid]
                group=plan["plan"],order["team"]
                opening=plan["begin"]+plan["delivery"]
                release=order["steps"][0].get("earliest",opening)
                # Keep the same time grid, common crew and earliest start.
                at=opening+max(0,(release-opening-duration)//self.tick)*self.tick
                self.briefing_at[group]=min(at,self.briefing_at.get(group,at))
        self.rows = []
        self.crew_seen = defaultdict(set)
        self.worked = defaultdict(int)
        self.sequence = {k: i for i, k in enumerate(self.orders)}
        self.locked = _locked_steps(case)
        self.published = defaultdict(list)
        for row in case.get("published_rows", []):
            k = row["order"], row["step"]
            if k in self.locked or case.get("stage")=="issued":
                self.published[k].append(row)

    def _cal(self, wid, new):
        return audit_timeline(dict(workers=[self.staff[wid]], events=self.history[wid] + new,
                                   rules=self.case["rules"]))

    def _try_step(self, key, ready):
        oid, sid = key
        order, plan, step = self.orders[oid], self.plans[oid], self.steps[key]
        tick = self.tick
        start = plan["begin"] + plan["delivery"]
        close = plan["begin"] + plan["window"] - plan["restart"]
        close = min(close, step.get("latest_finish", close))
        group = (plan["plan"], order.get("team"))
        briefing = order.get("briefing", 0)
        existing = self.briefings.get(group) if briefing else None
        if existing and existing["finish"] - existing["begin"] != briefing:
            raise ValueError(f"{group} 的交底时长冲突")
        base = dict(plant=plan["plant"], unit=plan["unit"], equipment=order["equipment"],
                    order=oid, step=sid, allow_night=plan.get("allow_night", False))
        if "overtime" in plan:
            base["overtime"] = plan["overtime"]
        earliest = max(ready, step.get("earliest", start),
                       existing["finish"] if existing else start + briefing)
        earliest = ceil(earliest / tick) * tick
        waiting = step.get("kind") == "wait"
        can_split = not waiting and step.get("split", True)
        can_change = not waiting and step.get("change", True)
        duration = step["minutes"]
        demand = step["crew"]
        allowed = {wid: w for wid, w in self.staff.items()
                   if self.scope == "company" or w.get("company") == order.get("company")}
        blocked = [part for conflict in self.conflicts[oid] for part in self.by_order[conflict]]
        roles = []
        for trade, count in demand.items():
            level, n = step.get("grades", {}).get(trade, (0, 0))
            for i in range(count):
                eligible = [wid for wid, w in allowed.items()
                            if trade in w["trades"] and (i >= n or w["trades"][trade] >= level)]
                if not eligible:
                    return False
                roles.append((trade, eligible))
        roles.sort(key=lambda r: len(r[1]))

        for origin in range(earliest, close - duration + 1, tick):
            # Search a shared briefing only once, before this group's first activity.
            possible = ([existing["begin"]] if existing else
                        range(start, origin - briefing + 1, tick) if briefing else [start])
            if not existing and briefing and group in self.briefing_at:
                hint=self.briefing_at[group]
                if hint in possible:
                    possible=[hint]+[v for v in possible if v!=hint]
            for when in possible:
                added = defaultdict(list)
                roster = set(existing["workers"]) if existing else set()
                work, first_crew, last_crew = [], None, {}
                t, left, streak = origin, duration, 0
                while left and t + left <= close:
                    length = tick if can_change else (
                        left if not can_split else min(left, tick))
                    stop = t + length
                    needs = {}
                    def available(wid):
                        if wid not in needs:
                            events = []
                            if briefing and wid not in roster:
                                events.append(dict(base, worker=wid, order=f"交底-{group[0]}-{group[1]}",
                                                   step="交底", equipment="*", kind="briefing",
                                                   begin=when, finish=when + briefing))
                            switched = (t > origin and bool(last_crew)
                                        and not any(wid in ids for ids in last_crew.values()))
                            events.append(dict(base, worker=wid, kind="work", begin=t, finish=stop,
                                               handover=switched))
                            check = self._cal(wid, added[wid] + events)
                            needs[wid] = events if check["ok"] else []
                        return bool(needs[wid])

                    chosen = None
                    if not _overlap(blocked, t, stop):
                        if first_crew is not None and not can_change:
                            if all(available(w) and qualified(allowed[w], r, t, stop)
                                   for r,ws in first_crew.items() for w in ws):
                                chosen = first_crew
                        else:
                            def preference(wid, role):
                                w = allowed[wid]
                                prior = self.published.get(key, [])
                                same = any(r["begin"] <= t and stop <= r["finish"]
                                           and wid in r["crew"].get(role, []) for r in prior)
                                return (key in self.locked and not same,
                                        wid not in last_crew.get(role, []),
                                        w.get("simulated",False),
                                        w.get("company") != order.get("company"),
                                        bool(prior) and not same,
                                        penalty(self.case, order, w, role),
                                        wid not in self.crew_seen[oid],
                                        self.worked[wid], -w["trades"][role], wid)
                            slots = [(r, sorted((w for w in ws if qualified(allowed[w], r, t, stop)),
                                                key=lambda w: preference(w, r)))
                                     for r, ws in roles]
                            chosen = _match(slots, available)
                    if chosen is None:
                        if not can_split or not work or (streak and streak < self.minimum):
                            break
                        streak = 0
                        t += tick
                        continue
                    if first_crew is None:
                        first_crew = chosen
                    for ids in chosen.values():
                        for wid in ids:
                            added[wid].extend(needs[wid])
                            roster.add(wid)
                    if work and work[-1]["finish"] == t and work[-1]["crew"] == chosen:
                        work[-1]["finish"] = stop
                    else:
                        work.append(dict(order=oid, step=sid, begin=t, finish=stop, crew=chosen))
                    left -= length
                    streak += length
                    last_crew = chosen
                    t = stop
                if left:
                    continue
                for wid, changes in added.items():
                    if changes:
                        self.history[wid].extend(changes)
                        self.crew_seen[oid].add(wid)
                        self.worked[wid] += sum(e["finish"] - e["begin"] for e in changes)
                if briefing:
                    self.briefings[group] = dict(plan=group[0], team=group[1], begin=when,
                                                 finish=when + briefing, workers=sorted(roster))
                self.rows.extend(work)
                self.by_order[oid].extend((r["begin"], r["finish"]) for r in work)
                self.end[key] = work[-1]["finish"]
                return True
        return False

    def schedule_group(self, ids):
        todo = {k for k in self.steps if k[0] in ids}
        while todo:
            candidates = [k for k in todo if self.pred[k] <= self.end.keys()]
            if not candidates:
                return False
            def priority(k):
                plan = self.plans[k[0]]
                deadline = plan["begin"] + plan["window"]
                # 窄窗口工序优先预占，再将可中断的长工序填入前后空档。
                return (min(deadline, self.steps[k].get("latest_finish", deadline))
                        if "latest_finish" in self.steps[k] else float("inf"),
                        k not in self.locked, not plan.get("key_unit", False), deadline,
                        self.sequence[k[0]], -self.steps[k]["minutes"], k)
            key = min(candidates, key=priority)
            release = max((self.end[k] for k in self.pred[key]), default=self.plans[key[0]]["begin"])
            if not self._try_step(key, release):
                return False
            todo.remove(key)
        return True

    def run(self):
        mandatory = self.required & self.orders.keys()
        if not self.schedule_group(mandatory):
            return None
        picked = set(mandatory)
        for oid in sorted(self.orders, key=lambda k: (self.orders[k]["priority"],
                          not self.plans[k].get("key_unit", False), self.sequence[k])):
            if oid in picked:
                continue
            group, todo = {oid}, [oid]
            while todo:
                for d in self.orders[todo.pop()].get("requires", []):
                    if d["order"] not in picked | group:
                        todo.append(d["order"])
                        group.add(d["order"])
            # Trial whole optional closure; roll it back atomically if one step fails.
            state = deepcopy((self.history, self.by_order, self.briefings, self.rows,
                              self.crew_seen, self.worked, self.end))
            if self.schedule_group(group):
                picked.update(group)
            else:
                (self.history, self.by_order, self.briefings, self.rows,
                 self.crew_seen, self.worked, self.end) = state
                # 首轮长工序可能占满可用时段。再试一次预留新增单的窄窗口，
                # 必做与此前已选的整单全部重新满足才接收；失败保持原安排。
                if any("latest_finish" in s for o in group for s in self.orders[o]["steps"]):
                    trial = Builder(self.case, self.scope)
                    if trial.schedule_group(picked | group):
                        self.history, self.by_order = trial.history, trial.by_order
                        self.briefings, self.rows = trial.briefings, trial.rows
                        self.crew_seen, self.worked, self.end = trial.crew_seen, trial.worked, trial.end
                        picked.update(group)
        return self.rows, list(self.briefings.values()), picked


def validate_dispatch(case, rows, briefings, scope="company"):
    """Reconstruct staffing, durations and node times from the exported intervals."""
    if scope not in ("unit", "company"):
        raise ValueError("scope 须为 unit 或 company")
    orders, plans, steps, required, defects, _, _ = prepare(case)
    staff = {w["id"]: w for w in case["workers"]}
    events = list(case.get("events", []))
    errors, bags, assigned = [], defaultdict(list), defaultdict(list)
    for p in case["plans"]:
        if "allowed_windows" in p and not any(
                a <= p["begin"] and p["begin"] + p["window"] <= b for a,b in p["allowed_windows"]):
            errors.append(f"{p['plan']} 不在允许停机窗口内")
    picked, by_node = set(), defaultdict(list)
    missing = required - orders.keys()
    if missing:
        errors.append(f"必做数据异常 {sorted(missing)}")
    for r in rows:
        oid, sid = k = r["order"], r["step"]
        a, b = r["begin"], r["finish"]
        if k not in steps or type(a) is not int or type(b) is not int or a >= b:
            errors.append(f"非法工序段 {k}")
            continue
        picked.add(oid)
        bags[k].append(r)
        assigned[oid].append((a, b))
        by_node[oid, steps[k]["end"]].append(b)
        plan = plans[oid]
        if a < plan["begin"] + plan["delivery"] or b > plan["begin"] + plan["window"] - plan["restart"]:
            errors.append(f"{k} 越出交付与复机边界")
        if a < steps[k].get("earliest", a) or b > steps[k].get("latest_finish", b):
            errors.append(f"{k} 越出指定施工时窗")
        if a % case["tick"] or b % case["tick"]:
            errors.append(f"{k} 时间粒度错误")
    if required - picked:
        errors.append(f"漏排必做 {sorted(required - picked)}")
    coverage = defaultdict(set)
    limits, info = {}, {}
    splits = replacements = 0
    for oid in sorted(picked):
        o, p = orders[oid], plans[oid]
        for step in o["steps"]:
            k = oid, step["id"]
            parts = sorted(bags[k], key=lambda r: r["begin"])
            if not parts or sum(r["finish"] - r["begin"] for r in parts) != step["minutes"]:
                errors.append(f"{k} 工时不符")
                if not parts:
                    continue
            start = parts[0]["begin"]
            deps = [t for t in by_node[oid, step["start"]]]
            for link in o.get("requires", []):
                if link["at"] == step["start"]:
                    ends = by_node[link["order"], link["node"]]
                    if not ends:
                        errors.append(f"{k} 缺少前置 {link}")
                    deps.extend(ends)
            if deps and max(deps) > start:
                errors.append(f"{k} 节点尚未汇合")
            unmanned = step.get("kind") == "wait"
            if (unmanned or step["minutes"] <= case["min_segment"]) and any(
                    a["finish"] != b["begin"] for a, b in zip(parts, parts[1:])):
                errors.append(f"{k} 无人等待或短工序被中断")
            last = prev = None
            run_start = start
            for r in parts:
                a, b = r["begin"], r["finish"]
                if last is not None and last != a:
                    splits += 1
                    if last > a or not step.get("split", True) or last - run_start < case["min_segment"]:
                        errors.append(f"{k} 重叠或非法拆分")
                    run_start = a
                last = b
                crew = r.get("crew")
                if not isinstance(crew, dict) or any(
                    not isinstance(ws, list) or not all(isinstance(w, str) and w for w in ws)
                    for ws in crew.values()
                ):
                    errors.append(f"{k} 工种人员名单格式错误")
                    continue
                if {t: len(ws) for t, ws in crew.items()} != step["crew"]:
                    errors.append(f"{k} 工种人数不符")
                now = {(w, t) for t, ws in crew.items() for w in ws}
                if len({w for w, t in now}) != sum(map(len, crew.values())):
                    errors.append(f"{k} 同时兼岗")
                if prev is not None and now != prev:
                    replacements += len(now - prev)
                    if not step.get("change", True):
                        errors.append(f"{k} 禁止换人")
                for trade, (level, n) in step.get("grades", {}).items():
                    if sum(staff.get(w, {}).get("trades", {}).get(trade, -1) >= level
                           for w in crew.get(trade, [])) < n:
                        errors.append(f"{k} {trade} 等级不足")
                for w, t in sorted(now):
                    if (w not in staff or not qualified(staff[w], t, a, b) or staff[w].get("reserve")
                        or (scope == "unit" and staff[w].get("company") != o.get("company"))):
                        errors.append(f"{k} {w} 资格或调度范围不符")
                        continue
                    event = dict(kind="work", worker=w, trade=t, order=oid, step=k[1],
                                 unit=p["unit"], plant=p["plant"], equipment=o["equipment"],
                                 begin=a, finish=b, allow_night=p.get("allow_night", False),
                                 handover=prev is not None and w not in {i for i, _ in prev})
                    if "overtime" in p:
                        event["overtime"] = p["overtime"]
                    events.append(event)
                    if o.get("briefing"):
                        g = p["plan"], o["team"]
                        coverage[g].add(w)
                        limits[g] = min(limits.get(g, a), a)
                        if g in info and info[g][1] != o["briefing"]:
                            errors.append(f"{g} 交底时长不一致")
                        info[g] = p, o["briefing"]
                prev = now
    for p in case["plans"]:
        for x, y in p.get("mutex", []):
            if any(_overlap(assigned[x], a, b) for a, b in assigned[y]):
                errors.append(f"{x} 与 {y} 施工干涉")
    seen = set()
    for row in briefings:
        g = row["plan"], row["team"]
        if g in seen or g not in info:
            errors.append(f"{g} 多余交底")
            continue
        seen.add(g)
        p, duration = info[g]
        a, b = row.get("begin"), row.get("finish")
        roster = row.get("workers")
        if (type(a) is not int or type(b) is not int or not isinstance(roster, list)
                or not all(isinstance(w, str) and w for w in roster)):
            errors.append(f"{g} 交底名单或时间格式错误")
            continue
        if (a < p["begin"] + p["delivery"] or b > limits[g] or b - a != duration
                or sorted(roster) != sorted(coverage[g])):
            errors.append(f"{g} 交底覆盖或时间错误")
        for w in roster:
            event = dict(kind="briefing", worker=w, order=f"交底-{g[0]}-{g[1]}", step="交底",
                         plant=p["plant"], unit=p["unit"], equipment="*", begin=a, finish=b,
                         allow_night=p.get("allow_night", False))
            if "overtime" in p:
                event["overtime"] = p["overtime"]
            events.append(event)
    if set(info) - seen:
        errors.append("缺少班组交底")
    timeline = audit_timeline(dict(rules=case["rules"], events=events, workers=case["workers"]))
    errors.extend(timeline["errors"])
    return dict(ok=not errors, errors=errors, defects=defects, timeline=timeline,
                splits=splits, replacements=replacements)


def dispatch(case, scope="company"):
    if scope not in ("unit", "company"):
        raise ValueError("scope 须为 unit 或 company")
    if _executing(case):
        return dict(status="review", verified=False, execution=execution_snapshot(case),
                    message="执行期间只核对已知事实，不重排已下发工作")
    b = Builder(case, scope)
    if len({w["id"] for w in case["workers"]}) != len(case["workers"]):
        raise ValueError("人员编号重复")
    for w in case["workers"]:
        if not w.get("id") or any(type(i) is not int or i < 0 for i in w["trades"].values()):
            raise ValueError("人员编号或工种等级异常")
    baseline = audit_timeline(dict(rules=case["rules"], workers=case["workers"],
                                   events=case.get("events", [])))
    if not baseline["ok"]:
        return dict(status="invalid", errors=baseline["errors"], verified=False)
    assignment = b.run()
    if assignment is None:
        return dict(status="unknown", verified=False, defects=b.defects,
                    message="在当前次序下未构造出必做方案，不能据此断定无解")
    rows, briefings, picked = assignment
    check = validate_dispatch(case, rows, briefings, scope)
    policy = _policy_errors(case, rows, briefings)
    if policy:
        return dict(status="review",verified=False,errors=policy,defects=b.defects,
                    message="原安排受保护，未发布本次试算结果")
    timeline = check["timeline"]
    people = {w for r in rows for ws in r["crew"].values() for w in ws}
    borrowed = [dict(worker=w, target=b.orders[r["order"]].get("company"),
                     source=b.staff[w].get("company"), order=r["order"],
                     begin=r["begin"], finish=r["finish"])
                for r in rows for ws in r["crew"].values() for w in ws
                if b.staff[w].get("company") != b.orders[r["order"]].get("company")]
    times = {p["plan"]: max((r["finish"] for r in rows if b.plans[r["order"]] is p),
                             default=p["begin"] + p["delivery"]) + p["restart"]
             for p in case["plans"]}
    return dict(status=("partial" if b.defects else "invalid") if not check["ok"] else
                ("review" if b.defects or timeline["warnings"] else "feasible"),
                scope=scope, verified=check["ok"], selected=sorted(picked),
                deferred=sorted(b.orders.keys() - picked), required=sorted(b.required),
                eligible_deferrals=sorted(k for k,o in b.orders.items()
                       if o["priority"] == "P2" and k not in b.required),
                rows=rows, briefings=briefings, borrowed=borrowed, people=len(people),
                resume=times, **check)
