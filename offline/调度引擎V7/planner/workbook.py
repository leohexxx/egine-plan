"""V7 短班和联合调度 Excel 入口。只读，不执行公式，不修改任何业务记录。"""

from __future__ import annotations

import json
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from .inputs import normalize, ranges

_SCHEMA = json.loads(Path(__file__).with_name("workbook_schema.json").read_text(encoding="utf-8"))
_CORE, _COLLECT = _SCHEMA["core"], _SCHEMA["collect"]
_DISPATCH = {key: spec or _CORE[key] for key, spec in json.loads(
    Path(__file__).with_name("dispatch_schema.json").read_text(encoding="utf-8")).items()}
_HELP = {"填报总览", "字段字典", "START.HERE"}
# 这些空值仍可通过委托单定位，留给 inspect_plan 做异常隔离与本次补值。
_DEFER = {
    "委托清单": {"标准项目号", "优先级"},
    "维标工序": {"开始节点", "结束节点", "工时（分）"},
    "工种定员": {"人数"},
    "前置搭接": {"本单开始节点", "前置单号", "前置结束节点"},
    "联合委托": {"标准项目号", "优先级"},
    "联合工序": {"开始节点", "结束节点", "工时（分）"},
}
_OPTIONAL = {"人员名册": {"专门保驾"}, "工种定员": {"最低等级", "达标人数"},
             "联合人员": {"专门保驾", "指定班次"}, "联合工序": {"可中断", "可换人"},
             "人员日历": {"班次号"}}


def _value(sheet, field, value, where):
    label, kind, _ = field
    if isinstance(value, str):
        value = value.strip()
    if value is None or value == "":
        if label in _DEFER.get(sheet, ()) or label in _OPTIONAL.get(sheet, ()):
            return None
        raise ValueError(f"{where} 缺少{label}")
    if kind in ("整数", "正整数", "非负整数", "权重"):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if type(value) is not int:
            raise ValueError(f"{where} {label} 须为整数，请检查单位及单元格类型")
        low = {"正整数": 1, "整数": -2147483647}.get(kind, 0)
        high = 10000 if kind == "权重" else 2147483647
        if not low <= value <= high:
            raise ValueError(f"{where} {label} 须为 {low} 到 {high} 的整数")
        return value
    if kind == "编号" and type(value) is int and 0 <= value < 10**15:
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"{where} {label} 请使用文本，长编号或前导零须保留原文")
    if "|" in kind and value not in kind.split("|"):
        raise ValueError(f"{where} {label} 请选择 {kind.replace('|', '、')}")
    return value


def _lines(ws, fields, *, collect=False):
    """按实际单元格扫描，避免仅按表格对象范围或不准确的工作表尺寸漏读。"""
    ws.reset_dimensions()
    title = ws.title
    width = len(fields) + 1
    header_ok = False
    for number, cells in enumerate(ws.iter_rows(min_row=7), 7):
        values = [cell.value for cell in cells]
        if number == 7:
            if values[1:width] != [f[0] for f in fields] or any(v is not None for v in values[width:]):
                raise ValueError(f"{title} 第 7 行表头与模板不一致，请检查列名、顺序及多余列")
            header_ok = True
            continue
        if all(v is None or v == "" for v in values):
            continue
        where = f"{title} 第 {number} 行"
        if collect:
            raise ValueError(f"{where} 含只采集资料，短班求解尚未接入，不能忽略。请保留原件并确认测算边界")
        if number > 5007:
            raise ValueError(f"{where} 超出单页 5000 行的总览校验范围")
        for i, cell in enumerate(cells):
            if cell.value is None:
                continue
            pos = f"{title}!{get_column_letter(i + 1)}{number}"
            if i == 0 or i >= width:
                raise ValueError(f"{pos} 在模板列范围外")
            if cell.data_type in {"f", "e"}:
                raise ValueError(f"{pos} 含公式或错误值，请核实后只粘贴值")
        values += [None] * (width - len(values))
        yield where, tuple(_value(title, f, values[i], f"{title}!{get_column_letter(i+1)}{number}")
                           for i, f in enumerate(fields, 1))
    if not header_ok:
        raise ValueError(f"{title} 缺少第 7 行表头")


