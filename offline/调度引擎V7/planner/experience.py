"""Optional count-based experience scoring. No planner imports on the scoring path."""
from __future__ import annotations

from copy import deepcopy
from datetime import date

COUNTS = ("personal_visits", "personal_days", "team_visits", "team_days")
FIELDS = (*COUNTS, "cross_team")
SCOPE = "适用于常规试排、记忆搜索及抢修查询。含权重的记忆搜索按同一计分规则复核。"


def team_spans(wid, items):
    def day(value):
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError("班组归属日期须为 YYYY-MM-DD")
        return value

    if not isinstance(items, list) or not items:
        raise ValueError(f"{wid} 班组归属时段须为非空列表")
    spans = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("team"), str) or not item["team"].strip():
            raise ValueError(f"{wid} 班组归属缺少有效班组")
        a, b = day(item.get("from")), day(item.get("until"))
        if a >= b:
            raise ValueError(f"{wid} 班组归属结束日须晚于开始日")
        spans.append((a, b, item["team"]))
    spans.sort()
    if any(prev[1] > nxt[0] for prev, nxt in zip(spans, spans[1:])):
        raise ValueError(f"{wid} 班组归属时段重叠")
    return spans


def team_review(workers, starts):
    """历史归属完全缺失时保留旧版计算并明示依据，不能推定已核实。"""
    scanned = {wid for _,wid in starts}
    missing = sorted(wid for wid in scanned if "team_periods" not in workers[wid])
    return dict(scanned_workers=len(scanned), dated_workers=len(scanned)-len(missing),
                fallback_workers=missing, verified=bool(scanned) and not missing,
                warnings=[f"{wid} 缺少历史班组，扫码按当前所属班组暂计，请核实调组记录。" for wid in missing])


def apply_team_periods(workers, refs, starts, teams):
    """单次参与按首次开工所属班组记人次，跨组后每个扫码日按当日归属记人天。"""
    periods = {wid: team_spans(wid, w["team_periods"])
               for wid,w in workers.items() if "team_periods" in w}
    if not periods:
        return teams
    result = {}
    for (oid, wid), dates in sorted(starts.items()):
        sid = refs[oid][1]
        for i, dt in enumerate(sorted(dates)):
            team = workers[wid]["team"]
            if wid in periods:
                team = next((t for a, b, t in periods[wid] if a <= dt < b), None)
                if team is None:
                    raise ValueError(f"{wid} 的扫码日期 {dt} 未覆盖班组归属")
            record = result.setdefault(team, {}).setdefault(sid, dict(visits=0, days=0))
            record["visits"] += int(i == 0)
            record["days"] += 1
    return result


def checked(weights):
    if (not isinstance(weights, dict) or not weights or set(weights) - set(FIELDS)
            or any(type(v) is not int or not 0 <= v <= 10000 for v in weights.values())):
        raise ValueError("experience_weights 须给出合法维度和 0 到 10000 的整数权重")
    return {k: weights.get(k, 0) for k in FIELDS}


def _count(table, standard, label):
    if standard is None:
        return 0
    if isinstance(table, list) and label.endswith("history"):
        return table.count(standard)
    if not isinstance(table, dict):
        raise ValueError(f"{label} 应按标准项目提供统计值")
    n = table.get(standard, 0)
    if type(n) is not int or n < 0:
        raise ValueError(f"{label} 统计值须为非负整数")
    return n


def _team(data, worker, field, standard):
    # Prepared snapshots already include the full team aggregates. Never add them twice.
    if worker.get("team_" + field) is not None:
        return _count(worker["team_" + field], standard, "team_" + field)
    team = worker.get("team")
    if not team:
        return 0
    return sum(_count(peer.get(field, {}), standard, field)
               for peer in data.get("workers", [worker])
               if not peer.get("simulated") and peer.get("team") == team)


