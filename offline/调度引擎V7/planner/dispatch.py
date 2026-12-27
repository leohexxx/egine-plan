"""Resource-feasible construction on a common, absolute minute axis.

This path permits splitting, replacing people and travel. Failure to construct
means UNDECIDED: the heuristic never proves infeasibility.
"""
from collections import defaultdict
from heapq import heappop, heappush
from math import ceil
from time import perf_counter
from .intake import inspect_plan
from .heuristics import _match
from .scoring import penalty
from .timeline import audit_timeline, _merge
from .qualification import qualified, certified, certificate_needs
from .protection import _executing, execution_snapshot, _locked_steps, _policy_errors, partial_locks, lock_modes
from .workload import load_groups, load_key
from .calendar_policy import apply_calendars, authorized_overtime
from .constraints import resource_mode, review, annotate
from .temporary_briefing import temporary_index, review_temporary


def prepare(case, *, completed=None):
    """Align independent plan clocks. Order numbers are unique in this import."""
    orders, plans, steps, required, defects = {}, {}, {}, set(), []
    predecessors, incoming = defaultdict(set), defaultdict(set)
    conflicts = defaultdict(set)
    tick = case["tick"]
    if type(tick) is not int or tick < 1 or type(case["min_segment"]) is not int or case["min_segment"] < 1:
        raise ValueError("时间粒度和最小施工段需为正整数分钟")
    seen, plan_ids = set(), set()
    for plan in case["plans"]:
        if type(plan.get("allow_split_briefing", False)) is not bool:
            raise ValueError("allow_split_briefing 只接受明确的布尔授权")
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
        normalized, briefing_nodes = [], {}
        has_completed = False
        for raw in plan["orders"]:
            order = dict(raw)
            order.pop("_briefing_node", None)
            seq = order.get("steps")
            for part in [raw, *(seq if isinstance(seq,list) else [])]:
                if isinstance(part,dict) and "pre_completed" in part:
                    if type(part["pre_completed"]) is not bool:
                        raise ValueError("提前完成标记须为布尔值")
                    if part.get("kind")=="briefing" and part["pre_completed"]:
                        raise ValueError("停机后交底不能提前完成")
                    has_completed |= part["pre_completed"]
            if type(order.get("has_briefing",False)) is not bool:
                raise ValueError("has_briefing 须为布尔值")
            marked = [s for s in seq if isinstance(s,dict) and s.get("kind")=="briefing"] if isinstance(seq,list) else []
            if order.get("has_briefing") is False and (marked or order.get("briefing")):
                raise ValueError("交底标记与维标交底或时长冲突")
            if order.get("has_briefing") and not marked:
                if not order.setdefault("briefing",30):
                    raise ValueError("已标记交底，时长须为正数或留空使用默认值")
            if marked:
                pos = seq.index(marked[0])
                if (len(marked)!=1 or not all(isinstance(s,dict) and s.get("pre_completed") for s in seq[:pos])
                    or not seq[pos+1:] or any(s.get("end")==seq[pos].get("start") for s in seq[pos+1:])
                    or any(d.get("at")==seq[pos].get("start") for d in order.get("requires",[]))):
                    raise ValueError("仅支持显式标记在首道、无前置且存在后续作业的集中交底")
                duration=seq[pos].get("minutes",30)
                if type(duration) is not int or duration<=0 or order.get("briefing",duration)!=duration:
                    raise ValueError("交底时长错误或重复标注不一致")
                # 预检时保留显式交底节点，让跨单引用、整单终点与循环检查使用原始网络。
                # 预检后由班组交底的实际完成时间提供节点，不再生成普通施工行。
                end = seq[pos].get("end")
                if not any(s.get("start")==end for s in seq[pos+1:] if isinstance(s,dict)):
                    raise ValueError("首道交底须衔接后续作业节点")
                briefing_nodes[order["id"]] = end
                virtual = dict(seq[pos], kind="wait", minutes=duration, crew={}, grades={})
                order.update(briefing=duration,steps=[*seq[:pos],virtual,*seq[pos+1:]])
            normalized.append(order)
        checked = inspect_plan(dict(plan, tick=tick,orders=normalized))
        if has_completed:
            from .short_scope import filter_completed
            checked, trace = filter_completed(checked, [])
            if completed is not None:
                completed.extend(dict(r,plan=plan["plan"]) for r in trace)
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
            if oid in briefing_nodes:
                o["_briefing_node"] = briefing_nodes[oid]
                o["steps"] = o["steps"][1:]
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
                if "certificates" in o or "certificates" in s:
                    s["certificates"] = certificate_needs(o,s)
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


