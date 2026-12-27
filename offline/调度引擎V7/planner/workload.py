"""Versioned workload comparison for joint dispatch and independent replay."""
from collections import defaultdict

from .inputs import ranges


def _intervals(person, field):
    if field not in person:
        return () if field in ("busy", "unavailable", "overtime") else None
    return tuple(map(tuple, ranges(person[field])))


def _tables(person, field):
    return tuple(sorted((name, tuple(map(tuple, ranges(slots))))
                        for name, slots in person.get(field, {}).items()))


def load_groups(case):
    """V1 retains old scores. V2 groups only demonstrably comparable people."""
    version = case.get("balance_version", 1)
    if type(version) is not int or version not in (1, 2):
        raise ValueError("balance_version 只支持旧版 1 或同类人员均衡 2")
    if version == 1:
        return None
    from .calendar_policy import apply_calendars
    case = apply_calendars(case)
    events = defaultdict(list)
    for e in case.get("events", []):
        events[e["worker"]].append((e["begin"], e["finish"], e.get("kind", "work")))
    grouped = defaultdict(list)
    for w in case["workers"]:
        if w.get("reserve") or w.get("simulated") or not w.get("trades"):
            continue
        # 没有现场确认的“相近”阈值时，仅将工种、等级、有效资格和日历等价者放在一起。
        key = (w.get("company"), w.get("main"), tuple(sorted(w["trades"].items())), w.get("shift"),
               tuple(sorted(w.get("shift_flex", {}).items())),
               tuple(_intervals(w, k) for k in ("normal", "overtime", "unavailable",
                                                "available", "busy", "rest_periods")),
               tuple(_tables(w, k) for k in ("shifts", "validity", "certificates")),
               tuple(sorted(events[w["id"]])))
        grouped[key].append(w["id"])
    cohorts = sorted(sorted(ids) for ids in grouped.values() if len(ids) > 1)
    weight = case.get("soft_weights", {}).get("balance", 1)
    if type(weight) is not int or weight < 0:
        raise ValueError("均衡权重须为非负整数")
    return dict(cohorts=cohorts, representative={w: group[0] for group in cohorts for w in group},
                enabled=weight > 0,
                minimize_people=case.get("objective") == "people")


def load_key(groups, worker, role, worked):
    """Compare load only inside the same cohort, after all business priorities."""
    wid = worker["id"]
    grade = worker["trades"][role]
    if groups is None:
        return worked[wid], -grade, wid
    if not groups["enabled"]:
        return -grade, wid
    prior = worked.get(wid, 0)
    # 人数目标下，已用人员优先。其余模式只在同类组内按已派分钟数择轻。
    return (groups["minimize_people"] and not prior, -grade,
            groups["representative"].get(wid, wid), prior, wid)


def load_report(groups, minutes, briefings):
    """Include zero-minute members. Do not count a multi-trade worker twice."""
    assigned = dict(minutes)
    for meeting in briefings:
        for wid in meeting["workers"]:
            assigned[wid] = assigned.get(wid, 0) + meeting["finish"] - meeting["begin"]
    details = []
    for group in groups["cohorts"]:
        loads = {wid: assigned.get(wid, 0) for wid in group}
        details.append(dict(minutes=loads, spread=max(loads.values()) - min(loads.values())))
    return dict(version=2, basis="同类人员本次施工及交底分钟，含零派工人员",
                groups=details, spread=sum(row["spread"] for row in details))