def prepare_scoring(data):
    """Validate count tables once and cache only missing roster aggregates on detached records."""
    from collections import Counter, defaultdict
    weights = checked(data["experience_weights"])
    people = [dict(w) for w in data["workers"]]
    teams = defaultdict(Counter)
    for w in people:
        for name in ("history", "history_days", "team_history", "team_history_days"):
            table = w.get(name, {})
            if name.startswith("team_") and table is None:
                continue
            if isinstance(table, list) and name.endswith("history"):
                if any(not isinstance(sid, str) or not sid.strip() for sid in table):
                    raise ValueError(f"{name} 标准项目号无效")
                table = Counter(table)
            if (not isinstance(table, dict) or any(not isinstance(sid, str) or not sid.strip()
                    or type(v) is not int or v < 0 for sid, v in table.items())):
                raise ValueError(f"{name} 需按项目号提供非负整数履历")
            if not name.startswith("team_") and w.get("team") and not w.get("simulated"):
                teams[w["team"],name].update(table)
    cached = {key:dict(table) for key,table in teams.items()}
    for w in people:
        for name in ("history", "history_days"):
            if w.get("team_" + name) is None:
                w["team_" + name] = cached.get((w.get("team"),name), {})
    return dict(data, workers=people, experience_weights=weights)


def explain(data, order, worker):
    """Non-negative integer cost with decreasing marginal benefit of more history."""
    weights = checked(data["experience_weights"])
    sid = order.get("standard")
    if not sid and any(weights[k] for k in COUNTS):
        raise ValueError("启用履历评分需指定标准项目号")
    counts = dict(personal_visits=_count(worker.get("history", {}), sid, "history"),
                  personal_days=_count(worker.get("history_days", {}), sid, "history_days"),
                  team_visits=_team(data, worker, "history", sid),
                  team_days=_team(data, worker, "history_days", sid))
    cross = None
    if worker.get("team") and order.get("team"):
        cross = order["team"] != worker["team"]
    costs = {k: weights[k] // (1 + counts[k]) for k in COUNTS}
    costs["cross_team"] = weights["cross_team"] if cross else 0
    return dict(counts=counts, cross_team=cross, costs=costs, penalty=sum(costs.values()))


def _evaluate(data):
    from .service import trial
    from .source import prepare_source

    snapshot = prepare_source(data)
    plan = snapshot["plan"]
    if snapshot["inspection"]["errors"]:
        raise ValueError("对照前请先处理预检异常")
    if any(o.get("scanned") or o.get("started") or o.get("completed") for o in plan["orders"]):
        raise ValueError("履历权重对照请使用尚未开工的计划快照")
    result = trial(plan, engine="exact")
    primary = next(iter(result["solutions"]), None)
    selection = []
    if primary and primary["verified"]:
        orders = {o["id"]: o for o in plan["orders"]}
        workers = {w["id"]: w for w in plan["workers"]}
        for row in primary["rows"]:
            o = orders[row["order"]]
            for trade, ids in row["crew"].items():
                for wid in ids:
                    item = dict(order=o["id"], step=row["step"], trade=trade, worker=wid)
                    if "experience_weights" in plan:
                        item["preference"] = explain(plan, o, workers[wid])
                    selection.append(item)
    verified = bool(primary and primary["verified"])
    answer = dict(status=result["code"], assignments=selection, verified=verified,
                  p1=primary["p1"] if verified else None, p2=primary["p2"] if verified else None,
                  resume=primary["resume"] if verified else None)
    if "rescue" in snapshot:
        q = snapshot["rescue"]
        answer["rescue"] = dict(status=q["status"], selected=q["selected"], errors=q.get("errors", []),
                                shortage=q["shortage"])
    return answer


def compare_weights(data, profiles):
    """Paired sensitivity check on one short-trial input. Does not infer a winning profile."""
    if not isinstance(profiles, dict) or not profiles or "default" in profiles:
        raise ValueError("请提供对照权重组，default 保留给原有评分")
    policies = {name: checked(raw) for name, raw in profiles.items()}
    source = deepcopy(data)
    source["plan"].pop("experience_weights", None)
    baseline = _evaluate(source)
    reports = {"default": baseline}
    for name, weights in policies.items():
        source["plan"]["experience_weights"] = weights
        report = _evaluate(source)
        report["weights"] = weights
        if baseline["verified"] and report["verified"]:
            keys = ("order", "step", "trade", "worker")
            old, new = ({tuple(a[k] for k in keys) for a in row["assignments"]}
                        for row in (baseline, report))
            report.update(added_assignments=sorted(map(list, new - old)),
                          removed_assignments=sorted(map(list, old - new)))
        reports[name] = report
    return dict(calibrated=False, scope=SCOPE,
                note="同一输入的权重敏感性对照，未使用现场采纳结果，不推断最佳权重。",
                profiles=reports)
