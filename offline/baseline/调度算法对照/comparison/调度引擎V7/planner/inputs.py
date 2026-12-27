"""Input boundary shared by both algorithms. Never alter a source record."""
from .calendar_policy import apply_calendars, short_available


def ranges(intervals):
    if not isinstance(intervals, list) or not all(
            isinstance(p, (tuple, list)) and len(p) == 2
            and all(type(t) is int for t in p) and p[0] < p[1] for p in intervals):
        raise ValueError("人员时段须为整数分钟起止对，结束晚于开始")
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(b, merged[-1][1])
        else:
            merged.append([a, b])
    return merged


def net_available(person, gross):
    """Deduct existing work and other absences once, independently of plan grants."""
    remaining = gross
    for a, b in ranges(person.get("unavailable", []) + person.get("busy", [])):
        remaining = [part for x, y in remaining
                     for part in ([x, min(a, y)], [max(b, x), y]) if part[0] < part[1]]
    return remaining


def normalize(data):
    data = apply_calendars(data)
    data = {"tolerance": 0, **data}
    for field in ("delivery", "restart", "tick", "window", "tolerance"):
        if type(data.get(field)) is not int or data[field] < int(field in ("tick", "window")):
            raise ValueError(f"{field} 需为合法整数分钟")
    if data["delivery"] + data["restart"] > data["window"]:
        raise ValueError("交付、试车预留已超过停机窗口")
    weights = data.get("weights", {})
    if (not isinstance(weights, dict) or set(weights) - {"secondary", "unfamiliar", "team"}
            or not all(type(x) is int and 0 <= x <= 10000 for x in weights.values())):
        raise ValueError("样例罚分须为 0 到 10000 的整数单位。小数请按同一倍率换算")
    people = []
    ids = set()
    if not isinstance(data.get("workers"), list):
        raise ValueError("需提供人员列表 workers")
    for w in data["workers"]:
        if not isinstance(w, dict) or not isinstance(w.get("id"), str) or not w["id"].strip():
            raise ValueError("人员缺少唯一编号")
        key = w["id"]
        if key in ids:
            raise ValueError(f"人员重复 {key}")
        ids.add(key)
        if (not isinstance(w.get("trades"), dict) or
                any(not isinstance(k, str) or not k.strip() or type(v) is not int or v < 0
                    for k, v in w["trades"].items())):
            raise ValueError(f"{key} 工种资格格式错误")
        if type(w.get("reserve", False)) is not bool:
            raise ValueError(f"{key} 保驾标识须为布尔值")
        person = {**w, "available": ranges(w.get("available", [[0, data["window"]]]))}
        person["available"] = short_available(data, person, person["available"])
        person["available"] = net_available(w, person["available"])
        if "validity" in w:
            person["validity"] = {k:ranges(v) for k,v in w["validity"].items()}
        people.append(person)
    oid = {o["id"] for o in data["orders"]}
    for pair in data.get("mutex", []):
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2 or
                not all(isinstance(k, str) and k in oid for k in pair) or pair[0] == pair[1]):
            raise ValueError(f"无效的施工互斥 {pair}")
    return {**data, "workers": people}
