"""Common guards for issued or active work. No scheduling or data mutation."""
from collections import defaultdict
from copy import deepcopy

from .forecast import _day, _flag, _index, _period
from .intake import _reach


def changes(previous, rows, offsets=None):
    def groups(items, moved):
        crews, spans = defaultdict(set), defaultdict(list)
        for r in items:
            k = (r["order"], r["step"])
            crews[k].update((w,t) for t,ids in r["crew"].items() for w in ids)
            dt = moved.get(k[0], 0)
            spans[k].append((r["begin"]+dt, r["finish"]+dt,
                             tuple(sorted((w,t) for t,ids in r["crew"].items() for w in ids))))
        return crews, {k: sorted(v) for k,v in spans.items()}
    old, before = groups(previous, offsets or {})
    new, after = groups(rows, {})
    moved, changed, shift = set(), [], 0
    for k in sorted(before.keys() | after.keys()):
        if before.get(k) != after.get(k):
            changed.append(list(k))
            moved.update(w for w,_ in (old[k]^new[k]))
            if k in before and k in after:
                for a,b in zip(before[k],after[k]):
                    shift += abs(a[0]-b[0])
                    moved.update(w for w,_ in set(a[2]) ^ set(b[2]))
    return dict(steps=changed, workers=sorted(moved), shift=shift)


def _activity_records(case):
    # 日修事件另有在施确认和接替规则，不应将其误当成本次定修已开工。
    for plan in case["plans"]:
        yield plan
        for order in plan["orders"]:
            yield order
            steps = order.get("steps")
            for step in steps if isinstance(steps, (list, tuple)) else ():
                if isinstance(step, dict):
                    yield step


def _executing(case):
    # 单/工序上的局部锁仍由 _locked_steps 逐项保护。明确执行阶段或实绩不能忽略。
    def in_progress(row):
        return (row.get("stage") == "executing" or row.get("actual_rows") or
                row.get("actual_briefings") or row.get("actual_begin") is not None or
                row.get("actual_finish") is not None)

    return (any(row.get(k) for row in (case, *case["plans"])
                for k in ("started", "completed", "executed")) or bool(in_progress(case)) or
            any(in_progress(row) for row in _activity_records(case)))


def lock_modes(row):
    """新增锁使用独立字段，原有 locked、扫码和实绩保护仍按原强度执行。"""
    modes = set()
    for name in ("workers", "time", "order"):
        key = "lock_" + name
        if key in row:
            if type(row[key]) is not bool:
                raise ValueError(f"{key} 需明确为布尔值")
            if row[key]:
                modes.add(name)
    if "lock_scope" in row:
        mode = row["lock_scope"]
        if mode not in ("workers", "time", "order"):
            raise ValueError("lock_scope 只能是 workers、time 或 order")
        modes.add(mode)
    return modes


def _legacy_fixed(row):
    return any(row.get(key) for key in ("locked", "started", "completed", "executed", "scanned"))


def _fixed(row):
    return _legacy_fixed(row) or bool(lock_modes(row))


def _locks(case):
    """工序与下发行同一锁维度取并集，整单锁扩展到未单独打标的其他工序。"""
    full, whole = set(), set()
    partial = defaultdict(set)
    for row in case.get("published_rows", []):
        oid = row["order"]
        key = oid, row["step"]
        modes = lock_modes(row)
        if "order" in modes:
            whole.add(oid)
        if _legacy_fixed(row) or ("now" in case and row["begin"] < case["now"]):
            full.add(key)
        if modes:
            partial[key].update(modes)
    for plan in case["plans"]:
        for order in plan["orders"]:
            oid = order["id"]
            order_modes = lock_modes(order)
            if "order" in order_modes:
                whole.add(oid)
            keys = set()
            for step in order.get("steps", []) or []:
                if not isinstance(step, dict) or not isinstance(step.get("id"), str):
                    continue
                modes = lock_modes(step)
                if "order" in modes:
                    whole.add(oid)
                if step.get("kind") == "briefing":
                    continue  # 集中交底没有施工行，单独核对下发的交底名单和时段。
                key = oid, step["id"]
                keys.add(key)
                if _legacy_fixed(order) or _legacy_fixed(step):
                    full.add(key)
                elif order_modes or modes:
                    partial[key].update(order_modes | modes)
            if oid in whole:
                full.update(keys)
    for key, modes in partial.items():
        if key[0] in whole or modes == {"workers", "time"}:
            full.add(key)
    full.update((r["order"], r["step"]) for r in case.get("published_rows", [])
                if r["order"] in whole)
    return full, {k: v for k, v in partial.items() if k not in full}


