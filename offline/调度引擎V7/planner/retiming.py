"""在原联合分钟轴上复核改期。只调整计划窗口，不随计划移动工人日历和既有占用。"""
from copy import deepcopy
from datetime import timedelta

from .forecast import _day, _index


def _align(data, rows, case, experience):
    from .protection import _executing, _fixed

    if _executing(case):
        raise ValueError("已进入执行阶段，保留现场实绩，改期只列待核事项")
    sources = _index(data["plans"], "plan")
    named = _index(case["plans"], "plan")
    origin = _day(case["origin_date"]) if "origin_date" in case else None
    moved = []
    for pid, row in rows.items():
        source = sources[pid]
        if not row["dispatch_ready"]:
            raise ValueError(f"{pid} 窗口、撤销或承接状态需先核实，不可省略原计划重排")
        if pid not in named:
            raise ValueError(f"{pid} 缺少对应的实名计划")
        plan = named[pid]
        if plan["unit"] != row["unit"]:
            raise ValueError(f"{pid} 机组不一致")
        orders = _index(plan["orders"])
        if set(orders) != {o["id"] for o in row["orders"]}:
            raise ValueError(f"{pid} 最新实单与实名排程清单不一致，不能自行增减项目")
        for order in row["orders"]:
            oid = order["id"]
            if any(order.get(k) is not None and order[k] != orders[oid].get(k)
                   for k in ("priority", "standard", "version", "equipment")):
                raise ValueError(f"{oid} 优先级、维标版本或设备与实单不一致")
        # begin 是相对联合零点的绝对分钟。不能把其他计划或班次挪到新的零点。
        date = _day(plan.get("date", source["date"]))
        anchor = date - timedelta(days=plan["begin"] // 1440)
        if origin is not None and anchor != origin:
            raise ValueError(f"{pid} 日期和联合分钟轴零点不一致")
        origin = anchor
        begin = (_day(row["date"]) - origin).days * 1440 + row["start_minute"]
        if begin < 0:
            raise ValueError(f"{pid} 提前至联合时钟零点之前，需补齐工时历史")
        if (begin, row["window"]) != (plan["begin"], plan["window"]):
            if _fixed(plan) or source.get("limits", {}).get("locked"):
                raise ValueError(f"{pid} 窗口锁定，须先由管理组核实")
            if (date < _day(data["as_of"]) or _day(row["date"]) < _day(data["as_of"])
                    or min(begin, plan["begin"]) < case.get("now", 0)
                    or any(experience[o]["workers"] or experience[o]["day_ends"]
                           or experience[o]["project_end"] for o in orders)):
                raise ValueError(f"{pid} 涉及已发生时段或开工记录，禁止回改")
            offset = begin - plan["begin"]
            if "offset_range" in plan and not plan["offset_range"][0] <= offset <= plan["offset_range"][1]:
                raise ValueError(f"{pid} 改期超出许可移动范围")
            if "max_extend" in plan and row["window"] - plan["window"] > plan["max_extend"]:
                raise ValueError(f"{pid} 延长超出许可范围")
            moved.append(dict(plan=pid, previous=[plan["begin"], plan["begin"] + plan["window"]],
                              proposed=[begin, begin + row["window"]], orders=sorted(orders)))
        plan.update(date=row["date"], begin=begin, window=row["window"],
                    deferral_checks=deepcopy(row["deferral_checks"]))
    return moved


def review_dates(data, rows, experience):
    """缺工序、人员、班次或相同版本的关联数据时，不宣称改期无冲突。"""
    if "dispatch_case" not in data:
        return dict(status="needs_input", verified=False, read_only=True,
                    reason="仅核对计划和实单。请附 dispatch_case 复核实名班次、占用与冲突。")
    from .coordination import _approved
    from .dispatch import dispatch

    try:
        trial = deepcopy(data["dispatch_case"])
        if "external" in trial:
            from .external import normalize_external
            trial = normalize_external(trial)
        moved = _align(data, rows, trial, experience)
        result = dispatch(trial)
        ok = _approved(trial, result)
        complete = ok and not result.get("deferred") and result.get("constraints_verified",True)
        reason = ("所附实单全部通过新时段复核，预测余量不计入实名班表" if complete
                  else "存在未排入的实单，需管理组核实" if ok
                  else "新时段未取得合格方案，需核实班次、资格、已知占用与锁定")
        if ok and not result.get("constraints_verified",True):
            reason="施工设备或外部条件待核实，保留实名测算。"
        return dict(status="verified" if complete else "review", verified=complete,
                    read_only=True, moved=moved, reason=reason, result=result)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        return dict(status="review", verified=False, read_only=True, reason=f"实名复核待确认：{exc}")
