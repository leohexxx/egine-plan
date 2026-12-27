"""个人在多计划上的分钟级时间轴。所有区间均为 [begin, finish)，不按自然日切断。"""

from collections import Counter, defaultdict
from .calendar_policy import apply_calendars, authorized_overtime

DAY = 1440
KINDS = ("work", "briefing", "wait", "transfer", "busy")
KEYS = (*KINDS, "total", "normal", "overtime", "night")


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _interval(pair, label):
    _require(isinstance(pair, (list, tuple)) and len(pair) == 2
             and all(type(n) is int for n in pair) and pair[0] < pair[1],
             f"{label} 必须是起点小于终点的整数分钟区间")
    return tuple(pair)


def _merge(rows, label):
    _require(isinstance(rows, (tuple, list)), f"{label} 应为区间列表")
    result = []
    for a, b in sorted(_interval(pair, label) for pair in rows):
        if result and result[-1][1] >= a:
            result[-1] = result[-1][0], max(result[-1][1], b)
        else:
            result.append((a, b))
    return result


def _subtract(a, b, occupied):
    """从一段时间中扣除已经占用的部分，保留左闭右开边界。"""
    for start, end in occupied:
        if start >= b:
            break
        if start > a:
            yield a, start
        a = max(a, end)
        if a >= b:
            return
    if a < b:
        yield a, b


def _overlap(a, b, periods):
    return sum(max(0, min(b, y) - max(a, x)) for x, y in periods)


def _night_until(t, windows):
    # divmod 也正确处理首日之前的历史记录。
    days, minute = divmod(t, DAY)
    return days * sum(y - x for x, y in windows) + _overlap(0, minute, windows)


def _check_rules(rules):
    _require(isinstance(rules, dict), "缺少 rules")
    for key in ("max_work", "rest", "rolling"):
        _require(type(rules.get(key)) is int and rules[key] > 0, f"{key} 须为正整数分钟")
    _require(rules["max_work"] < DAY, "max_work 必须小于 1440 分钟")
    _require(rules["rolling"] <= DAY, "rolling 不得大于 1440 分钟")
    times = rules.get("transfer")
    _require(isinstance(times, (list, tuple)) and len(times) == 3
             and all(type(n) is int and n >= 0 for n in times),
             "transfer 须列出三个非负整数分钟")
    handover = rules.get("handover", times[0])
    _require(type(handover) is int and handover >= 0, "handover 须为非负整数分钟")
    night = _merge(rules.get("night"), "night")
    _require(all(0 <= a < b <= DAY for a, b in night), "night 须拆成同一天内的分钟区间")
    return night


def _travel(previous, event, rules):
    """同一人由上个已知作业地点出发。接班与转场只取一次。"""
    times = rules["transfer"]
    if previous is not None:
        after_briefing = event.get("handover") and previous.get("kind") == "briefing"
        if not after_briefing and event.get("order") and event["order"] == previous.get("order"):
            return 0, None
        if all(row.get(k) for row in (previous, event) for k in ("plant", "unit")):
            if previous["plant"] != event["plant"]:
                return times[2], "plant"
            if previous["unit"] != event["unit"]:
                return times[1], "unit"
            src, dst = previous.get("equipment"), event.get("equipment")
            if after_briefing:
                return rules.get("handover", times[0]), "handover"
            if src and dst and (src == dst or "*" in (src, dst)):
                return 0, None
            if src and dst:
                return times[0], "equipment"
    if event.get("handover"):
        return rules.get("handover", times[0]), "handover"
    if previous is not None and any(times):
        return 0, "unknown"
    return 0, None


def _prior_assignments(worker):
    """Retain an explicit site on historical work, without counting it twice."""
    components = _merge(worker.get("busy", []), "busy")
    locations=[]
    for loc in worker.get("busy_locations", []):
        _require(isinstance(loc,dict), "占用地点须为对象")
        a,b=_interval([loc.get("begin"),loc.get("finish")],"busy_locations")
        _require(any(x<=a<b<=y for x,y in components), "地点记录超出原占用范围")
        site=tuple(loc.get(k) for k in ("plant","unit","equipment"))
        _require(all(isinstance(v,str) and v.strip() and v!="*" for v in site),
                 "需同时提供占用厂部、机组及设备")
        locations.append((a,b,site))
    result=[]
    for a,b in components:
        changes=sorted({a,b}|{v for x,y,_ in locations if a<=x<y<=b for v in (x,y)})
        for x,y in zip(changes,changes[1:]):
            sites={site for l,r,site in locations if l<=x<y<=r}
            _require(len(sites)<=1, "同一人同一时间的占用地点冲突")
            part=dict(worker=worker["id"],kind="busy",begin=x,finish=y)
            if sites:
                part.update(zip(("plant","unit","equipment"),sites.pop()))
            result.append(part)
    return result


