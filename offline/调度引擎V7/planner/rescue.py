"""抢修的人选与释放建议。所有试算均在副本上进行，绝不修改正式安排。"""

from collections import Counter, defaultdict
from math import isfinite, log1p

from scipy.optimize import linear_sum_assignment

from .calendar_policy import apply_calendars, authorized_overtime
from .experience import _count
from .protection import lock_modes
from .qualification import qualified, certificate_needs
from .rescue_policy import policy, score_people, explain_selection
from .timeline import audit_timeline


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _index(rows):
    by_id = {}
    for row in rows:
        rid = row["id"]
        _check(isinstance(rid, str) and rid.strip() and rid not in by_id, f"编号为空或重复 {rid}")
        by_id[rid] = row
    return by_id


def _request(raw, orders, *, strict=False):
    """有单时读取指定工序；无单可只报需求。"""
    q = dict(raw)
    authorizations = [raw]
    if "order" in q:
        order = orders[q["order"]]
        steps = order.get("steps", [])
        if "step" in q:
            step = _index(steps)[q["step"]]
        elif len(steps) == 1:
            step = steps[0]
        else:
            _check(not steps, "多工序抢修单请指定 step")
            step = order
        base = {**order, **step}
        authorizations.extend((order, step))
        if "certificates" in base:
            base["certificates"] = certificate_needs(order,step)
        for key in ("crew", "grades", "certificates", "standard", "plant", "unit",
                    "equipment", "team", "allow_night", "overtime"):
            if key in base:
                q[key] = base[key]
        # 已有委托单的维标时长不可由一次查询缩短或改为未知时长。
        minutes = base.get("minutes")
        if len(steps) == 1 and order.get("minutes") is not None:
            # 单道工序的空值不应抹去单头已知工时。多道工序不能把总工时套给每一步。
            _check(type(order["minutes"]) is int and order["minutes"] > 0, "抢修单工时须为正整数")
            _check(minutes is None or (type(minutes) is int and minutes == order["minutes"]),
                   "抢修单与唯一工序的时长不一致，请核实工序版本")
            minutes = order["minutes"]
        if minutes is not None:
            _check(type(minutes) is int and minutes > 0, "抢修单工时须为正整数")
            if q.get("minutes") is not None:
                _check(type(q["minutes"]) is int and q["minutes"] == minutes,
                       "请求时长与抢修单工时不一致，请核实工序版本")
            q["minutes"] = minutes
    if strict:
        q["overtime"] = authorized_overtime(*authorizations)
    begin = q["begin"]
    _check(type(begin) is int, "begin 应为整数分钟")
    if q.get("finish") is not None:
        _check(type(q["finish"]) is int and q["finish"] > begin, "抢修结束必须晚于开始")
    if q.get("minutes") is not None:
        _check(type(q["minutes"]) is int and q["minutes"] > 0, "minutes 应为正整数")
        finish = begin + q["minutes"]
        _check(q.get("finish") in (None, finish), "finish 与 minutes 不一致")
        q["finish"] = finish
    _check(isinstance(q["crew"], dict) and q["crew"], "缺少工种人数")
    slots = []
    for trade, count in q["crew"].items():
        _check(isinstance(trade, str) and trade.strip() and type(count) is int and count > 0,
               "工种和人数无效")
        level, minimum = q.get("grades", {}).get(trade, [0, 0])
        _check(type(minimum) is int and 0 <= minimum <= count and type(level) is int and level >= 0,
               f"{trade} 等级要求无效")
        certs = q.get("certificates", {}).get(trade, [])
        _check(isinstance(certs, list) and all(isinstance(c, str) and c for c in certs),
               f"{trade} 证书要求无效")
        slots.extend([(trade, level)] * minimum + [(trade, 0)] * (count - minimum))
    for key in ("grades", "certificates"):
        _check(set(q.get(key, {})) <= q["crew"].keys(), f"{key} 包含未知工种")
    return q, slots


