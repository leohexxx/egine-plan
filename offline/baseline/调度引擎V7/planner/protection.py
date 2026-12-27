"""Common guards for issued or active work. No scheduling or data mutation."""
from collections import defaultdict
from copy import deepcopy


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


def _executing(case):
    # 实绩比阶段标签更可信。遗漏阶段字段时也不能把实际施工当成可改排的计划。
    return (case.get("stage") == "executing" or bool(case.get("actual_rows")) or
            any(p.get("stage") == "executing" or p.get("started") or p.get("completed") or p.get("executed")
                for p in case["plans"]))


def _fixed(row):
    return any(row.get(key) for key in ("locked", "started", "completed", "executed", "scanned"))


def _locked_steps(case):
    """计划 locked 只锁窗口。任务标记、已下发行和已发生事实锁定对应工序。"""
    keys = set()
    for plan in case["plans"]:
        for order in plan["orders"]:
            for step in order.get("steps", []) or []:
                if not isinstance(step, dict) or not isinstance(step.get("id"), str):
                    continue
                if _fixed(order) or _fixed(step):
                    keys.add((order["id"], step["id"]))
    for row in case.get("published_rows", []):
        if _fixed(row) or ("now" in case and row["begin"] < case["now"]):
            keys.add((row["order"], row["step"]))
    return keys


def _policy_errors(case, rows, briefings):
    issues = []
    if _executing(case):
        return ["执行阶段只核实已有记录，不能重新派工"]
    locked = _locked_steps(case)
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
    for item in case.get("published_briefings", []):
        if _fixed(item) or ("now" in case and item["begin"] < case["now"]):
            if not any(all(r[k] == item[k] for k in ("plan", "team", "begin", "finish"))
                       and sorted(r["workers"]) == sorted(item["workers"]) for r in briefings):
                issues.append(f"{item['plan']}/{item['team']} 已交底或已锁定，不可重新安排")
    return issues


def execution_snapshot(case):
    """核对管理组提供的实绩，只读，不从扫码或发布时钟推测工序进度。"""
    from .timeline import audit_timeline
    from .qualification import qualified

    now = case.get("now")
    rows = deepcopy(case.get("actual_rows", []))
    staff = {w["id"]: w for w in case["workers"]}
    source = {(o["id"], s["id"]): (p, o, s) for p in case["plans"] for o in p["orders"]
              for s in o.get("steps", []) or [] if isinstance(s, dict) and "id" in s}
    facts, issues = [], []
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
        for t, ids in crew.items():
            level, minimum = step.get("grades", {}).get(t, (0, 0))
            if sum(w in staff and staff[w]["trades"].get(t, -1) >= level for w in ids) < minimum:
                issues.append(f"{k} {t} 等级组合不满足")
            for wid in ids:
                if wid not in staff or not qualified(staff[wid], t, a, b):
                    issues.append(f"{k} {wid} 施工资格待核实")
                    if wid not in staff:
                        continue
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
    locked = sorted(_locked_steps(case) | set(intervals))
    return dict(now=now, actual_rows=rows, durations=recorded, locked_steps=[list(k) for k in locked],
                timeline=checked, errors=issues, warnings=warnings, read_only=True,
                note="仅复核已知记录和工时，不据此推断完工或改排未完任务。")