class SearchDeadline(Exception):
    """A partial schedule cannot be returned as a verified candidate."""


class Builder:
    def __init__(self, case, scope, *, allow_simulated=False, deadline=None, prefer_same_trade=True):
        self.case, self.scope = case, scope
        self.prefer_same_trade = prefer_same_trade
        self.allow_simulated, self.deadline = allow_simulated, deadline
        self.tick = case["tick"]
        self.minimum = case["min_segment"]
        self.completed = []
        self.split_groups = False
        (self.orders, self.plans, self.steps, self.required, self.defects,
         self.pred, self.conflicts) = prepare(case,completed=self.completed)
        self.temporary = temporary_index(case,self.orders,self.plans)
        self.resources = None
        if resource_mode(case)=="joint":
            from .resources import ResourceLedger
            ledger=ResourceLedger(case)
            # 缺台账时保留人员测算。末端复核仍须明确报告设备待核。
            if not ledger.missing:
                self.resources=ledger
        arrivals = {e["event_id"]:e["finish"] for e in case.get("events",[])
                    if self.temporary and isinstance(e.get("event_id"),str)}
        self.arrival_ready = {key:arrivals[entry["preparation_event"]]
                              for key,entry in self.temporary.items() if "preparation_event" in entry}
        self.staff = {w["id"]: w for w in case["workers"] if not w.get("reserve")
                      and (allow_simulated or not w.get("simulated"))}
        self.by_trade = defaultdict(list)
        self.calendars = {}
        for wid, w in self.staff.items():
            for trade in w["trades"]:
                self.by_trade[trade].append(wid)
            if "shifts" not in w and not w.get("shift_flex") and "normal" in w:
                self.calendars[wid] = _merge([*w["normal"], *w.get("overtime", [])],"班次")
        self.by_id = defaultdict(list)
        for key in self.steps:
            self.by_id[key[0]].append(key)
        mandatory_trades = {trade for oid in self.required if oid in self.orders
                             for s in self.orders[oid]["steps"] for trade in s["crew"]}
        self.scarce = {self.by_trade[t][0]: t for t in sorted(mandatory_trades)
                       if len(self.by_trade[t]) == 1}
        self.briefing_links = defaultdict(list)
        for oid, order in self.orders.items():
            for d in order.get("requires", []):
                src = self.orders[d["order"]]
                if d["node"] == src.get("_briefing_node"):
                    group = self.plans[d["order"]]["plan"],src["team"]
                    for step in order["steps"]:
                        if step["start"] == d["at"]:
                            self.briefing_links[oid,step["id"]].append(group)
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
        self._undo = None
        self.crew_seen = defaultdict(set)
        self.worked = defaultdict(int)
        self.load_groups = load_groups(case)
        self.sequence = {k: i for i, k in enumerate(self.orders)}
        self.locked = _locked_steps(case)
        self.partial = partial_locks(case)
        self.pinned = set(self.partial)
        if self.locked:
            # 旧 locked 仍须逐行与原安排核对。显式分级锁才主动约束构造位置。
            whole = {r["order"] for r in case.get("published_rows",[]) if "order" in lock_modes(r)}
            for p in case["plans"]:
                for o in p["orders"]:
                    for s in [o,*(o.get("steps") or [])]:
                        if isinstance(s,dict) and "order" in lock_modes(s):
                            whole.add(o["id"])
            for k in self.locked:
                if (k[0] in whole or lock_modes(self.orders.get(k[0],{})) or lock_modes(self.steps.get(k,{}))
                    or any((r["order"],r["step"])==k and lock_modes(r) for r in case.get("published_rows",[]))):
                    self.pinned.add(k)
        self.published = defaultdict(list)
        for row in case.get("published_rows", []):
            k = row["order"], row["step"]
            if k in self.locked or k in self.partial or case.get("stage")=="issued":
                self.published[k].append(row)
        for rows in self.published.values():
            rows.sort(key=lambda r:r["begin"])

    def _check_time(self):
        if self.deadline is not None and perf_counter() >= self.deadline:
            raise SearchDeadline

    def _cal(self, wid, new):
        return audit_timeline(dict(workers=[self.staff[wid]], events=self.history[wid] + new,
                                   rules=self.case["rules"]))

    def _blocked(self, wid, a, b):
        # 仅剪去肯定冲突的时段。待命、转场、接班与可调班次仍由完整时间轴判定。
        if wid in self.calendars and not any(x <= a and b <= y for x,y in self.calendars[wid]):
            return True
        return any(e["begin"] < b and a < e["finish"] and e.get("kind","work") in ("work","briefing")
                   for e in self.history[wid])

    def _try_step(self, key, ready):
        oid, sid = key
        order, plan, step = self.orders[oid], self.plans[oid], self.steps[key]
        tick = self.tick
        start = plan["begin"] + plan["delivery"]
        close = plan["begin"] + plan["window"] - plan["restart"]
        close = min(close, step.get("latest_finish", close))
        group = (plan["plan"], order.get("team"))
        briefing = order.get("briefing", 0)
        temporary = self.temporary
        existing = self.briefings.get(group) if briefing else None
        split_meeting = bool(briefing and self.split_groups and plan.get("allow_split_briefing"))
        if existing and existing["finish"] - existing["begin"] != briefing:
            raise ValueError(f"{group} 的交底时长冲突")
        base = dict(plant=plan["plant"], unit=plan["unit"], equipment=order["equipment"],
                    order=oid, step=sid, allow_night=plan.get("allow_night", False))
        if "overtime" in plan:
            base["overtime"] = plan["overtime"]
        if self.case.get("strict_overtime") and ("overtime" in order or "overtime" in step):
            base["overtime"] = authorized_overtime(plan,order,step)
        earliest = max(ready, step.get("earliest", start),
                       existing["finish"] if existing else start + briefing)
        earliest = ceil(earliest / tick) * tick
        waiting = step.get("kind") == "wait"
        can_split = not waiting and step.get("split", True)
        can_change = not waiting and step.get("change", True)
        duration = step["minutes"]
        demand = step["crew"]
        allowed = self.staff
        blocked = [part for conflict in self.conflicts[oid] for part in self.by_order[conflict]]
        prior = self.published.get(key, [])
        modes = self.partial.get(key, set())
        fixed_times = bool(prior) and key in self.pinned and ("time" in modes or key in self.locked)
        fixed_crew = bool(prior) and key in self.pinned and ("workers" in modes or key in self.locked)
        if fixed_times:
            earliest = max(earliest,prior[0]["begin"])
            close = min(close,prior[-1]["finish"])
        certs = step.get("certificates", {})
        def valid(wid, role, a, b):
            person = allowed[wid]
            if self.arrival_ready and a < self.arrival_ready.get((oid,wid),a):
                return False
            return (qualified(person,role,a,b) and
                    (role not in certs or certified(person,certs[role],a,b)))

        # 工序试排过程中已发布安排与交接人选随时刻改变，其余排序键只计算一次。
        def preference(wid, role):
            w = allowed[wid]
            return (w.get("simulated",False), w.get("company") != order.get("company"),
                    wid in self.scarce and self.scarce[wid] != role,
                    penalty(self.case,order,w,role),
                    self.prefer_same_trade and wid not in self.crew_seen[oid,role],
                    wid not in self.crew_seen[oid],
                    *load_key(self.load_groups,w,role,self.worked))

        def candidates(role, ws, a, b, previous):
            people = [w for w in ws if valid(w,role,a,b)]
            if fixed_crew:
                offset = duration-left
                for r in prior:
                    span = r["finish"]-r["begin"]
                    if offset < span:
                        return [w for w in people if w in r["crew"].get(role,[])]
                    offset -= span
                return []
            if prior:
                preferred = {w for r in prior if r["begin"] <= a and b <= r["finish"]
                             for w in r["crew"].get(role, [])}
                people.sort(key=lambda w:(key in self.locked and w not in preferred,
                                          w not in previous,w not in preferred))
            elif previous:
                people.sort(key=lambda w:w not in previous)
            return people

        roles = []
        for trade, count in demand.items():
            level, n = step.get("grades", {}).get(trade, (0, 0))
            pool = sorted((wid for wid in self.by_trade[trade] if self.scope=="company" or
                           allowed[wid].get("company")==order.get("company")),
                          key=lambda wid:preference(wid,trade))
            graded = [w for w in pool if allowed[w]["trades"][trade] >= level] if n else pool
            for i in range(count):
                eligible = graded if i<n else pool
                if not eligible:
                    return False
                roles.append((trade, eligible))
        roles.sort(key=lambda r: len(r[1]))

        if fixed_times and earliest != prior[0]["begin"]:
            return False
        origins = [earliest] if fixed_times and earliest+duration<=close else range(earliest,close-duration+1,tick)
        for origin in origins:
            self._check_time()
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
                if split_meeting:
                    taken = dict(existing.get("attendance",{})) if existing else {}
                work, first_crew, last_crew = [], None, {}
                t, left, streak = origin, duration, 0
                while left and t + left <= close:
                    self._check_time()
                    length = tick if can_change else (
                        left if not can_split else min(left, tick))
                    stop = t + length
                    if fixed_times and not any(r["begin"]<=t and stop<=r["finish"] for r in prior):
                        if not can_split or not work:
                            break
                        t += tick
                        streak = 0
                        continue
                    needs = {}
                    def available(wid):
                        if wid not in needs:
                            attend = briefing and wid not in roster and (oid,wid) not in temporary
                            if self._blocked(wid,t,stop) or (not split_meeting and attend and
                                                          self._blocked(wid,when,when+briefing)):
                                needs[wid] = []
                                return False
                            events = []
                            if attend:
                                events.append(dict(base, worker=wid, order=f"交底-{group[0]}-{group[1]}",
                                                   step="交底", equipment="*", kind="briefing",
                                                   begin=when, finish=when + briefing))
                            switched = (t > origin and bool(last_crew)
                                        and not any(wid in ids for ids in last_crew.values()))
                            events.append(dict(base, worker=wid, kind="work", begin=t, finish=stop,
                                               handover=switched))
                            if split_meeting and attend:
                                # 只在已授权的第二次构造中启用。先试现有批次，再找完整交底时段。
                                choices = dict.fromkeys([when,*taken.values(),*range(start,t-briefing+1,tick)])
                                needs[wid] = []
                                for meeting in choices:
                                    self._check_time()
                                    if meeting+briefing>t or self._blocked(wid,meeting,meeting+briefing):
                                        continue
                                    events[0].update(begin=meeting,finish=meeting+briefing)
                                    check = self._cal(wid, added[wid]+events)
                                    if check["ok"] and not check["warnings"]:
                                        needs[wid] = events
                                        break
                            else:
                                check = self._cal(wid, added[wid] + events)
                                needs[wid] = events if check["ok"] else []
                        return bool(needs[wid])

                    chosen = None
                    if not _overlap(blocked, t, stop):
                        if first_crew is not None and not can_change:
                            if all(available(w) and valid(w, r, t, stop)
                                   for r,ws in first_crew.items() for w in ws):
                                chosen = first_crew
                        else:
                            slots = [(r,candidates(r,ws,t,stop,last_crew.get(r,()))) for r,ws in roles]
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
                            if (oid,wid) in temporary:
                                continue
                            if split_meeting and wid not in roster:
                                taken[wid] = needs[wid][0]["begin"]
                            roster.add(wid)
                    if (work and work[-1]["finish"] == t and work[-1]["crew"] == chosen
                            and not (fixed_times and any(r["begin"]==t for r in prior))):
                        work[-1]["finish"] = stop
                    else:
                        work.append(dict(order=oid, step=sid, begin=t, finish=stop, crew=chosen))
                    left -= length
                    streak += length
                    last_crew = chosen
                    t = stop
                if left:
                    continue
                if self.resources is not None and not self.resources.reserve(key,work):
                    continue
                for wid, changes in added.items():
                    if changes:
                        if self._undo is not None:
                            self._undo.setdefault(wid,(len(self.history[wid]),self.worked[wid]))
                        self.history[wid].extend(changes)
                        self.crew_seen[oid].add(wid)
                        self.worked[wid] += sum(e["finish"] - e["begin"] for e in changes)
                if briefing:
                    self.briefings[group] = dict(plan=group[0], team=group[1], begin=when,
                                                 finish=when + briefing, workers=sorted(roster))
                    if split_meeting:
                        self.briefings[group]["attendance"] = taken
                self.rows.extend(work)
                for row in work:
                    for role,ids in row["crew"].items():
                        self.crew_seen[oid,role].update(ids)
                self.by_order[oid].extend((r["begin"], r["finish"]) for r in work)
                self.end[key] = work[-1]["finish"]
                return True
        return False

    def schedule_group(self, ids):
        # 只有前置计数归零时才入队。保留原优先顺序，避免每道工序遍历整张图。
        ready, remaining = [], {}
        followers, waiting = defaultdict(list), defaultdict(list)
        def push(k):
            plan = self.plans[k[0]]
            deadline = plan["begin"] + plan["window"]
            heappush(ready,(min(deadline,self.steps[k]["latest_finish"])
                      if "latest_finish" in self.steps[k] else float("inf"),
                      k not in self.locked and k not in self.partial, not plan.get("key_unit",False),deadline,
                      self.sequence[k[0]],-self.steps[k]["minutes"],k))
        for oid in ids:
            for k in self.by_id[oid]:
                remaining[k] = 0
                for dep in self.pred[k]:
                    if dep not in self.end:
                        followers[dep].append(k)
                        remaining[k] += 1
                for group in self.briefing_links.get(k,()):
                    if group not in self.briefings:
                        waiting[group].append(k)
                        remaining[k] += 1
                if not remaining[k]:
                    push(k)
        processed = 0
        while ready:
            self._check_time()
            key = heappop(ready)[-1]
            release = max((self.end[k] for k in self.pred[key]), default=self.plans[key[0]]["begin"])
            for group in self.briefing_links.get(key,()):
                release = max(release,self.briefings[group]["finish"])
            if not self._try_step(key, release):
                return False
            processed += 1
            group = self.plans[key[0]]["plan"],self.orders[key[0]].get("team")
            if group in waiting and group in self.briefings:
                followers[key].extend(waiting.pop(group))
            for child in followers[key]:
                remaining[child] -= 1
                if not remaining[child]:
                    push(child)
        return processed==len(remaining)

    def _try_orders(self, group):
        # group 只含尚未排入的整单。历史与施工行只追加，交底记录整条替换。
        # 失败只撤销这次追加的部分，不复制整份历史排班。
        start = len(self.rows)
        previous = self.briefings.copy()
        token = self.resources.mark() if self.resources is not None else None
        journal = self._undo = {}
        try:
            if self.schedule_group(group):
                return True
        finally:
            self._undo = None
        del self.rows[start:]
        if self.resources is not None:
            self.resources.rollback(token)
        for wid,(size,minutes) in journal.items():
            del self.history[wid][size:]
            self.worked[wid] = minutes
        self.briefings = previous
        for oid in group:
            self.by_order.pop(oid,None)
            self.crew_seen.pop(oid,None)
            for key in self.by_id[oid]:
                self.end.pop(key,None)
                for role in self.steps[key]["crew"]:
                    self.crew_seen.pop((oid,role),None)
        return False

    def run(self):
        mandatory = self.required & self.orders.keys()
        if self.pinned:
            from .intake import _reach
            protected = {k[0] for k in self.pinned if k[0] in self.orders}
            mandatory.update(_reach(protected,{k:[d["order"] for d in o.get("requires",[])]
                                               for k,o in self.orders.items()}))
        if not self.schedule_group(mandatory):
            return None
        picked = set(mandatory)
        def optional_order(k):
            order = self.orders[k]
            effort = sum(s["minutes"]*sum(s["crew"].values()) for s in order["steps"])
            # 对独立、同岗位的单工序清单，优先放入短单以提高同等级完成数。
            return (order["priority"],not self.plans[k].get("key_unit",False),
                    effort if simple else 0,self.sequence[k])
        simple = (len(self.case["plans"])==1 and not self.locked and not self.published
                  and all(len(o["steps"])==1 and not o.get("requires") and not o.get("briefing")
                          and "latest_finish" not in o["steps"][0] for o in self.orders.values()))
        for oid in sorted(self.orders,key=optional_order):
            if oid in picked:
                continue
            group, todo = {oid}, [oid]
            while todo:
                for d in self.orders[todo.pop()].get("requires", []):
                    if d["order"] not in picked | group:
                        todo.append(d["order"])
                        group.add(d["order"])
            # Trial whole optional closure; roll it back atomically if one step fails.
            if self._try_orders(group):
                picked.update(group)
            else:
                # 首轮长工序可能占满可用时段。再试一次预留新增单的窄窗口，
                # 必做与此前已选的整单全部重新满足才接收；失败保持原安排。
                if any("latest_finish" in s for o in group for s in self.orders[o]["steps"]):
                    trial = Builder(self.case, self.scope, allow_simulated=self.allow_simulated,
                                    deadline=self.deadline, prefer_same_trade=self.prefer_same_trade)
                    trial.split_groups = self.split_groups
                    if trial.schedule_group(picked | group):
                        self.history, self.by_order = trial.history, trial.by_order
                        self.resources = trial.resources
                        self.briefings, self.rows = trial.briefings, trial.rows
                        self.crew_seen, self.worked, self.end = trial.crew_seen, trial.worked, trial.end
                        picked.update(group)
        meetings = []
        for row in self.briefings.values():
            if not row["workers"]:
                continue
            if "attendance" not in row:
                meetings.append(row)
                continue
            times = defaultdict(list)
            for wid,begin in row["attendance"].items():
                times[begin].append(wid)
            for begin,workers in sorted(times.items()):
                meetings.append(dict(plan=row["plan"],team=row["team"],workers=sorted(workers),
                                     begin=begin,finish=begin+row["finish"]-row["begin"]))
        return self.rows, meetings, picked