def _effective_rest(last, start, rest, unavailable, explicit):
    """同一段连续、有效的休息才能重置工时和认定次日首到。"""
    if last is None or start - last < rest:
        return False
    gaps = _subtract(last, start, unavailable)
    if explicit is not None:
        gaps = ((max(s, x), min(e, y)) for s, e in gaps for x, y in explicit)
    return any(y - x >= rest for x, y in gaps)


def _first_arrival(worker, previous, row, waits, rest):
    """跨日首工免驻地通勤。仍在接班、转场或待命中的人员不适用。"""
    if previous is None or row.get("handover") or row["kind"] not in ("work", "briefing"):
        return False
    start = row["begin"]
    midnight = start // DAY * DAY
    if previous["finish"] > midnight or start - previous["finish"] < rest:
        return False
    last = previous["finish"]
    # 地点未提供的待命没有放入行程端点，仍要计入实际占用。
    for wait in waits:
        if wait["begin"] >= start:
            break
        last = max(last, wait["finish"])
    if last > midnight:
        return False
    unavailable = _merge(worker.get("unavailable", []), "unavailable")
    explicit = (_merge(worker["rest_periods"], "rest_periods")
                if "rest_periods" in worker else None)
    return _effective_rest(last, start, rest, unavailable, explicit)


def _prepare(worker, rows, rules, errors, warnings):
    """先核定任务和往返，再以剩余空档计算显式待命。"""
    wid = worker["id"]
    fixed = _prior_assignments(worker)
    waits = []
    for row in rows:
        (waits if row["kind"] == "wait" else fixed).append(row)
    # 待命只占未被穿插利用的分钟，但它的指定地点不能丢。
    # 起止位置仅用来核对能否按时出发、返回，不再另计一段工作。
    waits.sort(key=lambda r: r["begin"])
    for i, wait in enumerate(waits):
        a, b = wait["begin"], wait["finish"]
        if i and waits[i - 1]["finish"] > a:
            errors.append(f"{wid} OVERLAP {a} 重复待命")
        if all(wait.get(k) for k in ("plant", "unit", "equipment")):
            fixed.extend(dict(wait, begin=t, finish=t) for t in (a, b))
        elif any(rules["transfer"]) and any(
                e["begin"] < b and a < e["finish"] for e in fixed):
            # 上下游两端已知时，直接沿原有任务倒排往返。
            start_known = any(e["finish"] == a and e.get("equipment") for e in fixed)
            end_known = any(e["begin"] == b and e.get("equipment") for e in fixed)
            if not (start_known and end_known):
                warnings.append(f"{wid} LOCATION [{a}, {b}) 待命地点缺失，需核实穿插往返")
    previous = None
    actual = []
    for row in sorted(fixed, key=lambda r: (r["begin"], r["finish"])):
        length, tier = _travel(previous, row, rules)
        if length and _first_arrival(worker, previous, row, waits, rules["rest"]):
            length, tier = 0, None
        if tier == "unknown":
            warnings.append(f"{wid} LOCATION {row['begin']} 前后任务地点不全，未估算该段转场")
        if tier == "handover" and not length:
            errors.append(f"{wid} HANDOVER {row['begin']} 缺少有效的接班赶路时长")
        if length:
            if (previous is not None and previous["begin"] == previous["finish"]
                    and row["begin"] - length < previous["finish"]):
                errors.append(f"{wid} OVERLAP {row['begin']} 前待命点出发时间不足")
            movement = dict(row, kind="transfer", begin=row["begin"] - length,
                            finish=row["begin"], tier=tier,
                            from_order=(previous or {}).get("order"))
            actual.append(movement)
        if row["begin"] < row["finish"]:
            actual.append(row)
        previous = row

    used = _merge([(e["begin"], e["finish"]) for e in actual if e["kind"] != "busy"],
                  "已占用")
    for wait in waits:
        for a, b in _subtract(wait["begin"], wait["finish"], used):
            actual.append(dict(wait, begin=a, finish=b))
    actual.sort(key=lambda e: (e["begin"], e["finish"]))
    for first, second in zip(actual, actual[1:]):
        if first["finish"] > second["begin"]:
            errors.append(f"{wid} OVERLAP {first['kind']} 至 {first['finish']} "
                          f"与 {second['kind']} 自 {second['begin']} 重叠")
    return actual