def _tiers(orders, events):
    """锁定、不可调整、非 P2、状态不明的单及所有必要前置都不释放。"""
    protected, tiers = {}, {}
    observed = defaultdict(list)
    for event in events:
        observed[event.get("order")].append(event)
    for oid, order in orders.items():
        parts = [order, *order.get("steps", []), *observed[oid]]
        scans = [r["scanned"] for r in parts if "scanned" in r]
        permissions = ("split", "change", "interruptible", "replaceable")
        flags = ("scanned", "locked", "started", "executed", "completed", *permissions)
        _check(all(type(r[k]) is bool for r in parts for k in flags if k in r),
               f"{oid} 状态和施工属性需布尔值")
        priority = order.get("priority")
        if priority != "P2":
            protected[oid] = f"{priority or '等级不明'} 交管理组协调"
        elif any(r.get("locked") or lock_modes(r) for r in parts):
            protected[oid] = "人工锁定"
        elif any(r.get("executed") or r.get("completed") or r.get("actual_finish") is not None
                 for r in parts):
            protected[oid] = "已有执行或完工记录，需现场核实剩余安排"
        elif not scans:
            protected[oid] = "开工扫码状态待核实"
        elif (any(scans) != all(scans)
              or (not any(scans) and any(r.get("started") or r.get("actual_begin") is not None
                                         for r in parts))):
            protected[oid] = "在施与扫码状态不一致，需现场核实"
        elif any(scans) and not all(r.get(k, True) for r in parts for k in permissions):
            protected[oid] = "在施工序不可中断或不可换人"
        else:
            tiers[oid] = 2 if any(scans) else 1
    stack = list(protected)
    while stack:
        oid = stack.pop()
        for link in orders[oid].get("requires", []):
            src = link["order"]
            if src not in protected:
                protected[src] = f"{oid} 的必要前置"
                stack.append(src)
                tiers.pop(src, None)
    return protected, tiers


def _impacts(orders, released):
    """提示间接受影响的下游，不直接删除这些单。"""
    following = defaultdict(set)
    for oid, order in orders.items():
        for link in order.get("requires", []):
            following[link["order"]].add(oid)
    impacted, stack = set(released), list(released)
    while stack:
        for oid in following[stack.pop()] - impacted:
            impacted.add(oid)
            stack.append(oid)
    return sorted(impacted - released)


def _retained(events, drop, cutoff):
    """不能抹去已发生的工作。在施段只释放截止时刻之后的部分。"""
    keep = []
    for e in events:
        if e.get("order") not in drop or e["finish"] <= cutoff:
            keep.append(e)
        elif e["begin"] < cutoff:
            keep.append(dict(e, finish=cutoff))
    return keep


def _test(rules, worker, q, events, finish, now):
    rescue = {k: q[k] for k in ("plant", "unit", "equipment", "allow_night", "overtime")
              if k in q}
    rescue.update(worker=worker["id"], begin=q["begin"], finish=finish, kind="work",
                  order=q.get("order"), rescue=True)
    result = audit_timeline({"workers": [worker], "rules": rules, "events": [*events, rescue]})
    moves = [e for e in result["events"] if e["kind"] == "transfer"
             and (e.get("rescue") or e["begin"] >= finish)]
    departure = min((e["begin"] for e in moves if e.get("rescue")), default=q["begin"])
    if now is not None and departure < now:
        result["errors"].append("赶路时间不足，需提前出发")
    # 明确要求待命的人员并非空闲。先按项目级别取得释放条件。
    if any(e.get("kind") == "wait" and e["begin"] < finish and departure < e["finish"]
           for e in events):
        result["errors"].append("仍有待命要求")
    return result, departure, moves


def _window(rules, worker, q, events, limit, now):
    """固定需保留的班表后，连续抢修可用时长具有单调性，按整分钟二分。"""
    begin = q["begin"]
    if q.get("finish") is not None:
        end = q["finish"]
        if end > limit:
            return None, ["需要的工作时长超过工时上限或证书有效期"]
    else:
        lo, hi = begin, limit
        while lo < hi:
            mid = (lo + hi + 1) // 2
            result, _, _ = _test(rules, worker, q, events, mid, now)
            if result["errors"]:
                hi = mid - 1
            else:
                lo = mid
        end = max(lo, begin + 1)
    audit, depart, moves = _test(rules, worker, q, events, end, now)
    if audit["errors"]:
        return None, audit["errors"]
    following = [e for e in events if e["begin"] >= end]
    following.extend(dict(begin=a, finish=b, kind="busy")
                     for a, b in worker.get("busy", []) if a >= end)
    next_event = min(following, key=lambda e: e["begin"], default=None)
    next_task = None
    if next_event:
        next_task = {k: next_event.get(k) for k in ("order", "step", "begin", "finish", "kind")}
        next_task["depart"] = next((e["begin"] for e in moves if e["finish"] == next_event["begin"]),
                                    next_event["begin"])
    return dict(depart=depart, available_until=end, minutes=end - begin, next_task=next_task,
                warnings=audit["warnings"], shift=audit["workers"][worker["id"]]["shift"]), []


