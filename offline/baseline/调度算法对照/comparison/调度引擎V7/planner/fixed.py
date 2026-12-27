"""Fixed-scope models. Short-shift calendars are supplied as authorized intervals."""
from collections import defaultdict
from copy import deepcopy
from collections import Counter
import numpy as np

from .inputs import normalize, ranges
from .exact import _build
from .short_scope import prepare_short
from .scoring import metrics
from .timeline import audit_rows, _calendars, _choose_shift
from .briefing_scope import minimum_window, needs_joint, solve_joint


def _outside(a, b, normal):
    return b - a - sum(max(0, min(b, d) - max(a, c)) for c, d in normal)


def _usage(data, rows):
    staff = {w["id"]: w for w in data["workers"]}
    duties, support = defaultdict(list), {}
    for row in rows:
        for trade, ids in row["crew"].items():
            for wid in ids:
                w = staff[wid]
                a, b = row["begin"], row["finish"]
                duties[wid].append(dict(kind="work",begin=a,finish=b))
                if "overtime" in data:
                    duties[wid][-1]["overtime"]=ranges(data["overtime"])
                if w.get("simulated"):
                    support.setdefault(wid, {"trade": trade, "periods": []})["periods"].append(
                        {"begin": a, "finish": b, "order": row["order"], "step": row["step"]})
    overtime,shift_errors = 0,[]
    for wid,events in duties.items():
        _,normal,_ = _choose_shift(_calendar(staff[wid]), events, shift_errors)
        overtime += sum(_outside(e["begin"], e["finish"], normal) for e in events)
    if shift_errors and not data.get("rules"):
        raise ValueError("缺少工时规则且已知班次存在冲突，需先核实 " + shift_errors[0])
    return dict(overtime=overtime, support=support, added=len(support),
                by_trade=dict(Counter(entry["trade"] for entry in support.values())),
                added_minutes=sum(p["finish"] - p["begin"] for w in support.values() for p in w["periods"]))


def _calendar(w):
    # Same authorization convention as audit_rows for short-shift inputs.
    return dict(w,overtime=w["available"]) if "normal" in w and "overtime" not in w else w


def _overtime_costs(model, data, staff, positions, assignments):
    """Select one legal reference calendar per worker, shared by all their tasks."""
    coefficients,extra_positions = {},0
    plan_overtime = ranges(data["overtime"]) if "overtime" in data else None
    for wid,variables in positions.items():
        candidates = []
        for _,base,extra,dt in _calendars(_calendar(staff[wid])):
            normal = [[a+dt,b+dt] for a,b in base]
            allowed = ranges(normal+[list(interval) for interval in extra])
            by_plan = ranges(normal+plan_overtime) if plan_overtime is not None else allowed
            candidates.append((normal,allowed,by_plan))
        if len(candidates)>1:
            extra_positions += len(candidates)*len(variables)
        if extra_positions>350000:
            raise ValueError("班次组合超出短班模型内存保护范围，请缩小平移范围或使用联合入口")
        selectors = [model.var() for _ in candidates] if len(candidates)>1 else []
        if selectors:
            model.constraint([(v,1) for v in selectors],1,1)
        for y in variables:
            _,_,a,b = assignments[y]
            alternatives = []
            for i,(normal,allowed,by_plan) in enumerate(candidates):
                if _outside(a,b,allowed) or _outside(a,b,by_plan):
                    continue
                z = model.var() if selectors else y
                if selectors:
                    model.constraint([(z,1),(selectors[i],-1)],hi=0)
                alternatives.append((z,1))
                coefficients[z] = _outside(a,b,normal)
            if selectors or not alternatives:
                model.constraint(alternatives+[(y,-1)],0,0)
    return coefficients


