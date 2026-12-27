"""Read-only entry point. Every exported result is scored again from named rows."""
from collections import defaultdict
from .short_scope import prepare_short
from .intake import _reach
from .verify import check_schedule
from .inputs import normalize
from .scoring import metrics, rank
from .heuristics import heuristic
from .exact import optimize
from .fixed import solve_fixed, _usage
from .timeline import audit_rows
from .briefing_scope import needs_joint, solve_joint


def demand(rows):
    events = defaultdict(lambda: defaultdict(int))
    for r in rows:
        for trade, ids in r["crew"].items():
            events[trade][r["begin"]] += len(ids)
            events[trade][r["finish"]] -= len(ids)
    result = {}
    for trade, changes in events.items():
        times, n, curve = sorted(changes), 0, []
        for a, b in zip(times, times[1:]):
            n += changes[a]
            if n:
                curve.append([a, b, n])
        peak = max((r[2] for r in curve), default=0)
        result[trade] = dict(peak=peak, curve=curve, periods=[r[:2] for r in curve if r[2] == peak])
    return result


def resolved(data, decisions=None):
    """Preview an in-memory link decision. Stored decisions require explicit scope in trial."""
    checked, trace = prepare_short(data, decisions=decisions, strict=False)
    return checked["data"], trace


def trial(data, patches=None, *, seconds=10, mode="select", decisions=None, engine="auto"):
    checked, trace = prepare_short(data, patches, decisions, joint=True)
    original = normalize(checked.pop("data"))
    ready = set(checked["ready"])
    required = (set(checked["required"]) | set(data.get("required_remaining", []))) & ready
    checked["required"] = sorted(set(checked["required"]) | required)
    if mode != "select":
        required = ready
        checked["required"] = sorted(o["id"] for o in original["orders"])
        checked["missing_required"] = sorted(set(checked["required"]) - ready)
    plan = {**original, "orders": [{**o, "priority": "P0" if o["id"] in required else o["priority"]}
                                  for o in original["orders"] if o["id"] in ready],
            "mutex": [p for p in original.get("mutex", []) if set(p) <= ready]}
    valid = {**plan, "orders": [o for o in original["orders"] if o["id"] in ready]}
    out = {k: original.get(k) for k in ("plan","window","delivery","restart","tolerance")}
    if mode != "select":
        out["tolerance"] = original.get("tolerances", {}).get(mode, 0)
    names = {"time":"固定清单最早复机", "people":"固定清单去重人数最少",
             "overtime":"固定清单加班最少", "select":"逐级选单后尽早复机"}
    out.update(checked, mode=mode, decisions=trace, solutions=[], objective=names[mode],
               tolerance_unit="人" if mode == "people" else "分钟",
               scope="短班离散模型，按授权时段、整道工序、同一作业地点试算。未含集中交底、人员接替及跨地点调度。")
    joint=needs_joint(plan)
    size = sum(sum(s.get("crew",{}).values()) for o in plan["orders"] for s in o["steps"] if s.get("kind")!="briefing")
    large = size * len(plan["workers"]) * (plan["window"] // plan["tick"]) > 350000
    if large and engine == "exact" and not joint:
        raise ValueError("超出当前整型模型的内存保护值，可使用 auto 或 ga")
    use_fast = engine in ("ga", "sgs") or (engine == "auto" and large)
    if joint:
        result=solve_joint(plan,mode,seconds=seconds,tolerance=out["tolerance"])
        out["scope"]="集中交底与施工按联合调度复核。工序与交底用停机后分钟，个人时间轴用绝对分钟。仅比较已核候选，未证最优。"
    elif use_fast:
        # All candidates undergo the same independent validation as exact solutions.
        candidates = [heuristic(plan)]
        if engine != "sgs":
            candidates += [heuristic(plan, genetic=True, evaluations=8, seed=113)]
        pool = [(metrics(plan, r), r) for r in candidates if r is not None]
        if pool:
            for m,r in pool:
                m.update(_usage(plan,r))
            key = dict(select="resume", time="resume", people="people", overtime="overtime")[mode]
            best, rows = min(pool, key=lambda x: (-x[0]["p1"], -x[0]["p2"], x[0][key], rank(x[0])))
            allowed = [(m,r) for m,r in pool if m["p1"] == best["p1"] and m["p2"] == best["p2"]
                       and m[key] <= best[key] + out["tolerance"]]
            second = min(allowed, key=lambda x:(x[0]["cost"], x[0]["resume"]))[1]
            result = dict(status="feasible", primary=rows, balanced=second, balanced_status="feasible")
        else:
            result = dict(status="unknown")
    elif mode == "select":
        result = optimize(plan, seconds=seconds)
    else:
        result = solve_fixed(plan, mode, seconds=seconds, tolerance=out["tolerance"])
    out["engine"] = ("SGS" if engine == "sgs" else "SGS + GA") if use_fast else "HiGHS MILP"
    if joint:
        out["engine"]=result["engine"]
    out["solver"] = {k:v for k,v in result.items() if k not in ("primary","balanced")}
    parents = {o["id"]:[d["order"] for d in o.get("requires",[])] for o in valid["orders"]}
    protected = _reach(required | {o["id"] for o in valid["orders"] if o["priority"]!="P2"}, parents)
    out["eligible_deferrals"] = [o["id"] for o in valid["orders"] if o["id"] not in protected]
    states = {"optimal":"本模型已证最优","feasible":"已有可行方案，未证最优","primary_fallback":"沿用主方案",
              "unknown":"尚未找到可行解，不能判定无解","infeasible":"给定短班模型已证明不可行"}
    orders = {o["id"]:o for o in valid["orders"]}
    for key,title in (("primary","主目标方案"), ("balanced","综合平衡方案")):
        if key not in result:
            continue
        raw = result[key]
        rows = raw if isinstance(raw,list) else raw["rows"]
        if joint:
            # The joint validator has already reconstructed segments, transfers
            # and actual briefing rosters against this same input.
            issues=[]
            audit=raw["timeline"]
            sol={k:v for k,v in raw.items() if k not in ("rows","timeline","verified","model_verified","business_verified")}
            sol.update(metrics(valid,rows))
        else:
            issues = check_schedule(valid, rows, required=required)
            audit = audit_rows(valid, rows)
            sol = dict(metrics(valid,rows), **_usage(valid,rows))
        if audit["status"] != "missing_rules":
            issues.extend(audit["errors"])
        if audit["ok"]:
            if mode=="overtime" and sol["overtime"]!=audit["totals"]["overtime"]:
                issues.append("加班目标与个人时间轴不一致，不能据此比较")
            sol["overtime"]=audit["totals"]["overtime"]
        sol["to_confirm"] = [k for k in sol["deferred"] if orders[k]["priority"]=="P1"]
        sol["suggest_defer"] = [k for k in sol["deferred"] if k in out["eligible_deferrals"]]
        decorated = []
        for r in rows:
            o = orders[r["order"]]
            s = next(s for s in o["steps"] if s["id"] == r["step"])
            decorated.append(dict(r, label=s.get("name",s["id"]),priority=o["priority"]))
        condition = result["status" if key=="primary" else "balanced_status"]
        if key=="balanced" and result.get("balanced_source")=="primary_fallback":
            condition="primary_fallback"
        out["solutions"].append(dict(sol, title=title, status=states[condition] if not issues else "复核失败",
                                    rows=decorated, verified=not issues, model_verified=not issues,
                                    business_verified=bool(sol.get("constraints_verified",True)
                                                           and not issues and audit["ok"] and not audit["warnings"]
                                                           and not checked["errors"] and not checked["missing_required"]),
                                    issues=issues,
                                    timeline=audit, demand=demand(rows)))
    status = result["status"]
    label = states[status]
    if joint and result.get("message"):
        label=result["message"]
    if not original.get("rules"):
        out["scope"] += "未提供个人工时参数，仅核验短班模型，未核验连续工时、滚动工时等规则，业务验收未完成。"
    elif any(s["timeline"]["warnings"] for s in out["solutions"]):
        out["scope"] += "地点等信息待核，详见人员时间轴提示。"
        status, label = "review", "有待核实的现场条件"
    if checked["errors"]:
        status, label = "partial","存在异常，仅展示正常部分的试算"
    if checked["missing_required"]:
        status, label = "partial","必做范围受阻，整次按期尚不能确认"
    if any(not s["verified"] for s in out["solutions"]):
        status, label = "invalid","复核失败，不能使用该方案"
    out.update(code=status, status=label,
               model_verified=bool(out["solutions"]) and all(s["model_verified"] for s in out["solutions"]),
               business_verified=status in ("optimal","feasible") and bool(out["solutions"])
               and all(s["business_verified"] for s in out["solutions"]))
    return out