def validate_dispatch(case, rows, briefings, scope="company", *, allow_simulated=False):
    """Reconstruct staffing, durations and node times from the exported intervals."""
    case = apply_calendars(case)
    if scope not in ("unit", "company"):
        raise ValueError("scope 须为 unit 或 company")
    orders, plans, steps, required, defects, _, _ = prepare(case)
    temporary = temporary_index(case,orders,plans)
    temp_starts = {}
    staff = {w["id"]: w for w in case["workers"]}
    events = list(case.get("events", []))
    errors, bags, assigned = [], defaultdict(list), defaultdict(list)
    for p in case["plans"]:
        if "allowed_windows" in p and not any(
                a <= p["begin"] and p["begin"] + p["window"] <= b for a,b in p["allowed_windows"]):
            errors.append(f"{p['plan']} 不在允许停机窗口内")
    picked, by_node = set(), defaultdict(list)
    attendance = {}
    for meeting in briefings:
        if isinstance(meeting.get("workers"),list) and type(meeting.get("finish")) is int:
            for wid in meeting["workers"]:
                if isinstance(wid,str):
                    attendance[meeting.get("plan"),meeting.get("team"),wid]=meeting["finish"]
    for oid, order in orders.items():
        if "_briefing_node" in order:
            if plans[oid].get("allow_split_briefing"):
                continue
            for item in briefings:
                if (item.get("plan")==plans[oid]["plan"] and item.get("team")==order["team"]
                        and type(item.get("finish")) is int):
                    by_node[oid,order["_briefing_node"]].append(item["finish"])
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
        if "_briefing_node" in orders[oid] and plans[oid].get("allow_split_briefing"):
            # 显式交底节点由该单实际参加人的交底完成时刻决定，其他班次不替代该节点。
            if isinstance(r.get("crew"),dict):
                for ids in r["crew"].values():
                    for w in ids if isinstance(ids,list) else []:
                        if isinstance(w,str):
                            end = attendance.get((plans[oid]["plan"],orders[oid]["team"],w))
                            if end is not None:
                                by_node[oid,orders[oid]["_briefing_node"]].append(end)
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
    first_use, attended = {}, defaultdict(set)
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
            if p.get("allow_split_briefing") and step["start"]==o.get("_briefing_node"):
                # 本单每人分别核验；跨单引用仍须等到本单全部交底结束。
                deps = []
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
                        or (staff[w].get("simulated") and not allow_simulated)
                        or not certified(staff[w],step.get("certificates",{}).get(t,[]),a,b)
                        or (scope == "unit" and (not o.get("company") or
                            staff[w].get("company") != o.get("company")))):
                        errors.append(f"{k} {w} 资格或调度范围不符")
                        continue
                    event = dict(kind="work", worker=w, trade=t, order=oid, step=k[1],
                                 unit=p["unit"], plant=p["plant"], equipment=o["equipment"],
                                 begin=a, finish=b, allow_night=p.get("allow_night", False),
                                 handover=prev is not None and w not in {i for i, _ in prev})
                    if "overtime" in p:
                        event["overtime"] = p["overtime"]
                    if case.get("strict_overtime") and ("overtime" in o or "overtime" in step):
                        event["overtime"] = authorized_overtime(p,o,step)
                    events.append(event)
                    if (oid,w) in temporary:
                        temp_starts[oid,w] = min(temp_starts.get((oid,w),a),a)
                    if o.get("briefing"):
                        g = p["plan"], o["team"]
                        if (oid,w) not in temporary:
                            coverage[g].add(w)
                        first_use[g,w] = min(first_use.get((g,w),a),a)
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
        if g not in info or (g in seen and not info[g][0].get("allow_split_briefing")):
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
        if (a < p["begin"] + p["delivery"] or b - a != duration or not roster
                or len(set(roster))!=len(roster) or not set(roster)<=coverage[g]
                or attended[g].intersection(roster)
                or any(b>first_use.get((g,w),a) for w in roster)
                or (not p.get("allow_split_briefing") and b>limits[g])):
            errors.append(f"{g} 交底覆盖或时间错误")
            continue
        attended[g].update(roster)
        for w in roster:
            event = dict(kind="briefing", worker=w, order=f"交底-{g[0]}-{g[1]}", step="交底",
                         plant=p["plant"], unit=p["unit"], equipment="*", begin=a, finish=b,
                         allow_night=p.get("allow_night", False))
            if "overtime" in p:
                event["overtime"] = p["overtime"]
            events.append(event)
    if set(info) - seen:
        errors.append("缺少班组交底")
    for g in coverage:
        if attended[g]!=coverage[g]:
            errors.append(f"{g} 交底覆盖或时间错误")
    timeline = audit_timeline(dict(rules=case["rules"], events=events, workers=case["workers"]))
    errors.extend(timeline["errors"])
    notes={}
    if temporary:
        records,pending=review_temporary(temporary,temp_starts,timeline,attendance,seen,orders)
        notes.update(temporary_briefings=records,temporary_review=pending)
        errors.extend(pending)
    personnel_ok = not (errors or defects or timeline["warnings"])
    conditions = review(case,rows,errors)
    if conditions or temporary:
        notes.update(conditions,personnel_verified=personnel_ok)
        notes["constraints_verified"]=bool(personnel_ok and conditions.get("constraints_verified",True))
    return dict(ok=not errors, errors=errors, defects=defects, timeline=timeline,
                splits=splits, replacements=replacements, **notes)


