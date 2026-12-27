"""T04 单日排程完成后，在不改变工期和人员的前提下比较停机日期。"""

from datetime import date, timedelta


def _date(value, label):
    if isinstance(value, str) and len(value) == 10:
        try:
            day = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            if day.isoformat() == value:
                return day
    raise ValueError(f"{label}须为有效日期，格式为 YYYY-MM-DD")


def _dates(values, label):
    if not isinstance(values, list):
        raise ValueError(f"{label}须为日期列表")
    return {_date(value, label) for value in values}


def _integer(value, maximum, label):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"{label}须为 0 至 {maximum} 之间的整数")
    return value


def choose(c):
    """休息日仅加罚分。分数相同时优先少移动，再优先顺延。"""
    if not isinstance(c, dict):
        raise ValueError("日历设置须为对象")
    original = c.get("date", "")
    before = _integer(c.get("before", 0), 30, "可提前天数")
    after = _integer(c.get("after", 0), 30, "可推迟天数")
    enabled = c.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError("休息日偏好开关须为布尔值")
    weight = _integer(c.get("weight", 3), 100, "休息日罚分")
    rest = _dates(c.get("rest", []), "额外休息日")
    work = _dates(c.get("work", []), "调休工作日")
    conflicts = rest & work
    if conflicts:
        raise ValueError(f"{min(conflicts)} 不能同时设为休息日和工作日")

    if original == "":
        return dict(original="", selected="", shift=0, original_rest=None,
                    selected_rest=None, penalty=0, score=0, candidates=[],
                    message="未填写停机日期，未评估休息日偏好。")

    start = _date(original, "停机日期")
    candidates = []
    for shift in range(-before, after + 1):
        try:
            day = start + timedelta(days=shift)
        except OverflowError as error:
            raise ValueError("可调窗口超出有效日期范围") from error
        is_rest = day in rest or (day.weekday() >= 5 and day not in work)
        penalty = weight if enabled and is_rest else 0
        candidates.append(dict(date=day.isoformat(), shift=shift, rest=is_rest,
                               penalty=penalty, score=abs(shift) + penalty))

    original_rest = candidates[before]["rest"]
    candidates.sort(key=lambda x: (x["score"], abs(x["shift"]), -x["shift"]))
    best = candidates[0]
    shift = best["shift"]
    if shift:
        direction = "提前" if shift < 0 else "顺延"
        message = f"建议{direction} {abs(shift)} 天至 {best['date']}，避开休息日。"
    elif not enabled or not weight:
        message = "未计休息日罚分，保留原停机日期。"
    elif not original_rest:
        message = "原停机日为工作日，保留原日期。"
    elif len(candidates) == 1:
        message = "停机日期固定，保留原休息日安排。"
    elif all(x["rest"] for x in candidates):
        message = "可调窗口内均为休息日，保留原日期。"
    else:
        message = "调日代价不低于休息日罚分，保留原日期。"
    return dict(original=original, selected=best["date"], shift=shift,
                original_rest=original_rest, selected_rest=best["rest"],
                penalty=best["penalty"], score=best["score"],
                candidates=candidates, message=message)