def _availability(rules, person, q, events, tiers, limit, now):
    cutoff = q["begin"] if now is None else now
    drop = set()
    cause = []
    for tier in (0, 1, 2):
        if tier:
            before = len(drop)
            drop.update(e["order"] for e in events if e["finish"] > cutoff
                        and tiers.get(e.get("order")) == tier)
            if len(drop) == before:
                continue
        window, cause = _window(rules, person, q, _retained(events, drop, cutoff), limit, now)
        if window is None:
            continue
        # 逐张恢复与此次支援无关的单。只在副本中测试。
        for oid in sorted(drop, key=lambda o: (-tiers[o], o)):
            kept = _retained(events, drop - {oid}, cutoff)
            trial, _ = _window(rules, person, q, kept, limit, now)
            if trial and trial["minutes"] >= window["minutes"]:
                drop.remove(oid)
                window = trial
        level = max((tiers[oid] for oid in drop), default=0)
        return dict(**window, tier=level, release=sorted(drop),
                    needs_confirmation=bool(drop)), []
    return None, cause


def _certified_until(person, trade, q, limit):
    """多张必备证书应同时覆盖抢修区间。"""
    if trade in person.get("validity", {}):
        start = lo = q["begin"]
        hi = limit
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if qualified(person, trade, start, mid):
                lo = mid
            else:
                hi = mid - 1
        if lo == start:
            return None
        limit = lo
    for cert in q.get("certificates", {}).get(trade, []):
        expiry = q["begin"]
        for a, b in sorted(person.get("certificates", {}).get(cert, [])):
            _check(type(a) is int and type(b) is int and a < b, f"{cert} 证书有效时段无效")
            if a <= expiry < b:
                expiry = b
        if expiry == q["begin"]:
            return None
        limit = min(limit, expiry)
    return limit


def _experience(worker, standard):
    if not standard:
        return 0
    jobs = worker.get("history", [])
    n = jobs.count(standard) if isinstance(jobs, list) else jobs.get(standard, 0)
    _check(type(n) is int and n >= 0, "历史参与次数应为非负整数")
    return n


def _match(slots, candidates, *, weighted=False, focus=None, bonus=0):
    """联合匹配全部岗位。先最少缺人，再尽量少动在施、未开工的 P2，最后择优。"""
    n = len(slots)
    ids = sorted({item["worker"] for item in candidates})
    lookup = {(item["worker"], item["trade"]): item for item in candidates}
    ranks = {(c["worker"], c["trade"]): i for i, c in enumerate(candidates)}
    # 每一层单个单位代价都大于下一层全部岗位代价之和。
    base = n + 1
    missing = base ** 2
    matrix = []
    for trade, grade in slots:
        row = []
        for wid in ids:
            pair = wid, trade
            item = lookup.get(pair)
            if item is None or item["grade"] < grade:
                row.append(missing + 1)
            else:
                tie = ranks[pair] / ((len(candidates) + 1) * base)
                if weighted:
                    # 单人换组也会改变队友的分数，试配时允许计双边增益。
                    # 全部软代价之和仍小于一个顺位差，实际评分按组合重算。
                    score = item["score"] + (bonus if focus and item["team"] == focus else 0)
                    tie = (100+bonus-score)/((101+bonus)*base) + tie * 1e-10
                row.append((0, 1, base)[item["tier"]] + tie)
        matrix.append(row + [missing] * n)
    selected, unfilled = [], []
    for i, j in zip(*linear_sum_assignment(matrix)):
        trade, grade = slots[i]
        if j >= len(ids):
            unfilled.append({"trade": trade, "min_grade": grade})
        else:
            selected.append(dict(lookup[ids[j], trade], min_grade=grade))
    return selected, unfilled