def _locked_steps(case):
    return _locks(case)[0]


def partial_locks(case):
    return _locks(case)[1]


def _partial_errors(published, rows, partial):
    def indexed(source):
        groups = defaultdict(list)
        for row in source:
            key = row["order"], row["step"]
            if key in partial:
                groups[key].append(row)
        return groups

    old, new = indexed(published), indexed(rows)
    errors = []
    for key, modes in sorted(partial.items()):
        if not old[key] or not new[key]:
            errors.append(f"{key} 缺少部分锁定的原安排或新安排，需管理组核实")
            continue
        def fingerprint(group):
            for row in sorted(group, key=lambda r: (r["begin"], r["finish"])):
                if "time" in modes:
                    yield row["begin"], row["finish"]
                else:
                    yield (row["finish"] - row["begin"],
                           tuple(sorted((t, wid) for t, crew in row["crew"].items() for wid in crew)))
        if list(fingerprint(old[key])) != list(fingerprint(new[key])):
            label = "时间" if "time" in modes else "人员及岗位"
            errors.append(f"{key} 不得改变已锁定的{label}")
    return errors


def _pinned_briefings(case):
    """整单锁和显式交底工序锁同时保护对应的集中交底。"""
    whole = {r["order"] for r in case.get("published_rows", []) if "order" in lock_modes(r)}
    keys = set()
    for plan in case["plans"]:
        for order in plan["orders"]:
            steps = [s for s in order.get("steps", []) or [] if isinstance(s, dict)]
            marked = [s for s in steps if s.get("kind") == "briefing"]
            if not (marked or order.get("briefing") or order.get("has_briefing")):
                continue
            if (order["id"] in whole or _legacy_fixed(order) or any(_fixed(s) for s in marked)
                    or any("order" in lock_modes(r) for r in [order, *steps])):
                keys.add((plan["plan"], order.get("team")))
    return keys


def _locked_briefing_orders(case, orders, before):
    """锁定交底须保留原参加者。只保护每位参加者不可缺的关联单和共同前置。"""
    if not case.get("published_briefings"):
        return set()
    pinned = _pinned_briefings(case)
    locked = defaultdict(set)
    for b in case["published_briefings"]:
        key = b["plan"], b["team"]
        if key in pinned or _fixed(b) or ("now" in case and b["begin"] < case["now"]):
            locked[key].update(b["workers"])
    if not locked:
        return set()
    group, members, assigned = {}, defaultdict(set), defaultdict(set)
    for plan in case["plans"]:
        for item in plan["orders"]:
            oid = item["id"]
            key = plan["plan"], item.get("team")
            if key in locked and orders.get(oid, {}).get("briefing"):
                group[oid] = key
                members[key].add(oid)
    for row in case.get("published_rows", []):
        oid = row["order"]
        if oid in group:
            for workers in row["crew"].values():
                for wid in workers:
                    assigned[group[oid], wid].add(oid)
    protected = set()
    for key, workers in locked.items():
        for wid in workers:
            # 只有交底原表而没有逐单派工时，不能推定某人绑定了其中哪一张。
            sources = assigned.get((key, wid), members[key])
            if len(sources) == 1:
                protected.update(sources)
            elif sources and before:
                remaining = iter(sources)
                common = _reach([next(remaining)], before)
                for oid in remaining:
                    common.intersection_update(_reach([oid], before))
                    if not common:
                        break
                protected.update(common)
    return protected