def _limits(worker, events, rules, unavailable, errors):
    """滑窗在工作段上只增不减，在空档中只减不增，故仅需核对每个结束时刻。"""
    wid = worker["id"]
    rest = rules["rest"]
    explicit = (_merge(worker["rest_periods"], "rest_periods")
                if "rest_periods" in worker else None)
    oldest = current = peak = rolling = peak_24 = 0
    last = None
    round_end = rolling_end = None
    for event in events:
        a, b = event["begin"], event["finish"]
        if _effective_rest(last, a, rest, unavailable, explicit):
            current = 0
        current += b - a
        if current > peak:
            peak, round_end = current, b
        last = b
        rolling += b - a
        while events[oldest]["finish"] <= b - DAY:
            rolling -= events[oldest]["finish"] - events[oldest]["begin"]
            oldest += 1
        count = rolling - max(0, b - DAY - events[oldest]["begin"])
        if count > peak_24:
            peak_24, rolling_end = count, b
    if peak > rules["max_work"]:
        errors.append(f"{wid} MAX_WORK 至 {round_end} 本轮 {peak} 分钟超过 {rules['max_work']}")
    if peak_24 > rules["rolling"]:
        errors.append(f"{wid} ROLLING_24 至 {rolling_end} 累计 {peak_24} 分钟超过 {rules['rolling']}")
    return {"peak_round": peak, "peak_round_end": round_end,
            "peak_24": peak_24, "peak_24_end": rolling_end}