def _cooperate(slots, candidates, selected, unfilled, weight, *, weighted=False):
    """比较同组合作组合。保持岗位缺口、释放优先级和整组可用时长。"""
    def counts(rows):
        return Counter(c["team"] for c in rows if c["team"])

    def pairs(rows):
        return sum(n * (n - 1) // 2 for n in counts(rows).values())

    def value(rows):
        pair_weight = 2 * weight / max(1,len(rows)-1) if weighted else weight
        score = sum(r["score"] for r in rows) + pair_weight * pairs(rows)
        _check(isfinite(score), "协作评分超出可计算范围")
        return score

    def limits(rows):
        return (sum(r["tier"] == 2 for r in rows), sum(r["tier"] == 1 for r in rows),
                len({oid for r in rows for oid in r["release"]}),
                -min((r["minutes"] for r in rows), default=0))

    teams = defaultdict(set)
    for c in candidates:
        if c["team"]:
            _check(isinstance(c["team"], str) and c["team"].strip(), "班组名称无效")
            teams[c["team"]].add(c["worker"])
    baseline = limits(selected)
    best, score, trials = selected, value(selected), 0
    for name, members in sorted(teams.items()):
        if len(members) < 2 or len(selected) < 2:
            continue
        # 每个有机会合作的班组产生一个试配。仍由同一岗位匹配器检查等级和一人一岗。
        ordered = sorted(candidates, key=lambda c: (c["tier"], c["team"] != name))
        trial, missing = _match(slots, ordered, weighted=weighted, focus=name, bonus=2*weight if weighted else 0)
        trials += 1
        if missing != unfilled or any(a > b for a, b in zip(limits(trial), baseline)):
            continue
        candidate_score = value(trial)
        if pairs(trial) > pairs(selected) and candidate_score > score:
            best, score = trial, candidate_score
    details = dict(weight=weight, teams=dict(counts(best)), same_team_pairs=pairs(best),
                   baseline_pairs=pairs(selected), alternatives=trials, optimality_proven=False)
    return best, details


def _recommend(data):
    data = apply_calendars(data)
    orders = _index(data.get("orders", []))
    workers = _index(data["workers"])
    q, slots = _request(data["request"], orders, strict=data.get("strict_overtime", False))
    settings = policy(data)
    weights = dict(grade=5, personal=4, team=1, same_team=1, main=1, crew_cohesion=0)
    for k, v in data.get("rescue_weights", {}).items():
        _check(k in weights and type(v) in (int, float) and isfinite(v) and v >= 0,
               f"推荐权重无效 {k}")
        weights[k] = v
    custom = "experience_weights" in data
    if custom:
        from .experience import COUNTS, SCOPE, checked, explain
        configured = checked(data["experience_weights"])
        _check(q.get("standard") or not any(configured[k] for k in COUNTS),
               "启用履历评分需指定标准项目号")
    now = data.get("now")
    _check(now is None or type(now) is int and now <= q["begin"], "now 不得晚于要求到岗的时刻")
    rules = data["rules"]
    events = data.get("events", [])
    base = audit_timeline(dict(rules=rules, workers=list(workers.values()), events=events))
    _check(not any(e.startswith("INPUT") for e in base["errors"]), "；".join(base["errors"]))
    protected, tiers = _tiers(orders, events)
    team_history = Counter()
    individual = {}
    grouped = defaultdict(list)
    for e in events:
        grouped[e["worker"]].append(e)
    for wid, w in workers.items():
        if w.get("simulated"):
            individual[wid] = 0
            continue
        individual[wid] = _experience(w, q.get("standard"))
        if w.get("team"):
            team_history[w["team"]] += individual[wid]
    candidates, rejected = [], []
    for wid, worker in sorted(workers.items()):
        assignments = grouped[wid]
        experience = individual[wid]
        team = team_history[worker.get("team")]
        if not worker.get("simulated") and worker.get("team_history") is not None:
            team = _count(worker["team_history"], q.get("standard"), "team_history")
        for trade in q["crew"]:
            skill = worker.get("trades", {}).get(trade)
            reason = []
            candidate = None
            limit = q["begin"] + rules["max_work"]
            if worker.get("simulated"):
                reason = ["模拟人员不可派工"]
            elif type(skill) is not int or skill < min(g for t, g in slots if t == trade):
                reason = ["工种或技能等级不符"]
            else:
                until = _certified_until(worker, trade, q, limit)
                if until is None:
                    reason = ["缺少有效证书"]
                else:
                    candidate, reason = _availability(
                        rules, worker, q, assignments, tiers, until, now)
            if not candidate:
                blocked = sorted({e["order"] for e in assignments
                                  if e.get("order") in protected and e["finish"] > q["begin"]})
                rejected.append(dict(worker=wid, trade=trade, reasons=reason, protected=blocked))
                continue
            if settings:
                score = 0  # 通过资格、证书、时间筛选后再按工种归一。
            elif custom:
                detail = explain(data, q, worker)
                score = (weights["grade"] * skill + weights["main"] * (worker.get("main") == trade)
                         - detail["penalty"])
                team = detail["counts"]["team_visits"]
                candidate["preference"] = detail
            else:
                same_team = bool(q.get("team") and q["team"] == worker.get("team"))
                score = (weights["grade"] * skill + weights["personal"] * log1p(experience)
                         + weights["team"] * log1p(team) + weights["same_team"] * same_team
                         + weights["main"] * (worker.get("main") == trade))
            candidates.append(dict(worker=wid, trade=trade, grade=skill, score=round(score, 6),
                                   reserve=bool(worker.get("reserve")), team=worker.get("team"),
                                   personal_jobs=experience, team_jobs=team, **candidate))
    if settings:
        score_people(data, q, workers, candidates, settings)
        weights = settings["weights"]
    candidates.sort(key=lambda c: (c["tier"], -c["score"], -c["minutes"], c["worker"], c["trade"]))
    selected, unfilled = _match(slots, candidates, weighted=bool(settings))
    if weights["crew_cohesion"]:
        selected, cooperation = _cooperate(slots, candidates, selected, unfilled, weights["crew_cohesion"],
                                            weighted=bool(settings))
    shortage = dict(Counter(x["trade"] for x in unfilled))
    warnings = ["只作推荐，未占用人员。请核实未补单的临时调动、当前位置及实际到岗条件。"]
    if any(c["tier"] == 2 for c in selected):
        warnings.append("有已扫码开工的 P2，请现场确认能否停工及接替条件。")
    if shortage:
        warnings.append("尚有缺口，请管理组协调。不得自行抽调 P0、P1 或受保护的前置项目。")
    for choice in selected:
        warnings.extend(choice["warnings"])
    release = {oid for c in selected for oid in c["release"]}
    impacts = _impacts(orders, release)
    if impacts:
        warnings.append("暂缓所涉及的后续委托单需一并核实，未自动延期。")
    result = dict(status="recommended" if not shortage else "partial" if selected else "shortage",
                begin=q["begin"], finish=q.get("finish"), selected=selected, shortage=shortage,
                unfilled=unfilled, candidates=candidates, rejected=rejected, protected=protected,
                release=sorted(release), impacted=impacts,
                warnings=warnings, errors=[])
    from .disruption import emergency_impact
    result["impact"] = emergency_impact(data, q, result, _certified_until)
    if weights["crew_cohesion"]:
        result["cooperation"] = cooperation
    if settings:
        explain_selection(result, settings)
        if not q.get("standard"):
            result["warnings"].append("未指定标准项目，个人和班组履历不加分。")
        elif settings["metric"] == "days" and any(
                "history_days" not in workers[c["worker"]] for c in candidates):
            result["warnings"].append("部分候选缺少按天履历，缺失部分按零条证据计分。")
    if custom:
        result["experience_policy"] = dict(weights=configured, scope=SCOPE, calibrated=False,
                                            replaced_rescue_weights=["personal", "team", "same_team"])
    return result


def recommend_rescue(data: dict) -> dict:
    """返回抢修试算建议，缺字段或格式错误时不把未知结论记为零缺口。"""
    try:
        clean = {k:v for k,v in data.items() if k != "feedback"}
        result=_recommend(clean)
        if clean.get("rescue_profile") == "trial" or "feedback" in data:
            from .rescue_feedback import recommendation_id, summarize
            result["recommendation_id"] = recommendation_id(clean, result)
            if "feedback" in data:
                result["feedback_review"] = summarize(result, data["feedback"])
        if data.get("temporary_transfers"):
            result.setdefault("warnings",[]).append("临时调入人员须现场核实转场、到岗准备及补交底，不自动登记完成。")
            result["temporary_briefing_review"]=dict(read_only=True,completion_confirmed=False,additional_minutes=0)
        return result
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError) as exc:
        return dict(status="invalid", errors=[f"抢修输入需核实 {exc}"], selected=[], shortage=None,
                    impacted=[],
                    candidates=[], rejected=[], protected={}, warnings=[], release=[], unfilled=[])