def _availability(spans, exclusions, window):
    """全窗或指定班段减去请假、占用等时段。半开区间，重叠只扣一次。"""
    blocked = ranges(exclusions)
    result = []
    for start, end in ranges(spans or [[0, window]]):
        for a, b in blocked:
            if a >= end:
                break
            if a > start:
                result.append([start, a])
            start = max(start, b)
            if start >= end:
                break
        if start < end:
            result.append([start, end])
    return result


def _relate(rows):
    """共享的主外键检查。缺少的工时、定员或前置不补默认值，不裁剪业务范围。"""
    orders, steps, workers = {}, {}, {}
    seen = {}

    def unique(key, where):
        if key in seen:
            raise ValueError(f"{where} 与 {seen[key]} 重复")
        seen[key] = where

    def ref(index, key, label, where):
        if key not in index:
            raise ValueError(f"{where} 无法关联{label} {key}")
        return index[key]

    for loc, (oid, std, name, priority) in rows["委托清单"]:
        unique(("order", oid), loc)
        orders[oid] = dict(id=oid, standard=std, priority=priority, steps=[])
        if name is not None:
            orders[oid]["name"] = name
    for loc, (oid, sid, name, start, end, minutes, kind) in rows["维标工序"]:
        unique(("step", oid, sid), loc)
        step = dict(id=sid, start=start, end=end, minutes=minutes, crew={})
        if name is not None:
            step["name"] = name
        if kind == "无人等待":
            step["kind"] = "wait"
        ref(orders, oid, "委托单", loc)["steps"].append(step)
        steps[oid, sid] = step
    for loc, (oid, sid, trade, count, grade, slots) in rows["工种定员"]:
        unique(("crew", oid, sid, trade), loc)
        step = ref(steps, (oid, sid), "工序", loc)
        step["crew"][trade] = count
        if grade is not None or slots is not None:
            step.setdefault("grades", {})[trade] = [grade, slots]
    for loc, (oid, at, source, node) in rows["前置搭接"]:
        unique(("link", oid, at, source, node), loc)
        order = ref(orders, oid, "本单", loc)
        order.setdefault("requires", []).append(dict(at=at, order=source, node=node))
    mutex = []
    for loc, (a, b) in rows["施工互斥"]:
        unique(("mutex", frozenset((a, b))), loc)
        ref(orders, a, "委托单甲", loc)
        ref(orders, b, "委托单乙", loc)
        if a == b:
            raise ValueError(f"{loc} 同一委托单不可与自身互斥")
        mutex.append([a, b])
    for loc, (wid, main, reserve) in rows["人员名册"]:
        unique(("worker", wid), loc)
        workers[wid] = dict(id=wid, main=main, trades={})
        if reserve == "是":
            workers[wid]["reserve"] = True
    for loc, (wid, trade, grade) in rows["持证工种"]:
        unique(("trade", wid, trade), loc)
        ref(workers, wid, "人员号", loc)["trades"][trade] = grade
    for loc, (wid, standard) in rows["个人履历"]:
        unique(("history", wid, standard), loc)
        ref(workers, wid, "人员号", loc).setdefault("history", []).append(standard)
    return orders, steps, workers, mutex


def _assemble(rows):
    if len(rows["排程参数"]) != 1:
        raise ValueError("排程参数必须且只能填写一行，请从 B8 开始填写")
    _, (plan, tick, window, delivery, restart, tolerance, secondary, unfamiliar) = rows["排程参数"][0]
    if not rows["委托清单"] or not rows["人员名册"]:
        raise ValueError("委托清单和人员名册均须至少一条记录")
    orders, _, workers, mutex = _relate(rows)
    blocked = {wid: [] for wid in workers}
    available = {wid: [] for wid in workers}
    for loc, (wid, start, end, kind) in rows["可用时段"]:
        if start >= end:
            raise ValueError(f"{loc} 结束时间必须晚于开始时间")
        if wid not in workers:
            raise ValueError(f"{loc} 无法关联人员号 {wid}")
        spans = available[wid] if kind == "可用" else blocked[wid]
        spans.append([start, end])
    for wid, worker in workers.items():
        worker["available"] = _availability(available[wid], blocked[wid], window)
        worker.setdefault("history", [])
    data = dict(plan=plan, tick=tick, window=window, delivery=delivery, restart=restart,
                tolerance=tolerance, weights=dict(secondary=secondary, unfamiliar=unfamiliar),
                orders=list(orders.values()), workers=list(workers.values()), mutex=mutex)
    return normalize(data)


