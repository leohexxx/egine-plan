"""Fixed-scope models. Short-shift calendars are supplied as authorized intervals."""
from collections import defaultdict
from copy import deepcopy
from collections import Counter
import numpy as np

from .inputs import normalize, ranges
from .exact import _build
from .intake import inspect_plan
from .scoring import metrics
from .timeline import audit_rows


def _outside(a, b, normal):
    return b - a - sum(max(0, min(b, d) - max(a, c)) for c, d in normal)


def _usage(data, rows):
    staff = {w["id"]: w for w in data["workers"]}
    shifts, support = [], {}
    for row in rows:
        for trade, ids in row["crew"].items():
            for wid in ids:
                w = staff[wid]
                a, b = row["begin"], row["finish"]
                shifts.append(_outside(a, b, ranges(w.get("normal", w["available"]))))
                if w.get("simulated"):
                    support.setdefault(wid, {"trade": trade, "periods": []})["periods"].append(
                        {"begin": a, "finish": b, "order": row["order"], "step": row["step"]})
    return dict(overtime=sum(shifts), support=support, added=len(support),
                by_trade=dict(Counter(entry["trade"] for entry in support.values())),
                added_minutes=sum(p["finish"] - p["begin"] for w in support.values() for p in w["periods"]))


def _audit(data, record):
    """Only publish verified rows when a policy is supplied. No claim of infeasibility on rejection."""
    audit = record["timeline"] = audit_rows(data, record["rows"])
    if data.get("rules") is None:
        return dict(hours_status="not_checked", hours_note="未配置个人工时规则，未核验连续、休息与滚动工时。")
    if not audit["ok"] or audit["warnings"]:
        return dict(hours_status="failed" if not audit["ok"] else "review",
                    hours_note="个人时间轴未通过复核或存在待核条件，不能据此确定缺口或判定无解。",
                    audit_issues=audit["errors"] + audit["warnings"])
    return dict(hours_status="verified",
                hours_note="已按人员号复核连续工作、有效休息、滚动工时、班次与转场，包含已用的模拟人员。")


def solve_fixed(plan, mode="time", *, seconds=10, compare=True, tolerance=0):
    """All supplied orders must be completed. Tolerance units: people or minutes."""
    if mode not in ("time", "people", "overtime", "support"):
        raise ValueError("未知主目标")
    if type(tolerance) is not int or tolerance < 0:
        raise ValueError("容差需为非负整数")
    pre = inspect_plan(plan)
    if pre["errors"]:
        return dict(status="invalid", errors=pre["errors"], blocked=pre["blocked"])
    data = normalize(pre["data"])
    ass = {}
    model, choices, finish, costs, read = _build(data, ass)
    # Force every project without changing the source's P1/P2 reporting categories.
    for variable in choices.values():
        model.lb[variable] = 1
    staff = {w["id"]: w for w in data["workers"]}
    positions = defaultdict(list)
    for y, (wid, _, a, b) in ass.items():
        positions[wid].append(y)
    counts = {}
    if mode in ("people", "support"):
        for wid, variables in positions.items():
            if mode == "support" and not staff[wid].get("simulated"):
                continue
            used = counts[wid] = model.var()
            for y in variables:
                model.constraint([(used, 1), (y, -1)], lo=0)
            model.constraint([(y, 1) for y in variables] + [(used, -1)], lo=0)
        # Identical synthetic workers of each trade are interchangeable.
        last = {}
        for wid, used in counts.items():
            if mode == "support" and staff[wid].get("simulated"):
                # Only interchangeable when validity periods and scoring attributes agree too.
                key = repr({k: v for k, v in staff[wid].items() if k != "id"})
                if key in last:
                    model.constraint([(used, 1), (last[key], -1)], hi=0)
                last[key] = used
    target = np.zeros(len(model.lb))
    tie = np.zeros_like(target)
    tie[finish] = 1
    if mode == "time":
        target[finish] = 1
        tie[:] = 0
    elif mode == "overtime":
        for y, (wid, _, a, b) in ass.items():
            w = staff[wid]
            target[y] = _outside(a, b, ranges(w.get("normal", w["available"])))
    else:
        target[list(counts.values())] = 1
    if mode == "support":
        tie[:] = 0
        for y, (wid, _, a, b) in ass.items():
            if wid in counts:
                tie[y] = b - a
    work_bound = sum(s["minutes"] * sum(s["crew"].values())
                     for o in data["orders"] for s in o["steps"])
    # Bound the lower-tier objective by the total workload or the horizon.
    scale = 1 + max(data["window"], work_bound)
    def decode(x):
        rows = read(x)
        record = dict(rows=rows, **metrics(data, rows), **_usage(data, rows))
        if record["deferred"]:
            raise ValueError("固定清单漏排委托单")
        value = {"time": record["resume"] - data["restart"], "people": record["people"],
                 "overtime": record["overtime"], "support": record["added"]}[mode]
        if value != round(float(target @ x)):
            raise ValueError("目标值与独立复算不符")
        return record, value
    result = model.run(target * scale + tie, seconds)
    if result.status == 2:
        return dict(status="infeasible", hours_status="no_solution", hours_note="短班模型无解，无方案可复核。")
    if result.status not in (0, 1) or result.x is None:
        return dict(status="unknown", hours_status="no_solution", hours_note="未取得方案，个人工时未核。")
    primary, best = decode(result.x)
    audit = _audit(data, primary)
    if audit["hours_status"] in ("failed", "review"):
        return dict(status="unknown", mode=mode, tolerance=tolerance, **audit)
    out = dict(status="optimal" if result.status == 0 else "feasible",
               mode=mode, primary=primary, tolerance=tolerance, **audit)
    if not compare:
        return out
    # Support headcount is never traded away; its tolerance applies to support minutes.
    model.constraint([(i, v) for i, v in enumerate(target) if v],
                     hi=best + (0 if mode == "support" else tolerance))
    if mode == "support":
        model.constraint([(i, v) for i, v in enumerate(tie) if v],
                         hi=primary["added_minutes"] + tolerance)
    secondary = np.zeros_like(target)
    for y, cost in costs.items():
        secondary[y] = cost * (data["window"] + 1)
    secondary[finish] = 1
    other = model.run(secondary, seconds)
    if other.status == 2:
        raise RuntimeError("综合案未能保留原案")
    if other.status in (0, 1) and other.x is not None:
        candidate, value = decode(other.x)
        if mode == "support" and (value > best or
                                candidate["added_minutes"] > primary["added_minutes"] + tolerance):
            raise RuntimeError("综合案增加增援人数或增援占用超出容差")
        if value > best + tolerance:
            raise RuntimeError("综合案超出容差")
        secondary_audit = _audit(data, candidate)
        if secondary_audit["hours_status"] in ("failed", "review"):
            out.update(balanced=primary, balanced_status="primary_fallback",
                       balanced_audit=secondary_audit)
            return out
        out["balanced"] = min((primary, candidate), key=lambda s: (s["cost"], s["resume"]))
        out["balanced_status"] = "optimal" if result.status == other.status == 0 else "feasible"
    else:
        out.update(balanced=primary, balanced_status="primary_fallback")
    return out