def _calendars(worker):
    shifts = worker.get("shifts", {"normal": worker.get("normal", worker.get("available"))})
    _require(isinstance(shifts, dict) and shifts
             and all(isinstance(k, str) and k for k in shifts), "需指定 normal 或非空 shifts")
    chosen = worker.get("shift")
    _require(chosen is None or (isinstance(chosen, str) and chosen in shifts), "指定班次不存在")
    overtime = _merge(worker.get("overtime", []), "overtime")
    flex = worker.get("shift_flex", {})
    _require(isinstance(flex, dict) and flex.keys() <= {"earlier", "later", "step"},
             "shift_flex 只能指定 earlier、later、step")
    early, late, tick = flex.get("earlier", 0), flex.get("later", 0), flex.get("step", 1)
    _require(type(tick) is int and tick > 0 and all(type(t) is int and 0 <= t < DAY
                                                  for t in (early, late)),
             "班次调整幅度须为一天以内的非负整数分钟，步长须为正整数")
    for name, slots in shifts.items():
        normal = _merge(slots, f"班次 {name}")
        if chosen is None or chosen == name:
            # 平移整份日历，保持班长、午休和休息间隔，不靠扩张正常班次减少加班。
            for dt in range(-(early // tick) * tick, late + 1, tick):
                yield name, normal, overtime, dt


def _choose_shift(worker, events, errors):
    """在可用模板中先排除违规的班次，同等可行时取加班最少的班次。"""
    def assess(name, reference, overtime, dt):
        normal = [(a + dt, b + dt) for a, b in reference] if dt else reference
        problems, extra = [], 0
        for row in events:
            if row["kind"] == "busy":
                continue
            a, b = row["begin"], row["finish"]
            for x, y in _subtract(a, b, normal):
                extra += y - x
                if (_overlap(x, y, overtime) < y - x or
                        ("overtime" in row and _overlap(x, y, row["overtime"]) < y - x)):
                    problems.append(f"{worker['id']} SHIFT {name} [{x}, {y}) 超出正常及许可加班范围")
        return len(problems), extra, abs(dt), name, dt, problems, normal

    _, _, _, name, dt, issues, normal = min(assess(*cal) for cal in _calendars(worker))
    errors.extend(issues)
    return name, normal, dt


def _worker_report(worker, events, rules, night, errors):
    wid = worker["id"]
    unavailable = _merge(worker.get("unavailable", []), "unavailable")
    available = (_merge(worker["available"], "available") if "available" in worker else None)
    peaks = _limits(worker, events, rules, unavailable, errors)
    shift, normal, offset = _choose_shift(worker, events, errors)
    totals = dict.fromkeys(KEYS, 0)
    for event in events:
        a, b, kind = event["begin"], event["finish"], event["kind"]
        mins = b - a
        night_mins = _night_until(b, night) - _night_until(a, night)
        regular = extra = 0
        if kind != "busy":
            if (_overlap(a, b, unavailable) or
                    (available is not None and _overlap(a, b, available) != mins)):
                errors.append(f"{wid} UNAVAILABLE {kind} [{a}, {b}) 人员不可用")
            if not event.get("allow_night", True) and night_mins:
                errors.append(f"{wid} NIGHT {kind} [{a}, {b}) 禁止夜间施工")
            regular = _overlap(a, b, normal)
            extra = mins - regular
        event.update(minutes=mins, night_minutes=night_mins, normal_minutes=regular,
                     overtime_minutes=extra)
        totals[kind] += mins
        totals["total"] += mins
        totals["normal"] += regular
        totals["overtime"] += extra
        totals["night"] += night_mins
    report = dict(shift=shift, totals=totals, **peaks)
    if worker.get("shift_flex") or worker.get("calendar_origin"):
        report.update(shift_offset=offset, actual_normal=[[a,b] for a,b in normal],
                      reference_normal=[[a-offset,b-offset] for a,b in normal])
    if worker.get("calendar_origin"):
        report.update(calendar_origin=worker["calendar_origin"], company=worker.get("company"),
                      permitted_overtime=worker.get("overtime", []))
    return report


def _curves(events):
    """使用所有变化时刻作为分段边界，保留任意短的峰值。"""
    delta = defaultdict(Counter)
    for e in events:
        delta[e["begin"]][e["kind"]] += 1
        delta[e["finish"]][e["kind"]] -= 1
    times = sorted(delta)
    count = Counter()
    for t, end in zip(times, times[1:]):
        count.update(delta[t])
        work = count["work"] + count["briefing"]
        yield dict(begin=t, finish=end, construction=work,
                   occupied=work + count["transfer"], wait=count["wait"],
                   transfer=count["transfer"], briefing=count["briefing"], busy=count["busy"])


def _parse(data):
    _require(isinstance(data, dict), "需要时间轴对象")
    data = apply_calendars(data)
    rules = data.get("rules")
    night = _check_rules(rules)
    workers = {}
    _require(isinstance(data.get("workers"), list), "workers 必须为列表")
    _require(isinstance(data.get("events"), list), "events 必须为列表")
    for worker in data["workers"]:
        _require(isinstance(worker, dict), "人员数据无效")
        wid = worker.get("id")
        _require(isinstance(wid, str) and wid.strip(), "人员缺少编号")
        _require(wid not in workers, f"{wid} 人员编号重复")
        workers[wid] = worker
    grouped = defaultdict(list)
    for row in data["events"]:
        _require(isinstance(row, dict), "作业记录无效")
        wid = row.get("worker")
        _require(isinstance(wid, str) and wid in workers, f"{wid} 未知人员")
        _interval((row.get("begin"), row.get("finish")), wid)
        kind = row.get("kind", "work")
        _require(kind in ("work", "briefing", "busy", "wait"),
                 f"{wid} 作业类别无效，转场由程序生成")
        event = dict(row, kind=kind)
        if "overtime" in event:
            event["overtime"] = [list(x) for x in _merge(event["overtime"], "作业许可加班")]
        for flag in ("allow_night", "handover"):
            _require(flag not in event or type(event[flag]) is bool, f"{wid} {flag} 应为布尔值")
        grouped[wid].append(event)
    return rules, night, workers, grouped


def audit_timeline(data: dict) -> dict:
    """独立复核个人时间轴，自动倒排转场，返回分钟汇总、分时人数和错误列表。

    不修改输入。时间轴重叠或输入错误时不输出容易重复计算的统计。
    对超时、超出班次等业务冲突仍保留统计，以便定位缺口。
    """
    errors, warnings, rows, people = [], [], [], {}
    totals = dict.fromkeys(KEYS, 0)
    try:
        rules, night, workers, grouped = _parse(data)
        for wid, worker in workers.items():
            before = len(errors)
            actual = _prepare(worker, grouped[wid], rules, errors, warnings)
            if len(errors) > before:
                continue
            report = _worker_report(worker, actual, rules, night, errors)
            people[wid] = report
            rows.extend(actual)
            for key, value in report["totals"].items():
                totals[key] += value
    except ValueError as exc:
        errors.append(f"INPUT {exc}")
        return dict(ok=False, errors=errors, warnings=warnings, events=[], workers={}, totals={}, curves=[])

    if len(workers) != len(people):
        return dict(ok=False, errors=errors, warnings=warnings, events=[], workers={}, totals={}, curves=[])
    rows.sort(key=lambda r: (r["begin"], r["worker"]))
    return dict(ok=not errors, errors=errors, warnings=warnings, events=rows, workers=people,
                totals=totals, curves=list(_curves(rows)))


def audit_rows(plan: dict, rows: list[dict], rules: dict | None = None) -> dict:
    """将单次停机求解器的相对分钟和工种名单转换为统一时间轴，独立复核。

    原求解器的 available 表示已获准的全部时段。若声明 normal 但未单列
    overtime，已获准时段超出 normal 的部分按加班计算。启用严格模式后，
    个人、计划均须明示加班范围。缺规则不判通过。
    """
    if rules is None:
        rules = plan.get("rules")
    if not rules:
        return dict(status="missing_rules", checked=False, ok=False,
                    errors=["missing_rules 缺少个人工时与转场配置"], warnings=[],
                    events=[], workers={}, totals={}, curves=[])
    origin = plan.get("start_minute", 0)

    def absolute(intervals):
        return [[a + origin, b + origin] for a, b in _merge(intervals, "相对时间")]

    workers, events = [], []
    try:
        _require(type(origin) is int, "start_minute 须为整数分钟")
        plan = apply_calendars(dict(plan, rules=rules))
        for src in plan["workers"]:
            person = dict(src)
            for key in ("available", "normal", "overtime", "unavailable", "busy", "rest_periods"):
                if key in src:
                    person[key] = absolute(src[key])
            if "busy_locations" in src:
                person["busy_locations"]=[dict(row,begin=row["begin"]+origin,finish=row["finish"]+origin)
                                           for row in src["busy_locations"]]
            if "shifts" in src:
                _require(isinstance(src["shifts"], dict), "shifts 应为班次名与日历的映射")
                person["shifts"] = {k: absolute(v) for k, v in src["shifts"].items()}
            if "available" in person and "normal" in person:
                person.setdefault("overtime", person["available"])
            workers.append(person)

        orders = {o["id"]: o for o in plan["orders"]}
        steps = {(o["id"], s["id"]): s for o in plan["orders"] for s in o["steps"]}
        for row in rows:
            oid, sid = row["order"], row["step"]
            order = orders[oid]
            kind = steps[oid, sid].get("kind", "work")
            _require(isinstance(row["crew"], dict), f"{oid}/{sid} 需要工种人员名单")
            if kind == "wait":
                _require(not row["crew"], f"{oid}/{sid} 无人等待工序不能占人")
                continue
            a, b = _interval((row["begin"], row["finish"]), f"{oid}/{sid}")
            event = dict(order=oid, step=sid, begin=a + origin, finish=b + origin,
                         kind=kind, allow_night=plan.get("allow_night", True))
            for key in ("plant", "unit", "equipment"):
                event[key] = order.get(key, plan.get(key))
            if plan.get("strict_overtime"):
                event["overtime"] = absolute(authorized_overtime(plan, order, steps[oid, sid]))
            elif "overtime" in plan:
                event["overtime"] = absolute(plan["overtime"])
            for trade, ids in row["crew"].items():
                _require(isinstance(ids, list), f"{oid}/{sid} {trade} 需要人员列表")
                for wid in ids:
                    events.append(dict(event, worker=wid, trade=trade,
                                       handover=wid in row.get("handover_workers", [])))
    except (KeyError, TypeError, ValueError) as exc:
        return dict(status="invalid", checked=False, ok=False, errors=[f"INPUT {exc}"], warnings=[],
                    events=[], workers={}, totals={}, curves=[])
    result = audit_timeline(dict(rules=rules, workers=workers, events=events))
    result.update(status="valid" if result["ok"] else "invalid", checked=True)
    return result
