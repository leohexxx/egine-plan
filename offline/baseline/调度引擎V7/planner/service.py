"""Read-only entry point. Every exported result is scored again from named rows."""
from collections import defaultdict
from copy import deepcopy
from .intake import inspect_plan
from .verify import check_schedule
from .inputs import normalize
from .scoring import metrics, rank
from .heuristics import heuristic
from .exact import optimize
from .fixed import solve_fixed
from .timeline import audit_rows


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
    """Record a human decision against a precise link. Never mutate the standard."""
    result = deepcopy(data)
    trace = []
    for d in decisions or []:
        action = d["action"]
        if action not in ("keep", "exclude_once", "request_revision"):
            raise ValueError("搭接确认动作不合法")
        order = next((o for o in result["orders"] if o["id"] == d["target"]), None)
        if order is None or d["link"] not in order.get("requires", []):
            raise ValueError("需准确指定原始搭接")
        if action == "exclude_once":
            if not d.get("confirmed_by"):
                raise ValueError("解除本次搭接需记录确认人")
            order["requires"].remove(d["link"])
        trace.append(dict(d, removed=action == "exclude_once"))
    for tag in ("delivery", "restart"):
        if result.get(tag + "_in_standard"):
            result[tag] = 0
    tagged = [(o,s) for o in result["orders"] for s in (o.get("steps") or [])
              if isinstance(s,dict) and s.get("pre_completed") is True or
              isinstance(s,dict) and o.get("pre_completed") is True]
    if tagged:
        original=inspect_plan(result)
        if original["errors"]:
            raise ValueError("含停机前完成标记时须先消除结构异常 " + str(original["errors"][0]))
        finished = {(o["id"],s["id"]) for o,s in tagged}
        done_nodes=set()
        for o in result["orders"]:
            for node in {s["end"] for s in o["steps"]}:
                if all((o["id"],s["id"]) in finished for s in o["steps"] if s["end"]==node):
                    done_nodes.add((o["id"],node))
        for o,s in tagged:
            if any(x["end"]==s["start"] for x in o["steps"]) and (o["id"],s["start"]) not in done_nodes:
                raise ValueError("提前完成工序存在未完前置")
            if any((d["order"],d["node"]) not in done_nodes for d in o.get("requires",[]) if d["at"]==s["start"]):
                raise ValueError("提前完成工序存在未完跨单前置")
            trace.append(dict(order=o["id"],step=s["id"],action="pre_completed",minutes=s["minutes"]))
        for o in result["orders"]:
            o["steps"]=[s for s in o["steps"] if (o["id"],s["id"]) not in finished]
        done={o["id"] for o in result["orders"] if not o["steps"]}
        result["orders"]=[o for o in result["orders"] if o["steps"]]
        for o in result["orders"]:
            links=[]
            for d in o.get("requires",[]):
                if (d["order"],d["node"]) not in done_nodes:
                    links.append(d)
                elif d["order"] not in done:
                    if o["id"] not in original["required"]:
                        raise ValueError("可选项目依赖部分已完前置节点，请先确认整单范围")
                    result.setdefault("required_remaining",[]).append(d["order"])
            o["requires"]=[d for d in links if any(s["start"]==d["at"] for s in o["steps"])]
        result["mutex"]=[p for p in result.get("mutex",[]) if not done.intersection(p)]
    return result, trace


def trial(data, patches=None, *, seconds=10, mode="select", decisions=None, engine="auto"):
    data, trace = resolved(data, decisions)
    checked = inspect_plan(data, patches)
    original = normalize(checked.pop("data"))
    if any(o.get("briefing") for o in original["orders"]):
        raise ValueError("集中交底需使用 dispatch 联合调度入口")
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
    size = sum(sum(s["crew"].values()) for o in plan["orders"] for s in o["steps"])
    large = size * len(plan["workers"]) * (plan["window"] // plan["tick"]) > 350000
    if large and engine == "exact":
        raise ValueError("超出当前整型模型的内存保护值，可使用 auto 或 ga")
    use_fast = engine in ("ga", "sgs") or (engine == "auto" and large)
    if use_fast:
        # All candidates undergo the same independent validation as exact solutions.
        candidates = [heuristic(plan)]
        if engine != "sgs":
            candidates += [heuristic(plan, genetic=True, evaluations=8, seed=113)]
        pool = [(metrics(plan, r), r) for r in candidates if r is not None]
        if pool:
            from .fixed import _usage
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
    out["solver"] = {k:v for k,v in result.items() if k not in ("primary","balanced")}
    out["eligible_deferrals"] = [o["id"] for o in valid["orders"]
                                   if o["priority"]=="P2" and o["id"] not in required]
    states = {"optimal":"本模型已证最优","feasible":"已有可行方案，未证最优","primary_fallback":"沿用主方案",
              "unknown":"尚未找到可行解，不能判定无解","infeasible":"给定短班模型已证明不可行"}
    orders = {o["id"]:o for o in valid["orders"]}
    for key,title in (("primary","主目标方案"), ("balanced","综合平衡方案")):
        if key not in result:
            continue
        raw = result[key]
        rows = raw if isinstance(raw,list) else raw["rows"]
        issues = check_schedule(valid, rows, required=required)
        audit = audit_rows(valid, rows)
        if audit["status"] != "missing_rules":
            issues.extend(audit["errors"])
        from .fixed import _usage
        sol = dict(metrics(valid,rows), **_usage(valid,rows))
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
                                    rows=decorated, verified=not issues, issues=issues,
                                    timeline=audit, demand=demand(rows)))
    status = result["status"]
    label = states[status]
    if not original.get("rules"):
        out["scope"] += "未提供个人工时参数，未核验连续工时、滚动工时等规则。"
    elif any(s["timeline"]["warnings"] for s in out["solutions"]):
        out["scope"] += "地点等信息待核，详见人员时间轴提示。"
        status, label = "review", "有待核实的现场条件"
    if checked["errors"]:
        status, label = "partial","存在异常，仅展示正常部分的试算"
    if checked["missing_required"]:
        status, label = "partial","必做范围受阻，整次按期尚不能确认"
    if any(not s["verified"] for s in out["solutions"]):
        status, label = "invalid","复核失败，不能使用该方案"
    out.update(code=status, status=label)
    return out
