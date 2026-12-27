"""Resolve unit calendars without changing input records.

Time intervals use the caller's existing clock (absolute in joint planning,
relative to the stop in short-shift planning). No clock or shift is inferred.
"""
from copy import deepcopy


def _calendar(record, label):
    from .timeline import _calendars
    if ("normal" in record) == ("shifts" in record):
        raise ValueError(f"{label} 必须给出正常班或班次模板，两者择一")
    # Validate even unused templates, fixed shifts and their adjustment range.
    for _ in _calendars(record):
        pass


def _worker(raw, templates, support_available):
    if not isinstance(raw, dict):
        raise ValueError("人员日历记录无效")
    w = deepcopy(raw)
    unit = w.get("company")
    if unit is not None and (not isinstance(unit, str) or not unit.strip()):
        raise ValueError("检修单位须为有效名称")
    template = templates.get(unit)
    wid = w.get("id", "")
    if "normal" not in w and "shifts" not in w:
        if template:
            basis = "normal" if "normal" in template else "shifts"
            w[basis] = deepcopy(template[basis])
            w["calendar_origin"] = "company"
            # 指定固定班次者不自动套用组织层平移，仍可由个人显式授权。
            if not w.get("shift") and "shift_flex" in template:
                w.setdefault("shift_flex", deepcopy(template["shift_flex"]))
        elif w.get("simulated") and support_available is not None:
            w["normal"] = deepcopy(support_available)
            w["calendar_origin"] = "simulation"
        else:
            raise ValueError(f"{wid} 缺少个人正常班或可匹配的检修单位模板")
    w.setdefault("calendar_origin", "worker")
    # 只有明确授权才可超过正常班。个人许可与单位上限取交集。
    if template and "overtime" in template:
        if "overtime" in w:
            w["overtime"] = _intersection(w["overtime"], template["overtime"])
        else:
            w["overtime"] = deepcopy(template["overtime"])
    w.setdefault("overtime", [])
    _calendar(w, wid)
    return w


def _intersection(a, b):
    from .inputs import ranges
    left, right = ranges(a), ranges(b)
    return [[max(x, u), min(y, v)] for x, y in left for u, v in right
            if max(x, u) < min(y, v)]


def authorized_overtime(*records):
    """Explicit grants on the same activity can narrow, never enlarge one another."""
    from .inputs import ranges
    grants = [row["overtime"] for row in records if "overtime" in row]
    if not grants:
        return []
    merged = ranges(grants[0])
    for grant in grants[1:]:
        merged = _intersection(merged, grant)
    return merged


def apply_calendars(data):
    """Expand explicit company_calendars or strict_overtime on a detached copy.

    Under strict authorization, missing overtime on either side is an empty
    grant. Legacy net-calendar imports without these keys retain their contract.
    """
    if not isinstance(data, dict):
        raise ValueError("日历输入须为对象")
    strict = data.get("strict_overtime", "company_calendars" in data)
    if type(strict) is not bool:
        raise ValueError("strict_overtime 须为布尔值")
    if not strict:
        if "company_calendars" in data:
            raise ValueError("启用单位日历时不能关闭加班授权复核")
        return data
    if isinstance(data.get("plan"), dict):
        nested = dict(data["plan"])
        for key in ("company_calendars", "strict_overtime"):
            if key in data:
                if key in nested and nested[key] != data[key]:
                    raise ValueError(f"计划内外 {key} 不一致")
                nested[key] = data[key]
        return dict(data, plan=apply_calendars(nested))

    from .timeline import _check_rules
    _check_rules(data.get("rules"))
    templates = data.get("company_calendars", {})
    if not isinstance(templates, dict):
        raise ValueError("company_calendars 须按检修单位提供日历对象")
    for unit, template in templates.items():
        if (not isinstance(unit, str) or not unit.strip() or not isinstance(template, dict)
                or template.keys() - {"normal", "shifts", "shift_flex", "overtime"}):
            raise ValueError("检修单位模板只支持 normal、shifts、shift_flex 和 overtime")
        _calendar(template, unit)
    if not isinstance(data.get("workers"), list):
        raise ValueError("需提供人员列表 workers")
    out = dict(data, strict_overtime=True)
    for key in ("workers", "support_pool"):
        if key in data:
            if not isinstance(data[key], list):
                raise ValueError(f"{key} 须为人员列表")
            support = data["gap_options"].get("support_available") if isinstance(data.get("gap_options"), dict) else None
            out[key] = [_worker(w, templates, support) for w in data[key]]
    for key in ("plans", "events"):
        if key in data:
            if not isinstance(data[key], list) or not all(isinstance(r, dict) for r in data[key]):
                raise ValueError(f"{key} 须为记录列表")
            out[key] = [dict(row, overtime=authorized_overtime(row)) for row in data[key]]
    if "orders" in data and "window" in data:
        out["overtime"] = authorized_overtime(data)
    return out


def short_available(plan, worker, available):
    """Prune minutes outside every authorized calendar before short-shift search."""
    if not plan.get("strict_overtime"):
        return available
    from .timeline import _calendars
    possible = _intersection(worker["overtime"], plan["overtime"])
    for _, normal, _, offset in _calendars(worker):
        possible.extend([a + offset, b + offset] for a, b in normal)
    return _intersection(available, possible)