def _slice(data, ids):
    lookup = {o["id"]: o for o in data["orders"]}
    picked = set(ids)
    pending = list(picked)
    while pending:
        for link in lookup[pending.pop()].get("requires", []):
            if link["order"] not in picked:
                pending.append(link["order"])
                picked.add(link["order"])
    return {**data, "orders": [o for o in data["orders"] if o["id"] in picked],
            "mutex": [p for p in data.get("mutex", []) if set(p) <= picked]}


def _extend(part, rules, overtime):
    plan = deepcopy(part)
    plan["window"] = rules["max_window"]
    for worker in plan["workers"]:
        worker.setdefault("normal", worker["available"])
        if overtime:
            worker["available"] = ranges(worker["available"] + worker.get("extra", []))
    return plan


def _reinforce(part, rules):
    plan = deepcopy(part)
    peak, grades = Counter(), Counter()
    for order in part["orders"]:
        for step in order["steps"]:
            for trade, count in step["crew"].items():
                peak[trade] += count
                grades[trade] = max(grades[trade], step.get("grades", {}).get(trade, [1])[0])
    for trade, cap in peak.items():
        for index in range(min(cap, rules.get("support_limit", cap))):
            plan["workers"].append(dict(id=f"模拟-{trade}-{index+1}", trades={trade: grades[trade]},
                                        main=trade, simulated=True, history=[],
                                        available=rules["support_available"]))
    return plan


def gaps(data, *, seconds=5):
    """Three independent fixed-scope comparisons. Never mutate an original order."""
    checked = inspect_plan(data)
    if checked["errors"]:
        return dict(status="invalid", errors=checked["errors"], blocked=checked["blocked"])
    data = normalize(checked["data"])
    rules = data["gap_options"]
    if type(rules.get("support_limit", 0)) is not int or rules.get("support_limit", 0) < 0:
        raise ValueError("增援人数上限须为非负整数")
    if rules["max_window"] < data["window"]:
        raise ValueError("延长情景不得缩短窗口")
    tiers = []
    for p in ("P0", "P1", "P2"):
        part = _slice(data, [o["id"] for o in data["orders"] if o["priority"] <= p])
        tier = {"scope": p, "orders": [o["id"] for o in part["orders"]]}
        for label, model, target in (
            ("support", _reinforce(part, rules), "support"),
            ("normal", _extend(part, rules, False), "time"),
            ("adjusted", _extend(part, rules, True), "time"),
        ):
            trial = solve_fixed(model, target, compare=False, seconds=seconds)
            if "primary" in trial:
                trial["extension"] = max(0, trial["primary"]["resume"] - data["window"])
            tier[label] = trial
        tiers.append(tier)
    scope = "单班、同设备、依给定人员日历及增援上限。不可行只针对给定搜索范围。"
    if data.get("rules") is None:
        scope += "未配置个人工时规则，连续、休息与滚动工时未核。"
    else:
        scope += "逐案核验个人工时，复核失败或待核只标未判定，不出具该案缺口。"
    return dict(status="measured", tiers=tiers, limits=rules, scope_note=scope)