def _read_tabs(path, core, collect):
    try:
        book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError) as exc:
        raise ValueError("文件不是有效的 V7 Excel 底表，请使用未加密的 .xlsx 文件") from exc
    try:
        known = set(core) | set(collect) | _HELP
        unknown = set(book.sheetnames) - known
        if unknown:
            raise ValueError("存在未接入工作表，不能忽略 " + "、".join(sorted(unknown)))
        missing = set(core) - set(book.sheetnames)
        if missing:
            raise ValueError("缺少核心工作表 " + "、".join(sorted(missing)))
        for name, (_, _, fields) in collect.items():
            if name in book.sheetnames:
                list(_lines(book[name], fields, collect=True))
        return {name: list(_lines(book[name], fields)) for name, (_, _, fields) in core.items()}
    finally:
        book.close()


def read_workbook(path) -> dict:
    """将短班工作簿转成 V7 原始输入。求解前仍须调用 inspect_plan 核对业务完整性。"""
    return _assemble(_read_tabs(path, _CORE, _COLLECT))


def _joint_workers(rows, workers):
    calendars = {"正常班": "normal", "允许加班": "overtime", "不可用": "unavailable",
                 "可用限制": "available", "已有工作": "busy", "有效休息": "rest_periods"}
    for loc, (wid, company, main, reserve, shift) in rows["联合人员"]:
        workers[wid].update(company=company, reserve=reserve == "是")
        if shift:
            workers[wid]["shift"] = shift
    for loc, (wid, kind, start, end, shift) in rows["人员日历"]:
        if wid not in workers or start >= end:
            raise ValueError(f"{loc} 人员号未登记或结束不晚于开始")
        worker = workers[wid]
        if shift:
            if kind != "正常班":
                raise ValueError(f"{loc} 只有正常班可以填写班次号")
            worker.setdefault("shifts", {}).setdefault(shift, []).append([start, end])
        else:
            worker.setdefault(calendars[kind], []).append([start, end])
    for wid, person in workers.items():
        if ("normal" in person) == ("shifts" in person):
            raise ValueError(f"人员日历 {wid} 必须有正常班，不能混用带班次号和无班次号的正常班")
        if "shift" in person and person["shift"] not in person.get("shifts", {}):
            raise ValueError(f"人员日历 {wid} 指定班次未定义")
    kinds = {"施工": "work", "交底": "briefing", "待命": "wait", "已有工作": "busy"}
    events = []
    for loc, (wid, kind, a, b, oid, plant, unit, equipment, night) in rows["在先任务"]:
        if wid not in workers or a >= b:
            raise ValueError(f"{loc} 人员号未登记或结束不晚于开始")
        events.append(dict(worker=wid, kind=kinds[kind], begin=a, finish=b, order=oid,
                           plant=plant, unit=unit, equipment=equipment, allow_night=night == "是"))
    return events