def deferral_checks(case, orders):
    """按委托单号接收预测页的 deferral_checks，或直接使用维标周期和下次日期。

    预测页的 latest 可能是按周期推算的日期，只作提醒。订单或维标明确维护的
    earliest/latest 才是硬边界。日期和联合排程的分钟时钟分别核对。
    """
    standards = _index(case.get("standards", []))
    imported = _index(case.get("deferral_checks", []), "order")
    checks = {}
    for plan in case["plans"]:
        local = _index(plan.get("deferral_checks", []), "order")
        for item in plan["orders"]:
            oid = item["id"]
            if oid not in orders or orders[oid]["priority"] != "P2":
                continue
            order = orders[oid]
            previous = local.get(oid, imported.get(oid, {}))
            standard = standards.get(order["standard"], {})
            limits = (standard, order)
            first = max((_day(r["earliest"]) for r in limits if r.get("earliest") is not None),
                        default=None)
            last = min((_day(r["latest"]) for r in limits if r.get("latest") is not None),
                       default=None)
            if first and last and first > last:
                raise ValueError(f"{oid} 明示实施日期范围倒置")
            latest = last
            if latest is None:
                spec = {**standard, **order}
                if spec.get("last_done") and ("cycle_days" in spec or "cycle_months" in spec):
                    latest = _period(spec, _flag(case, "boundary_inclusive"))[2]
                elif previous.get("latest") is not None:
                    latest = _day(previous["latest"])
            raw = order.get("next_window", previous.get("next_window"))
            following = _day(raw) if raw is not None else None
            current = _day(plan["date"]) if plan.get("date") is not None else None
            if following and current and following <= current:
                following = None
            violation = bool((last and current and current >= last) or
                             (following and ((first and following < first) or
                                             (last and following > last))))
            if violation:
                status = "暂缓违反明示实施日期限制"
            elif not following:
                status = "下次窗口未知"
            elif not latest:
                status = "最晚期限未知"
            else:
                status = "可能超周期" if following > latest else "未超最晚期限"
            checks[oid] = dict(order=oid, status=status, hard_violation=violation,
                               latest=latest.isoformat() if latest else None,
                               next_window=following.isoformat() if following else None)
    return checks


def eligible_deferrals(case, orders, required):
    """候选与手动重算共用同一保护范围。受保护单的全部前置也不可暂缓。"""
    if _executing(case):
        return []
    candidates = {oid for oid, order in orders.items() if order["priority"] == "P2"}
    if not candidates:
        return []
    protected = (orders.keys() - candidates) | set(required)
    fixed, partial = _locks(case)
    protected.update(oid for oid, _ in fixed | partial.keys())
    if case.get("standards") or any("latest" in orders[k] or "earliest" in orders[k]
                                    for k in candidates):
        protected.update(k for k, check in deferral_checks(case, orders).items()
                         if check["hard_violation"])
    before = {oid: [link["order"] for link in order.get("requires", [])]
              for oid, order in orders.items() if order.get("requires")}
    protected.update(_locked_briefing_orders(case, orders, before))
    return sorted(candidates - _reach(protected, before))


def _policy_errors(case, rows, briefings):
    issues = []
    if _executing(case):
        return ["执行阶段只核实已有记录，不能重新派工"]
    locked, partial = _locks(case)
    if partial:
        issues.extend(_partial_errors(case.get("published_rows", []), rows, partial))
    if "now" in case:
        locked.update((r["order"], r["step"]) for r in rows if r["begin"] < case["now"])
    if locked:
        published = case.get("published_rows", [])
        known = {(r["order"], r["step"]) for r in published}
        changed = {tuple(key) for key in changes(published, rows)["steps"]}
        for k in sorted(locked):
            if k not in known:
                issues.append(f"{k} 缺少锁定或已开工的原安排，需管理组核实")
            elif k in changed:
                issues.append(f"{k} 不得改变锁定或已发生的安排")
    pinned = _pinned_briefings(case)
    missing = pinned.copy()
    for item in case.get("published_briefings", []):
        key = item["plan"], item["team"]
        if key in pinned or _fixed(item) or ("now" in case and item["begin"] < case["now"]):
            missing.discard(key)
            if not any(all(r[k] == item[k] for k in ("plan", "team", "begin", "finish"))
                       and sorted(r["workers"]) == sorted(item["workers"]) for r in briefings):
                issues.append(f"{item['plan']}/{item['team']} 已交底或已锁定，不可重新安排")
    if missing:
        issues.append("锁定项目缺少已下发交底记录，需管理组核实")
    return issues


