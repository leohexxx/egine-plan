"""计划窗口、滚动需求、扫码履历。所有结果仅用于测算，不写回输入。

独立运行方式见 docs/预测与履历.md。按厂区当地日期计算，窗口以分钟表示。
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import mean

_DAY = timedelta(days=1)
_TYPES = {"定修", "年修", "日修"}


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError(f"日期须为 YYYY-MM-DD，收到 {value!r}")
    return date.fromisoformat(value)


def _integer(n, minimum=0, maximum=None):
    if type(n) is not int or n < minimum or (maximum is not None and n > maximum):
        raise ValueError(f"整数超出范围 {n!r}")
    return n


def _flag(row, name, default=False):
    value = row.get(name, default)
    if type(value) is not bool:
        raise ValueError(f"{name} 只能为 true 或 false")
    return value


def _key(row, name):
    value = row.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"缺少有效标识 {name}")
    return value


def _index(rows, key="id"):
    found = {}
    for row in rows:
        ident = _key(row, key)
        if ident in found:
            raise ValueError(f"{key} 重复 {ident}")
        found[ident] = row
    return found


def _experience(data, as_of, plans):
    """按开工事件去重。完工仅作项目状态标记，不能推断所有人的工时。"""
    workers = _index(data.get("workers", []))
    phones = _index((w for w in workers.values() if w.get("phone")), "phone")
    refs = {oid: (_key(o, "plan"), _key(o, "standard"))
            for oid, o in _index(data.get("scan_orders", [])).items()}
    for pid, plan in plans.items():
        for oid, order in _index(plan.get("orders", [])).items():
            ref = (pid, _key(order, "standard"))
            if refs.setdefault(oid, ref) != ref:
                raise ValueError(f"委托单 {oid} 对应多个计划或标准项目")

    starts = defaultdict(set)
    day_ends = defaultdict(set)
    project_ends = {}
    for event in data.get("scans", []):
        day = _day(event["date"])
        if day > as_of:
            continue
        oid = _key(event, "order")
        wid = event.get("worker")
        if "phone" in event:
            person = phones.get(event["phone"])
            if not person or (wid is not None and person["id"] != wid):
                raise ValueError("扫码手机号无法唯一匹配人员")
            wid = person["id"]
        if oid not in refs or wid not in workers:
            raise ValueError(f"扫码人员或单号不存在 {wid}/{oid}")
        if workers[wid].get("simulated"):
            raise ValueError(f"模拟人员不能作为实际扫码履历来源 {wid}/{oid}")
        if event["event"] == "start":
            starts[oid, wid].add(day.isoformat())
        elif event["event"] == "day_end":
            day_ends[oid].add(day.isoformat())
        elif event["event"] == "project_end":
            if project_ends.setdefault(oid, day.isoformat()) != day.isoformat():
                raise ValueError(f"项目 {oid} 完工日期冲突")
        else:
            raise ValueError(f"扫码类型无效 {event['event']}")

    people, teams = {}, {}
    by_plan, by_order = defaultdict(set), defaultdict(set)
    for (oid, wid), days in sorted(starts.items()):
        pid, sid = refs[oid]
        if oid in project_ends and max(days) > project_ends[oid]:
            raise ValueError(f"委托单 {oid} 出现完工后开工记录")
        by_plan[pid].add(wid)
        by_order[oid].add(wid)
        team = _key(workers[wid], "team")
        for table, key in ((people, wid), (teams, team)):
            counts = table.setdefault(key, {}).setdefault(sid, dict(visits=0, days=0))
            counts["visits"] += 1
            counts["days"] += len(days)
    from .experience import apply_team_periods, team_review
    teams = apply_team_periods(workers, refs, starts, teams)
    status = {oid: dict(plan=pid, standard=sid, workers=sorted(by_order[oid]),
                        day_ends=sorted(day_ends[oid]), project_end=project_ends.get(oid))
              for oid, (pid, sid) in refs.items()}
    profiles = {wid: dict(history=sorted(people.get(wid, {})),
                          team_history=sorted(sid for sid, count in teams.get(w.get("team"), {}).items()
                                              if count["visits"]))
                for wid, w in workers.items()}
    return dict(people=people, teams=teams, profiles=profiles, orders=status,
                team_review=team_review(workers, starts),
                plan_headcount={p: len(ids) for p, ids in by_plan.items()})


class _Calendar:
    def __init__(self, spec):
        self.week = {_integer(n, 1, 7) for n in spec.get("weekdays", [1, 2, 3, 4, 5])}
        self.off = {_day(d) for d in spec.get("holidays", [])}
        self.on = {_day(d) for d in spec.get("makeup", [])}
        if not self.week or self.off & self.on:
            raise ValueError("必须有正常工作日，且休假与调休上班不可重叠")

    def cutover(self, stop):
        days = 8
        while days:
            stop -= _DAY
            if stop in self.on or (stop.isoweekday() in self.week and stop not in self.off):
                days -= 1
        return stop


def _months(day, offset):
    # 按自然月，月末没有同日时取该月最后一天。
    y, m = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))


def _opening(day, category, work):
    if category == "年修":
        return _months(day, -2)
    if category == "日修":
        return day - _DAY * (day.weekday() + 4)  # 上周四（须在此之前制定）
    return work.cutover(day)


def _span(item):
    start = datetime.fromisoformat(_day(item["date"]).isoformat())
    start += timedelta(minutes=_integer(item.get("start_minute", 0), 0, 1439))
    return start, start + timedelta(minutes=_integer(item["window"], 1))


def _versions(plan, work, as_of, simulate):
    """按生效日推进阶段，留住每一版已经越过的切换点。"""
    category = _key(plan, "category")
    if category not in _TYPES:
        raise ValueError("计划类别仅支持 定修、年修、日修")
    for key in ("unit", "type"):
        _key(plan, key)
    current = dict(date=plan["date"], start_minute=plan.get("start_minute", 0),
                   window=plan["window"])
    actual = _flag(plan, "actual_only") or category == "日修"
    cancelled = False
    releases = []
    changes = list(plan.get("changes", []))
    if simulate and "proposal" in plan:
        latest = changes[-1] if changes and changes[-1]["effective"] == as_of.isoformat() else {}
        changes.append(dict(plan["proposal"], effective=as_of.isoformat(),
                            effective_minute=latest.get("effective_minute", 0)))
    prev = datetime.min
    for revision in changes:
        effective = _day(revision["effective"])
        from_time = datetime.combine(effective, datetime.min.time())
        from_time += timedelta(minutes=_integer(revision.get("effective_minute", 0), 0, 1439))
        if cancelled or from_time < prev or effective > as_of:
            raise ValueError("变更必须按生效日先后录入且不可晚于测算日，正式撤销后不能继续改期")
        prev = from_time
        old_start, old_end = _span(current)
        if category == "定修" and effective >= work.cutover(old_start.date()):
            actual = True
        cancelled = _flag(revision, "cancelled")
        for field in current:
            if field in revision:
                current[field] = revision[field]
        if cancelled or (old_start, old_end) != _span(current):
            # 正式版本按变更生效时刻释放，不能覆盖之前已发生的部分。
            if from_time < old_end:
                releases.append([max(old_start, from_time).isoformat(timespec="minutes"),
                                 old_end.isoformat(timespec="minutes")])
    start, _ = _span(current)
    opening = _opening(start.date(), category, work)
    actual = actual or (category == "定修" and as_of >= opening)
    phase = "实单" if actual else "预测"
    return dict(plan=plan["plan"], unit=plan["unit"], type=plan["type"], category=category,
                **current, phase="撤销" if cancelled else phase, actual_only=actual,
                opening=opening.isoformat(), released=releases, errors=[], notes=[])


def _replacement_table(data):
    """未传配置时沿用暂行口径。显式空清单表示没有获准的替代关系。"""
    if "replacement_rules" not in data:
        return None
    if not isinstance(data["replacement_rules"], list):
        raise ValueError("replacement_rules 须为已确认的替代关系列表")
    table = {}
    for rule in data["replacement_rules"]:
        pair = tuple(_key(rule, k) for k in ("unit", "longer_type", "shorter_type"))
        if pair in table or pair[1] == pair[2]:
            raise ValueError("长短定修配置重复或类型相同")
        mode = _key(rule, "criterion")
        if mode not in {"overlap", "contains", "same_start"}:
            raise ValueError("未知的长短定修重合口径")
        table[pair] = dict(criterion=mode, confirmed_by=_key(rule, "confirmed_by"))
    return table


def _replacement(longer, shorter, table):
    if (longer["window"] <= shorter["window"] or longer["type"] == shorter["type"]
            or longer["errors"] or shorter["errors"]):
        return None
    if table is None:
        return dict(criterion="overlap", confirmed_by=None)
    rule = table.get((longer["unit"], longer["type"], shorter["type"]))
    if not rule:
        return None
    a, b = _span(longer)
    x, y = _span(shorter)
    if rule["criterion"] == "same_start" and a != x:
        return None
    if rule["criterion"] == "contains" and not (a <= x and y <= b):
        return None
    return dict(rule)


def _resolve_windows(rows, plans, history, simulate, table):
    """不依据历史间隔拒绝候选。仅约束已维护的限制，模拟不改变正式记录。"""
    occupied = defaultdict(list)
    annual = defaultdict(list)
    for pid, r in rows.items():
        p = plans[pid]
        limits = p.get("limits", {})
        if simulate and "proposal" in p:
            if _flag(limits, "locked"):
                r["errors"].append("禁止移动")
            else:
                r["notes"].append("模拟窗口待协调")
        if r["phase"] == "撤销":
            r["notes"].append("已撤销，原单留痕，仅按明确的承接记录处理")
            continue
        d = _day(r["date"])
        if r["category"] == "年修":
            annual[r["unit"], d.year].append(pid)
        if r["category"] == "日修" and p.get("finalized_at"):
            if _day(p["finalized_at"]) >= _day(r["opening"]):
                r["notes"].append("日修周计划未在上周四之前制定")
        if (("earliest" in limits and d < _day(limits["earliest"])) or
                ("latest" in limits and d > _day(limits["latest"]))):
            r["errors"].append("窗口超出明示调整范围")
        if r["category"] == "定修":
            occupied[r["unit"]].append(r)

    for h in history:
        if h["category"] == "年修":
            annual[h["unit"], _day(h["date"]).year].append(h["plan"])
    for ids in annual.values():
        if len(set(ids)) > 1:
            for pid in set(ids).intersection(rows):
                rows[pid]["errors"].append("同一机组同年最多一次年修")

    # 第 87 题暂行处理。保留短定修的单号，不能据此算作施工完成。
    for unit_rows in occupied.values():
        kept = []
        for r in sorted(unit_rows, key=lambda x: (-x["window"], x["plan"])):
            a, b = _span(r)
            overlap = [q for q in kept if _span(q)[0] < b and a < _span(q)[1]]
            rule = _replacement(overlap[0], r, table) if len(overlap) == 1 else None
            if rule:
                longer = overlap[0]
                x, y = _span(longer)
                complete = x <= a and b <= y
                locked = _flag(plans[r["plan"]].get("limits", {}), "locked")
                confirmed = bool(rule["confirmed_by"]) and complete and not locked
                # covered_by 兼容旧报表的暂行候选。只有 confirmed 才能按长修承接。
                r["covered_by"] = longer["plan"]
                next_date = plans[r["plan"]].get("next_short_date")
                if next_date is not None and _day(next_date) <= _day(r["date"]):
                    raise ValueError("已提供的下次短定修日期须晚于本次")
                r["replacement"] = dict(rule, next_short_date=next_date,
                                        full_coverage=complete, confirmed=confirmed)
                if confirmed:
                    r["notes"].append("长修完整覆盖且替代关系已确认，承接须逐单明确")
                else:
                    reason = ("短修已锁定" if locked else "长修未完整覆盖短修" if not complete
                              else "缺少已确认的长短修替代关系")
                    kept.append(r)
                    for row in (r, longer):
                        row["replacement_review"] = True
                        row["notes"].append(reason + "，保留短修和原单待核，不能按替代方案派工")
                        if locked or not complete:
                            row["errors"].append(reason)
                if not next_date:
                    r["notes"].append("下次短定修日期待核实")
            else:
                if overlap:
                    for q in overlap + [r]:
                        q["errors"].append("同机组存在未解决的重叠停机窗口")
                kept.append(r)


def _route_orders(plans, rows, routes, starts, simulate, standards, inclusive=False):
    """保留原单快照。只有明确给出去向且原计划退出，才在承接窗口计算一次。"""
    projected = {k: dict(p, orders=list(p.get("orders", []))) for k, p in plans.items()}
    originals = {pid: {o["id"]: o for o in p["orders"] if _flag(o, "active", True)}
                 for pid, p in projected.items()}
    from .intake import _reach
    from .protection import _fixed
    from .replacement import guard_source, check_deferral
    protected, parents = set(), {}
    for orders in originals.values():
        for oid, item in orders.items():
            if item.get("priority") != "P2" or _fixed(item):
                protected.add(oid)
            parents[oid] = [link["order"] for link in item.get("requires", [])]
    protected = _reach(protected, parents)
    for pid, r in rows.items():
        if r["phase"] == "撤销" or "covered_by" in r:
            r["disposition"] = dict(unresolved=sorted(originals[pid]), decisions=[])
        if "replacement" in r and guard_source(r,plans[pid],starts):
            rows[r["covered_by"]]["replacement_review"] = True
    seen_routes = set()
    for route in routes:
        source = _key(route, "from_plan")
        target = route.get("to_plan")
        action = _key(route, "action")
        if action not in {"archive", "move", "defer", "pending"} or (action != "move" and target is not None):
            raise ValueError("原单去向须明确为归档、延期、待确认或承接")
        confirm = _key(route, "confirmed_by") if action != "pending" else None
        same_occurrence = _flag(route, "same_occurrence")
        if same_occurrence and action != "move":
            raise ValueError("同一次检修改号只适用于承接")
        if source not in rows or action == "move" and _key(route, "to_plan") not in rows:
            raise ValueError("原单或承接计划不存在")
        r = rows[source]
        ids = route.get("orders")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ValueError("请列明涉及的委托单号")
        for oid in ids:
            if oid not in originals[source] or (source, oid) in seen_routes:
                raise ValueError(f"{oid} 未在原实单清单中或去向重复")
            seen_routes.add((source, oid))
        if "replacement" in r and not r["replacement"]["confirmed"]:
            r["notes"].append("替代尚未生效，承接或延期决定暂不应用")
            continue
        if "replacement" in r and action == "archive":
            raise ValueError("长短修替代不能自行归档短修单，请指定承接或延期")
        if "disposition" not in r or (target and (not _usable(rows[target])
                or r.get("covered_by", target) != target)):
            if simulate:
                r["errors"].append("试移窗口后原承接关系失效，需重新协调")
                if target:
                    rows[target]["errors"].append("试移窗口后原承接关系失效，需重新协调")
                continue
            raise ValueError("原计划未退出或未指定有效承接计划")
        if target and any(r[k] != rows[target][k] for k in ("unit", "category")):
            raise ValueError("承接计划须与原计划同机组、同类别")
        if action == "pending":
            continue
        for oid in ids:
            trace = r["disposition"]
            if oid not in trace["unresolved"]:
                raise ValueError(f"{oid} 未在原实单清单中或去向重复")
            item = originals[source][oid]
            if (_fixed(item) or any(_fixed(s) for s in item.get("steps", []))
                    or starts[oid]["workers"] or starts[oid]["project_end"] or starts[oid]["day_ends"]):
                raise ValueError(f"{oid} 已有实施记录，需先核实未完部分")
            trace["unresolved"].remove(oid)
            detail = dict(order=oid, action=action, from_plan=source,
                          to_plan=target, confirmed_by=confirm)
            if action == "defer":
                if oid in protected:
                    raise ValueError(f"{oid} 仅允许延期且不作为受保护前置的 P2 可明确延期")
                detail["next_date"] = route.get("next_date")
                if "replacement" in r:
                    check_deferral(r,detail,item,standards.get(item["standard"],{}),inclusive)
                    trace["decisions"].append(detail)
                    if not detail["confirmed"]:
                        rows[r["covered_by"]]["replacement_review"] = True
                    continue
                following = _day(detail["next_date"]) if detail["next_date"] is not None else None
                current = _day(r["date"])
                if following is not None and following <= current:
                    raise ValueError("延期日期须晚于本次")
                for limit in (item, standards.get(item["standard"], {})):
                    if ((limit.get("latest") and (following or current) > _day(limit["latest"]))
                            or (limit.get("latest") and current >= _day(limit["latest"]))
                            or (following and limit.get("earliest") and following < _day(limit["earliest"]))):
                        raise ValueError(f"{oid} 延期违反明示实施日期限制")
                if not detail["next_date"]:
                    r["notes"].append(f"{oid} 延期未指定下次窗口，请点检员核实")
            trace["decisions"].append(detail)
            if target:
                dest = rows[target]
                item = dict(originals[source][oid])
                if "replacement" in r and (
                        (item.get("earliest") and _day(dest["date"])<_day(item["earliest"]))
                        or (item.get("latest") and _day(dest["date"])>_day(item["latest"]))):
                    dest["errors"].append(f"{oid} 承接日期超出原单实施限制")
                # 原计划例外和下次窗口不沿用。新计划重新检查适用类别及周期。
                item.pop("next_window", None)
                item["approved_exception"] = _flag(route, "approved_exception")
                projected[target]["orders"].append(item)
                dest.setdefault("incoming", []).append(detail)
                detail["same_occurrence"] = same_occurrence
                # 仅明确为同一次检修改号时沿用原阶段，单张承接不改变其它计划的预测口径。
                if same_occurrence and r["actual_only"]:
                    dest.update(actual_only=True, phase="实单")
    for r in rows.values():
        if r.get("disposition", {}).get("unresolved"):
            r["notes"].append("存在未确认去向的原单，不自动迁移或标记完成")
            if "replacement" in r:
                rows[r["covered_by"]]["replacement_review"] = True
                rows[r["covered_by"]]["notes"].append(f"{r['plan']} 有未确认去向的原单，暂缓正式派工")
    return projected

def _family(r):
    return r["unit"], r["category"], r["type"]


def _usable(r):
    return r["phase"] != "撤销" and "covered_by" not in r and not r["errors"]


def _scale(rows, plan, r, history, headcounts):
    similar = [h for h in history if _family(h) == _family(r)]
    quarter = (_day(r["date"]).month - 1) // 3 + 1
    seasonal = [h for h in similar if (_day(h["date"]).month - 1) // 3 + 1 == quarter]
    volumes = [_integer(h["orders"]) for h in seasonal if "orders" in h]
    staffing = [headcounts[h["plan"]] for h in seasonal if h["plan"] in headcounts]
    restorations = [_integer(h["restoration"]) for h in similar if "restoration" in h]
    estimate = plan.get("scale", {})
    r["reference"] = dict(quarter=quarter,
                          expected_orders=estimate.get("orders"),
                          expected_staff=estimate.get("staff"),
                          seasonal_order_mean=mean(volumes) if volumes else None,
                          seasonal_staff_mean=mean(staffing) if staffing else None,
                          restoration_mean=mean(restorations) if restorations else None)
    if "orders" in estimate:
        r["reference"]["actual_minus_expected"] = len(r["orders"]) - _integer(estimate["orders"])
    if r["category"] != "定修" or not _usable(r):
        return
    dates = sorted(_day(h["date"]) for h in similar)
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    bounds = plan.get("interval_reference", [min(gaps), max(gaps)] if gaps else None)
    if bounds is not None and (not isinstance(bounds, list) or len(bounds) != 2
                               or _integer(bounds[0]) > _integer(bounds[1])):
        raise ValueError("历史参考间隔须按最小、最大天数提供")
    r["reference"]["interval_days"] = bounds
    if "type_cycle_months" in plan:
        m = _integer(plan["type_cycle_months"], 1)
        r["reference"]["type_cycle_months"] = m
        r["reference"]["type_due"] = _months(dates[-1], m).isoformat() if dates else None
    d = _day(r["date"])
    # 同日不同次按停机时刻确定先后，日历间隔仍是 0 天。已结束的同日历史算前次。
    before = [(d - dt).days for dt in dates if dt <= d]
    after = [(dt - d).days for dt in dates if dt > d]
    for q in rows.values():
        if (q is r or _family(q) != _family(r)
                or q["phase"] == "撤销" or "covered_by" in q):
            continue
        delta = (_day(q["date"]) - d).days
        if delta < 0 or (delta == 0 and q["start_minute"] < r["start_minute"]):
            before.append(-delta)
        else:
            after.append(delta)
    r["gaps"] = dict(previous=min(before, default=None), following=min(after, default=None))
    limits = plan.get("limits", {})
    for key, gap in r["gaps"].items():
        direction = "距上次" if key == "previous" else "距下次"
        if gap is None:
            continue
        if bounds and not bounds[0] <= gap <= bounds[1]:
            r["notes"].append(f"{direction} {gap} 天，超出历史参考范围")
        if (("min_interval_days" in limits and gap < _integer(limits["min_interval_days"])) or
                ("max_interval_days" in limits and gap > _integer(limits["max_interval_days"]))):
            r["errors"].append(f"{direction} {gap} 天，违反明确间隔限制")


def _applies(s, r):
    return (s["unit"] == r["unit"] and s["category"] == r["category"]
            and ("type" not in s or s["type"] == r["type"]))


def _actuals(r, plan, standards):
    r["orders"] = []
    seen = set()
    for order in plan.get("orders", []):
        if not _flag(order, "active", True):
            continue
        sid = order["standard"]
        if sid in seen:
            raise ValueError(f"{r['plan']} 同一标准项目不能重复开单 {sid}")
        seen.add(sid)
        if order.get("priority") not in {"P0", "P1", "P2"}:
            raise ValueError(f"{order['id']} 缺少有效的委托单优先级")
        s = standards.get(sid)
        snapshot = dict(id=order["id"], standard=sid, priority=order["priority"])
        if s is None:
            r["errors"].append(f"{order['id']} 缺少标准项目 {sid}")
        else:
            snapshot.update(kind=s["kind"], equipment=s.get("equipment"),
                            version=order.get("version", s.get("version")))
            for key, label in (("equipment", "设备"), ("version", "版本")):
                if key in order and key in s and order[key] != s[key]:
                    r["errors"].append(f"{order['id']} {label}与标准项目不一致")
            if s["unit"] != r["unit"]:
                r["errors"].append(f"{order['id']} 机组与标准项目不一致")
            elif not _applies(s, r):
                if _flag(order, "approved_exception"):
                    r["notes"].append(f"{order['id']} 按已确认例外加开")
                else:
                    r["errors"].append(f"{order['id']} 项目类型不符，点检员须核实")
        r["orders"].append(snapshot)


def _period(s, inclusive):
    """日粒度。默认正好提前半周期或延后整周期落在界外，现场可传明示边界。"""
    if not s.get("last_done"):
        return None
    last = _day(s["last_done"])
    if ("cycle_days" in s) == ("cycle_months" in s):
        raise ValueError(f"{s['id']} 项目周期须在 cycle_days 和 cycle_months 中选择一项")
    if "cycle_months" in s:
        months = _integer(s["cycle_months"], 1)
        due = _months(last, months)
        n = (due - last).days
        following = _months(last, 2 * months)
    else:
        n = _integer(s["cycle_days"], 1)
        due = last + n * _DAY
        following = due + n * _DAY
    first = due - ((n if inclusive else n - 1) // 2) * _DAY
    last_allowed = following if inclusive else following - _DAY
    if "earliest" in s:
        first = _day(s["earliest"])
    if "latest" in s:
        last_allowed = _day(s["latest"])
    if first > last_allowed:
        raise ValueError(f"{s['id']} 项目周期允许边界倒置")
    return first, due, last_allowed


def _defer(order, latest, r, rows, s, manual_next):
    day = _day(r["date"])
    next_day = _day(manual_next) if manual_next else None
    if next_day and next_day <= day:
        r["notes"].append(f"{order['id']} 下次适用窗口未晚于本次，按最新计划重新核对")
        next_day = None
    if next_day is None:
        next_day = min((_day(q["date"]) for q in rows.values()
                        if _usable(q) and _applies(s, q) and _day(q["date"]) > day), default=None)
    status = ("下次窗口未知" if next_day is None else
              "可能超周期" if next_day > latest else "未超最晚期限")
    if next_day is None or next_day > latest:
        r["notes"].append(f"{order['id']} 暂缓后{status}，请点检员核对优先级")
    return dict(order=order["id"], latest=latest.isoformat(),
                next_window=next_day.isoformat() if next_day else None, status=status)


def _cycles(r, standards, data):
    """实单期也保留超期校验，但不重建预测候选。"""
    d = _day(r["date"])
    r.update(cycles=[], periodic_candidates=[], deferral_checks=[])
    if r["phase"] == "撤销" or "covered_by" in r:
        return
    orders = {o["standard"]: o for o in r["orders"]}
    for sid, s in standards.items():
        if s["kind"] != "周期":
            continue
        actual = orders.get(sid)
        if actual is None and (r["phase"] != "预测" or not _applies(s, r)):
            continue
        dates = _period(s, _flag(data, "boundary_inclusive"))
        if not dates:
            r["notes"].append(f"{sid} 缺上次实际实施日，周期待核实")
            if actual and (("earliest" in s and d < _day(s["earliest"])) or
                           ("latest" in s and d > _day(s["latest"]))):
                r["errors"].append(f"{actual['id']} 不在明示实施日期内")
            if actual and "latest" in s:
                r["cycles"].append(dict(standard=sid, earliest=s.get("earliest"),
                                        due=None, latest=s["latest"], actual=actual["id"]))
            continue
        first, due, last = dates
        if d < first or d > last:
            if actual:
                r["errors"].append(f"{actual['id']} 不在允许实施日期内")
            elif d > last:
                r["notes"].append(f"{sid} 已超过最晚实施日，需协调")
            elif _flag(s, "carry"):
                r["notes"].append(f"{sid} 上次未实施，本次仍早于允许日期")
            else:
                continue
        elif actual is None:
            near = _integer(data.get("near_days", 0))
            if not _flag(s, "carry") and (due - d).days > near:
                continue
            r["periodic_candidates"].append(sid)
        r["cycles"].append(dict(standard=sid, earliest=first.isoformat(),
                                due=due.isoformat(), latest=last.isoformat(),
                                actual=actual["id"] if actual else None))


def _summary(r, rows, plan, standards):
    r["usable"] = _usable(r)
    r["dispatch_ready"] = r["usable"] and not r.get("replacement_review")
    if "disposition" in r:
        pending = set(r["disposition"]["unresolved"]+r["disposition"].get("blocked_deferrals",[]))
        r["retained_orders"] = [o for o in r["orders"] if o["id"] in pending]
        r["pending_count"] = len(r["retained_orders"])
    r["actual_count"] = len(r["orders"])
    forecast = r["phase"] == "预测" and "covered_by" not in r
    restoration = r["reference"]["restoration_mean"]
    if forecast and restoration is None:
        r["notes"].append("无同类恢复项目样本，仅列已知数量")
    actual_restored = sum(o.get("kind") == "恢复" for o in r["orders"])
    r["restoration_remaining"] = max(0, (restoration or 0) - actual_restored) if forecast else 0
    r["basis"] = ("待核实或不参与" if not r["usable"] else "实单" if not forecast else
                  "仅已知需求，未估算恢复余量" if restoration is None else "实单与预测余量")
    r["demand_count"] = (r["actual_count"] + len(r["periodic_candidates"]) +
                         r["restoration_remaining"] if r["usable"] else None)
    current = {o["id"]: o for o in r["orders"]}
    next_dates = {o["id"]: o.get("next_window") for o in plan.get("orders", [])}
    for check in r["cycles"]:
        order = current.get(check["actual"])
        if order and order["priority"] == "P2":
            r["deferral_checks"].append(_defer(order, _day(check["latest"]), r, rows,
                                                standards[order["standard"]], next_dates[order["id"]]))


def forecast(data: dict) -> dict:
    """返回正式窗口、可选移期试算和历史扫码统计。所有版本读取同一份最新实单。"""
    as_of = _day(data["as_of"])
    work = _Calendar(data.get("calendar", {}))
    plans = _index(data.get("plans", []), "plan")
    standards = _index(data.get("standards", []))
    for sid, s in standards.items():
        if (_key(s, "category") not in _TYPES or
                _key(s, "kind") not in {"周期", "恢复", "其他"}):
            raise ValueError(f"{sid} 维标类型有误")
        _key(s, "unit")
        if s.get("last_done") and _day(s["last_done"]) > as_of:
            raise ValueError(f"{sid} 上次实际实施日晚于测算日")
    history = list(_index(data.get("history", []), "plan").values())
    for h in history:
        for name in ("unit", "type", "category"):
            _key(h, name)
        if h["category"] not in _TYPES:
            raise ValueError("历史计划类别无效")
        if _day(h["date"]) > as_of or h["plan"] in plans:
            raise ValueError("历史仅能包含已结束且未在当前计划中重复列入的计划")
    stats = _experience(data, as_of, plans)
    table = _replacement_table(data)

    def snapshot(simulate):
        rows = {pid: _versions(plan, work, as_of, simulate) for pid, plan in plans.items()}
        _resolve_windows(rows, plans, history, simulate, table)
        current = _route_orders(plans, rows, data.get("transfers", []), stats["orders"], simulate,
                                standards,_flag(data,"boundary_inclusive"))
        for pid, row in rows.items():
            _actuals(row, current[pid], standards)
            _scale(rows, current[pid], row, history, stats["plan_headcount"])
            _cycles(row, standards, data)
        for pid, row in rows.items():
            _summary(row, rows, current[pid], standards)
        from .replacement import cycle_updates
        cycle_updates(data,plans,rows,simulate,standards)
        return rows

    result = dict(as_of=as_of.isoformat(), plans=snapshot(False), experience=stats)
    from .retiming import review_dates
    if "dispatch_case" in data or any(p.get("changes") for p in plans.values()):
        result["dispatch_review"] = review_dates(data, result["plans"], stats["orders"])
    if any("proposal" in p for p in plans.values()):
        result["simulation"] = snapshot(True)
        result["simulation_dispatch_review"] = review_dates(data, result["simulation"], stats["orders"])
    return result


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    cli = argparse.ArgumentParser(description="只读测算各机组计划需求与扫码履历")
    cli.add_argument("file", type=Path, help="预测输入 JSON")
    args = cli.parse_args()
    print(json.dumps(forecast(json.loads(args.file.read_text(encoding="utf-8"))),
                     indent=2, ensure_ascii=False))