def dispatch(case, scope="company", *, allow_simulated=False, deadline=None, prefer_same_trade=True):
    case = apply_calendars(case)
    if scope not in ("unit", "company"):
        raise ValueError("scope 须为 unit 或 company")
    if _executing(case):
        return dict(status="review", verified=False, execution=execution_snapshot(case),
                    message="执行期间只核对已知事实，不重排已下发工作")
    if "external" in case:
        from .external import audit_external
        check_external=audit_external(case)
        if not check_external["ok"]:
            return dict(status="review",verified=False,errors=check_external["errors"],
                        external_review=check_external,constraints_verified=False,
                        message="停机窗口与已知外部约束冲突，需另选时间或由管理组协调。")
    if scope=="unit" and any(not isinstance(item.get("company"),str) or not item["company"].strip()
                for item in [*case["workers"],*(o for p in case["plans"] for o in p["orders"])]):
        return dict(status="review", verified=False, message="缺少人员或委托单的单位归属，无法核实自排范围")
    b = Builder(case, scope, allow_simulated=allow_simulated, deadline=deadline,
                prefer_same_trade=prefer_same_trade)
    if len({w["id"] for w in case["workers"]}) != len(case["workers"]):
        raise ValueError("人员编号重复")
    for w in case["workers"]:
        if not w.get("id") or any(type(i) is not int or i < 0 for i in w["trades"].values()):
            raise ValueError("人员编号或工种等级异常")
    baseline = audit_timeline(dict(rules=case["rules"], workers=case["workers"],
                                   events=case.get("events", [])))
    if not baseline["ok"]:
        return dict(status="invalid", errors=baseline["errors"], verified=False)
    from .team_candidate import team_rows
    b._check_time()
    grouped = None if b.completed or b.partial or b.temporary else team_rows(b)
    assignment, check, construction = None, None, "general"
    if grouped:
        audit = validate_dispatch(case, grouped, [], scope, allow_simulated=allow_simulated)
        if (audit["ok"] and not audit["defects"] and not audit["timeline"]["warnings"]
                and not _policy_errors(case, grouped, [])):
            assignment, check = (grouped, [], set(b.orders)), audit
            construction = "home_teams"
    if assignment is None:
        assignment = b.run()
    if (assignment is None and "briefing_strategy" not in case and not b.defects and
            any(o.get("briefing") and o["steps"][0].get("earliest",0) >
                b.plans[k]["begin"] + b.plans[k]["delivery"] + o["briefing"]
                for k,o in b.orders.items())):
        # 只在默认早交底未排出时尝试推迟到首道作业前。仍按原输入验证。
        b._check_time()
        retry = Builder(dict(case, briefing_strategy="release"), scope,
                        allow_simulated=allow_simulated, deadline=deadline, prefer_same_trade=prefer_same_trade)
        assignment = retry.run()
        construction = "release_retry"
    if (not b.defects and any(p.get("allow_split_briefing") for p in case["plans"])
            and (assignment is None or assignment[2]!=b.orders.keys())):
        b._check_time()
        retry = Builder(case,scope,allow_simulated=allow_simulated,deadline=deadline,
                        prefer_same_trade=prefer_same_trade)
        retry.split_groups = True
        candidate = retry.run()
        def count(item):
            return tuple(sum(b.orders[k]["priority"]==p for k in item[2]) for p in ("P1","P2"))
        if candidate and (not assignment or count(candidate)>count(assignment)):
            audit = validate_dispatch(case,candidate[0],candidate[1],scope,allow_simulated=allow_simulated)
            if (audit["ok"] and not audit["timeline"]["warnings"] and
                    not _policy_errors(case,candidate[0],candidate[1])):
                assignment,check,construction = candidate,audit,"authorized_batches"
    if assignment is None and len(case["plans"])>1 and not b.defects and not b.temporary:
        from .team_candidate import equipment_crews
        backup = equipment_crews(b)
        if backup:
            proposed, talks = backup
            audit = validate_dispatch(case,proposed,talks,scope,allow_simulated=allow_simulated)
            if (audit["ok"] and not audit["defects"] and not audit["timeline"]["warnings"]
                    and not _policy_errors(case,proposed,talks)):
                assignment, check = (proposed,talks,set(b.orders)),audit
                construction = "equipment_crews"
    if assignment is None:
        if b.resources is not None:
            # 以去掉设备限制后的实名候选定位设备短缺，不把对照方案当成可派工结果。
            comparison=dispatch(dict(case,resource_mode="check"),scope,allow_simulated=allow_simulated,
                                deadline=deadline,prefer_same_trade=prefer_same_trade)
            if comparison.get("verified") and comparison.get("status")=="feasible":
                diagnostic=dict(comparison["resource_review"],mode="joint")
                if not diagnostic["verified"]:
                    return dict(status="unknown",verified=False,constraints_verified=False,
                                resource_review=diagnostic,personnel_verified=True,
                                personnel_trial=dict(rows=comparison["rows"],briefings=comparison["briefings"]),
                                message="人员可排，设备冲突。请错峰、增调设备或协调延长窗口。未证明无解。")
        if b.pinned:
            return dict(status="review", verified=False, defects=b.defects,
                        errors=["缺少锁定原安排或锁定与本次约束冲突，需管理组核实"])
        return dict(status="unknown", verified=False, defects=b.defects,
                    message="在当前次序下未构造出必做方案，不能据此断定无解")
    rows, briefings, picked = assignment
    if check is None:
        check = validate_dispatch(case, rows, briefings, scope, allow_simulated=allow_simulated)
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
    from .protection import eligible_deferrals
    from .service import demand
    extra = {}
    if b.load_groups is not None:
        from .workload import load_report
        minutes = defaultdict(int)
        for row in rows:
            for crew in row["crew"].values():
                for wid in crew:
                    minutes[wid] += row["finish"] - row["begin"]
        extra["load_balance"] = load_report(b.load_groups,minutes,briefings)
    result = dict(status="review" if check.get("temporary_review") or
                (resource_mode(case)=="joint" and not check["resource_review"]["verified"]) else
                ("partial" if b.defects else "invalid") if not check["ok"] else
                ("review" if b.defects or timeline["warnings"] else "feasible"),
                scope=scope, verified=check["ok"], selected=sorted(picked), construction=construction,
                completed=b.completed,
                deferred=sorted(b.orders.keys() - picked), required=sorted(b.required),
                eligible_deferrals=eligible_deferrals(case,b.orders,b.required), demand=demand(rows),
                rows=rows, briefings=briefings, borrowed=borrowed, people=len(people),
                resume=times, **extra, **check)
    return annotate(result,case)