def execution_snapshot(case):
    """核对管理组提供的实绩，只读，不从扫码或发布时钟推测工序进度。"""
    from .timeline import audit_timeline
    from .qualification import certified, qualified, certificate_needs

    now = case.get("now")
    rows = deepcopy(case.get("actual_rows", []))
    staff = {w["id"]: w for w in case["workers"]}
    source = {(o["id"], s["id"]): (p, o, s) for p in case["plans"] for o in p["orders"]
              for s in o.get("steps", []) or [] if isinstance(s, dict) and "id" in s}
    facts, issues = [], []
    if any(row.get("actual_rows") or row.get("actual_briefings")
           for row in _activity_records(case)):
        issues.append("检测到分层实绩，已停止重排。请核实重复记录并汇总到全局 actual_rows 后复核工时")
    intervals = defaultdict(list)
    for r in rows:
        if not isinstance(r, dict):
            issues.append("实绩记录格式错误")
            continue
        k = r.get("order"), r.get("step")
        a, b = r.get("begin"), r.get("finish")
        if (not all(isinstance(v,str) for v in k) or k not in source
                or type(a) is not int or type(b) is not int or a >= b
                or type(now) is not int or b > now):
            issues.append(f"{k} 需核对已发生的时段及当前时刻")
            continue
        plan, order, step = source[k]
        intervals[k].append((a, b))
        if (a < max(plan["begin"]+plan["delivery"], step.get("earliest",a)) or
                b > min(plan["begin"]+plan["window"]-plan["restart"], step.get("latest_finish",b))):
            issues.append(f"{k} 实际时段超出原许可窗口")
        crew = r.get("crew")
        if (not isinstance(crew, dict) or not all(isinstance(ids, list) and
                all(isinstance(w,str) for w in ids) for ids in crew.values())
                or {t:len(ids) for t,ids in crew.items()} != step.get("crew", {})):
            issues.append(f"{k} 实际工种人数待核实")
            continue
        try:
            certs = certificate_needs(order,step)
        except ValueError:
            issues.append(f"{k} 附加证书工种待核实")
            certs = {}
        for t, ids in crew.items():
            level, minimum = step.get("grades", {}).get(t, (0, 0))
            if sum(w in staff and staff[w]["trades"].get(t, -1) >= level for w in ids) < minimum:
                issues.append(f"{k} {t} 等级组合不满足")
            for wid in ids:
                if wid not in staff or not qualified(staff[wid], t, a, b):
                    issues.append(f"{k} {wid} 施工资格待核实")
                    if wid not in staff:
                        continue
                try:
                    if not certified(staff[wid], certs.get(t, []), a, b):
                        issues.append(f"{k} {wid} 附加证书未覆盖实绩时段")
                except ValueError as exc:
                    issues.append(f"{k} {wid} {exc}")
                facts.append(dict(worker=wid, order=k[0], step=k[1], kind="work", trade=t,
                                  begin=a, finish=b, plant=plan["plant"], unit=plan["unit"],
                                  equipment=order.get("equipment"), allow_night=plan.get("allow_night", False),
                                  **({"overtime": plan["overtime"]} if "overtime" in plan else {})))
    recorded = []
    for k, slots in sorted(intervals.items()):
        slots.sort()
        minutes = sum(b-a for a,b in slots)
        target = source[k][2].get("minutes")
        if any(left[1] > right[0] for left,right in zip(slots,slots[1:])):
            issues.append(f"{k} 实绩时段重复")
        step = source[k][2]
        if (step.get("kind") == "wait" or not step.get("split", True)) and any(
                left[1] < right[0] for left,right in zip(slots,slots[1:])):
            issues.append(f"{k} 不允许中断的实绩出现空档")
        recorded.append(dict(order=k[0], step=k[1], recorded=minutes, standard=target))
    checked = audit_timeline(dict(workers=case["workers"], rules=case["rules"],
                                  events=case.get("events", []) + facts))
    issues.extend(checked["errors"])
    warnings = list(checked["warnings"])
    if not rows:
        warnings.append("未提供工序实绩，禁止把计划进度或扫码当作人员已释放")
    fixed, partial = _locks(case)
    locked = sorted(fixed | partial.keys() | set(intervals))
    return dict(now=now, actual_rows=rows, durations=recorded, locked_steps=[list(k) for k in locked],
                timeline=checked, errors=issues, warnings=warnings, read_only=True,
                note="仅复核已知记录和工时，不据此推断完工或改排未完任务。")