def _audit(data, record, mode):
    """Only publish verified rows when a policy is supplied. No claim of infeasibility on rejection."""
    audit = record["timeline"] = audit_rows(data, record["rows"])
    record.update(model_verified=True,business_verified=False)
    if not data.get("rules"):
        return dict(hours_status="not_checked", hours_note="未配置个人工时规则，未核验连续、休息与滚动工时。")
    if not audit["ok"] or audit["warnings"]:
        return dict(hours_status="failed" if not audit["ok"] else "review",
                    hours_note="个人时间轴未通过复核或存在待核条件，不能据此确定缺口或判定无解。",
                    audit_issues=audit["errors"] + audit["warnings"])
    if mode=="overtime" and record["overtime"]!=audit["totals"]["overtime"]:
        return dict(hours_status="review",hours_note="加班目标与人员时间轴不一致，需用联合入口核实转场。")
    record.update(business_verified=True,overtime=audit["totals"]["overtime"])
    return dict(hours_status="verified",
                hours_note="已按人员号复核连续工作、有效休息、滚动工时、班次与转场，包含已用的模拟人员。")


def solve_fixed(plan, mode="time", *, seconds=10, compare=True, tolerance=0):
    """All supplied orders must be completed. Tolerance units: people or minutes."""
    if mode not in ("time", "people", "overtime", "support"):
        raise ValueError("未知主目标")
    if type(tolerance) is not int or tolerance < 0:
        raise ValueError("容差需为非负整数")
    pre, trace = prepare_short(plan,support=mode=="support",joint=True)
    if pre["errors"]:
        return dict(status="invalid", errors=pre["errors"], blocked=pre["blocked"])
    data = normalize(pre["data"])
    if needs_joint(data):
        return dict(solve_joint(data,mode,seconds=seconds,compare=compare,tolerance=tolerance),decisions=trace)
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
    overtime = _overtime_costs(model,data,staff,positions,ass) if mode=="overtime" else {}
    target = np.zeros(len(model.lb))
    tie = np.zeros_like(target)
    tie[finish] = 1
    if mode == "time":
        target[finish] = 1
        tie[:] = 0
    elif mode == "overtime":
        for y,minutes in overtime.items():
            target[y] = minutes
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
    def decode(x, *, balanced=False):
        rows = read(x)
        record = dict(rows=rows, **metrics(data, rows), **_usage(data, rows))
        if record["deferred"]:
            raise ValueError("固定清单漏排委托单")
        value = {"time": record["resume"] - data["restart"], "people": record["people"],
                 "overtime": record["overtime"], "support": record["added"]}[mode]
        encoded = round(float(target @ x))
        # The balanced objective may select a legal but costlier calendar than
        # the timeline's cheapest choice for the very same assignment.
        if value != encoded and not (balanced and mode=="overtime" and value<encoded):
            raise ValueError("目标值与独立复算不符")
        return record, value
    result = model.run(target * scale + tie, seconds)
    if result.status == 2:
        return dict(status="infeasible", hours_status="no_solution", hours_note="短班模型无解，无方案可复核。")
    if result.status not in (0, 1) or result.x is None:
        return dict(status="unknown", hours_status="no_solution", hours_note="未取得方案，个人工时未核。")
    primary, best = decode(result.x)
    audit = _audit(data, primary, mode)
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
        candidate, value = decode(other.x, balanced=True)
        if mode == "support" and (value > best or
                                candidate["added_minutes"] > primary["added_minutes"] + tolerance):
            raise RuntimeError("综合案增加增援人数或增援占用超出容差")
        if value > best + tolerance:
            raise RuntimeError("综合案超出容差")
        secondary_audit = _audit(data, candidate, mode)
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
        if "shifts" not in worker:
            worker.setdefault("normal", worker["available"])
        if overtime:
            worker["available"] = ranges(worker["available"] + worker.get("extra", []))
            if "shifts" in worker and "overtime" not in worker:
                worker["overtime"]=worker.get("extra",[])
    return plan