def read_dispatch_workbook(path) -> dict:
    """将联合底表转成 dispatch 所需的全局分钟输入。绝不把短班表静默当联合表导入。"""
    rows = _read_tabs(path, _DISPATCH, {})
    if len(rows["联合参数"]) != 1:
        raise ValueError("联合参数必须且只能填写一行")
    _, (tick, minimum, limit, rest, rolling, same, unit_move, cross, handover) = rows["联合参数"][0]
    if limit >= 1440 or rolling > 1440:
        raise ValueError("联合参数连续上限须小于 1440 分钟，滚动上限不得超过 1440 分钟")
    night = [list(span) for _, span in rows["夜间定义"]]
    if not night or any(not 0 <= a < b <= 1440 for a, b in night):
        raise ValueError("夜间定义须有至少一行日内分钟区间，跨午夜请拆开")
    rules = dict(max_work=limit, rest=rest, rolling=rolling, transfer=[same, unit_move, cross],
                 handover=handover, night=night)
    plans = {}
    for loc, (pid, unit, plant, start, delivery, restart, window, allowed) in rows["停机计划"]:
        if pid in plans or window <= delivery + restart:
            raise ValueError(f"{loc} 计划号重复或已无检修窗口")
        plans[pid] = dict(plan=pid, unit=unit, plant=plant, begin=start, delivery=delivery,
                          restart=restart, window=window, allow_night=allowed == "是", orders=[])
    for loc, (pid, a, b) in rows["计划加班"]:
        if pid not in plans or a >= b:
            raise ValueError(f"{loc} 计划号未登记或结束不晚于开始")
        plans[pid].setdefault("overtime", []).append([a, b])
    if not plans or not rows["联合人员"] or not rows["联合委托"]:
        raise ValueError("停机计划、联合人员、联合委托均须有记录")
    rows["委托清单"] = [(loc, (r[0], r[2], None, r[3])) for loc, r in rows["联合委托"]]
    rows["维标工序"] = [(loc, (r[0], r[1], None, *r[2:6])) for loc, r in rows["联合工序"]]
    rows["人员名册"] = [(loc, (r[0], r[2], r[3])) for loc, r in rows["联合人员"]]
    orders, steps, workers, mutual = _relate(rows)
    ownership, groups = {}, {}
    for loc, (oid, pid, _, _, company, team, equipment, briefing) in rows["联合委托"]:
        if pid not in plans:
            raise ValueError(f"{loc} 找不到计划 {pid}")
        if briefing and groups.setdefault((pid, team), briefing) != briefing:
            raise ValueError(f"{loc} 同计划同班组的交底时长冲突")
        orders[oid].update(company=company, team=team, equipment=equipment, briefing=briefing)
        plans[pid]["orders"].append(orders[oid])
        ownership[oid] = pid
    if any(not plan["orders"] for plan in plans.values()):
        raise ValueError("停机计划存在尚未开具委托单的计划号，不能据此判断可完成")
    for loc, (oid, sid, _, _, _, kind, split, change) in rows["联合工序"]:
        if kind == "无人等待" and "是" in (split, change):
            raise ValueError(f"{loc} 无人等待不能中断或换人")
        for key, flag in (("split", split), ("change", change)):
            if flag:
                steps[oid, sid][key] = flag == "是"
    for loc, (oid, _, other, _) in rows["前置搭接"]:
        if other in ownership and ownership[oid] != ownership[other]:
            raise ValueError(f"{loc} 暂不支持跨计划搭接")
    for a, b in mutual:
        if ownership[a] != ownership[b]:
            raise ValueError(f"施工互斥 {a} 与 {b} 暂不支持跨计划引用")
        plans[ownership[a]].setdefault("mutex", []).append([a, b])
    events = _joint_workers(rows, workers)
    return dict(tick=tick, min_segment=minimum, rules=rules, workers=list(workers.values()),
                plans=list(plans.values()), events=events)


def _preview():
    import argparse
    from .intake import inspect_plan

    parser = argparse.ArgumentParser(description="只读检查 V7 底表")
    parser.add_argument("path")
    parser.add_argument("--dispatch", action="store_true", help="检查联合底表并对比单位自平衡与公司统筹")
    args = parser.parse_args()
    try:
        if args.dispatch:
            from .dispatch import dispatch
            case = read_dispatch_workbook(args.path)
            for scope in ("unit", "company"):
                outcome = dispatch(case, scope=scope)
                summary = {k: outcome[k] for k in ("status", "verified", "message", "errors",
                           "defects", "selected", "deferred", "resume", "people", "borrowed") if k in outcome}
                print(json.dumps(dict(scope=scope, **summary), ensure_ascii=False, indent=2))
            return
        plan = read_workbook(args.path)
        result = inspect_plan(plan)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    result.pop("data")
    print(json.dumps(dict(plan=plan["plan"], workers=len(plan["workers"]),
                          orders=len(plan["orders"]), **result), ensure_ascii=False, indent=2))
    if result["errors"] or result["missing_required"]:
        raise SystemExit(1)


if __name__ == "__main__":
    _preview()