def _reinforce(part, rules):
    plan = deepcopy(part)
    peak, grades = Counter(), Counter()
    allow_handover = needs_joint(part) and "support_limit" in rules
    for order in part["orders"]:
        for step in order["steps"]:
            if step.get("kind")=="briefing":
                continue
            for trade, count in step["crew"].items():
                # A single long operation can need relief workers in addition
                # to simultaneous positions. Respect the configured pool cap.
                segments = step["minutes"]//part["tick"] if allow_handover and step.get("change",True) else 1
                peak[trade] += count * segments
                grades[trade] = max(grades[trade], step.get("grades", {}).get(trade, [1])[0])
    for trade, cap in peak.items():
        for index in range(min(cap, rules.get("support_limit", cap))):
            plan["workers"].append(dict(id=f"模拟-{trade}-{index+1}", trades={trade: grades[trade]},
                                        main=trade, simulated=True, history=[],
                                        available=rules["support_available"]))
    return plan


def gaps(data, *, seconds=5):
    """Three independent fixed-scope comparisons. Never mutate an original order."""
    checked, trace = prepare_short(data,joint=True)
    if checked["errors"]:
        return dict(status="invalid", errors=checked["errors"], blocked=checked["blocked"])
    original=checked["data"]
    rules=original.get("gap_options")
    if not isinstance(rules,dict) or type(rules.get("max_window")) is not int:
        raise ValueError("缺口测算需提供最大停机窗口 gap_options.max_window")
    if type(rules.get("support_limit", 0)) is not int or rules.get("support_limit", 0) < 0:
        raise ValueError("增援人数上限须为非负整数")
    if rules.get("support_limit")!=0 and "support_available" not in rules:
        raise ValueError("缺口测算需提供模拟增援可用时段 gap_options.support_available")
    # Explicit calendars can extend beyond the original window. A missing
    # availability mask must not erase those shifts before running either case.
    for worker in original["workers"]:
        if isinstance(worker,dict) and "available" not in worker and (
                "normal" in worker or "shifts" in worker):
            worker["available"]=ranges([[a+dt,b+dt] for _,normal,_,dt in _calendars(worker)
                                        for a,b in normal])
    data = normalize(original)
    if rules["max_window"] < data["window"]:
        raise ValueError("延长情景不得缩短窗口")
    tiers = []
    for p in ("P0", "P1", "P2"):
        part = _slice(data, checked["required"] + [o["id"] for o in data["orders"] if o["priority"] <= p])
        tier = {"scope": p, "orders": [o["id"] for o in part["orders"]]}
        bound=tier["minimum_window"]=minimum_window(part)
        for label, model, target in (
            ("support", _reinforce(part, rules), "support"),
            ("normal", _extend(part, rules, False), "time"),
            ("adjusted", _extend(part, rules, True), "time"),
        ):
            trial = solve_fixed(model, target, compare=False, seconds=seconds)
            if "primary" in trial:
                trial["extension"] = max(0, trial["primary"]["resume"] - data["window"])
                trial["resume"]=trial["primary"]["resume"]
                trial["overtime"]=trial["primary"]["overtime"]
                if label=="support":
                    trial["support_effect"]="feasible" if trial["primary"]["added"] else "not_needed"
            elif label=="support":
                if bound>data["window"]:
                    trial.update(support_effect="insufficient_time",minimum_extension=bound-data["window"],
                                 message=f"必要工序、交底与预留至少需 {bound} 分钟，补人无效。")
                else:
                    trial.update(support_effect="unknown",
                                 message="给定模拟池或搜索范围内无已核方案，补人缺口未判定。")
            tier[label] = trial
        if all("primary" in tier[k] for k in ("adjusted","normal")):
            tier["overtime_change"]=tier["adjusted"]["overtime"]-tier["normal"]["overtime"]
        tiers.append(tier)
    scope = "单班、同设备、依给定人员日历及增援上限。不可行只针对给定搜索范围。"
    if needs_joint(data):
        scope = "按给定人员与授权日历测算，含交底的清单复用联合调度。仅比较已核候选，未判定不代表零缺口。"
    if not data.get("rules"):
        scope += "未配置个人工时规则，连续、休息与滚动工时未核。"
    else:
        scope += "逐案核验个人工时，复核失败或待核只标未判定，不出具该案缺口。"
    return dict(status="measured", tiers=tiers, limits=rules, scope_note=scope,decisions=trace)
