"""独立复核 T01 单次停机、不可拆分工序的排程结果。所有时段均为左闭右开。"""
from collections import defaultdict


def _check_crew(label, step, crew, begin, finish, workers, occupied, errors):
    demand = {} if step.get("kind") == "wait" else step["crew"]
    if not isinstance(crew, dict):
        errors.append(f"{label} 缺少有效的分工名单")
        return
    if crew.keys() != demand.keys():
        errors.append(f"{label} 工种与维标不符，应为 {list(demand)}")
    seen = set()
    for trade, ids in crew.items():
        if not isinstance(ids, list) or len(ids) != demand.get(trade, 0):
            errors.append(f"{label} {trade} 人数与维标不符")
            continue
        levels = []
        for wid in ids:
            if not isinstance(wid, str) or wid not in workers:
                errors.append(f"{label} 人员 {wid} 不在人员库")
                continue
            if wid in seen:
                errors.append(f"{label} 人员 {wid} 重复占岗")
                continue
            seen.add(wid)
            worker = workers[wid]
            if worker.get("reserve"):
                errors.append(f"{label} 不能安排专门保驾人员 {wid}")
            until = begin
            for a,b in sorted(worker.get("validity", {}).get(trade, [[begin,finish]])):
                if a <= until < b:
                    until = b
            if until < finish:
                errors.append(f"{label} 人员 {wid} 的 {trade} 资格时段不足")
            if trade not in worker["trades"]:
                errors.append(f"{label} 人员 {wid} 无 {trade} 资格")
            else:
                levels.append(worker["trades"][trade])
            covered = begin
            # Raw rosters and normalized solver inputs must pass the same independent audit.
            # Window boundaries are checked separately. Absence wins over permission.
            for a, b in sorted(worker.get("available", [(begin, finish)])):
                if a <= covered < b:
                    covered = b
            blocked = any(begin < b and a < finish for key in ("busy", "unavailable")
                          for a, b in worker.get(key, []))
            if covered < finish or blocked:
                errors.append(f"{label} 超出人员 {wid} 的可用时段")
            occupied[wid].append((begin, finish, label))
        if trade in step.get("grades", {}):
            level, count = step["grades"][trade]
            if sum(value >= level for value in levels) < count:
                errors.append(f"{label} {trade} 等级不满足，至少 {count} 人达到 {level} 级")


def check_schedule(data: dict, rows: list[dict], *, required=None) -> list[str]:
    """按预检后的工单和实际输出重算约束。返回空列表仅代表本模型的可行性。"""
    orders = {order["id"]: order for order in data["orders"]}
    workers = {worker["id"]: worker for worker in data["workers"]}
    steps = {(oid, step["id"]): step for oid, order in orders.items()
             for step in order["steps"]}
    required = set(required or ()) | {oid for oid, order in orders.items() if order["priority"] == "P0"}
    errors = []
    occupied = defaultdict(list)
    by_order = defaultdict(list)
    node_finish = {}
    present = set()
    selected = set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            errors.append(f"第 {i} 行排程格式错误")
            continue
        key = row.get("order"), row.get("step")
        if not all(isinstance(x, str) for x in key) or key not in steps:
            errors.append(f"第 {i} 行委托单或工序不存在 {key}")
            continue
        oid, sid = key
        label = f"{oid}/{sid}"
        if key in present:
            errors.append(f"{label} 工序重复")
            continue
        present.add(key)
        selected.add(oid)
        step = steps[key]
        begin, finish = row.get("begin"), row.get("finish")
        if type(begin) is not int or type(finish) is not int or finish <= begin:
            errors.append(f"{label} 起止分钟无效")
            continue
        if begin < data["delivery"] or finish > data["window"] - data["restart"]:
            errors.append(f"{label} 超出可检修窗口")
        if begin % data["tick"] or finish - begin != step["minutes"]:
            errors.append(f"{label} 开始时间粒度或持续时长不符")
        _check_crew(label, step, row.get("crew"), begin, finish, workers, occupied, errors)
        by_order[oid].append((begin, finish, sid))
        # 汇合只取最晚完工时刻。工序的完整性另按单号和工序号核对。
        node = oid, step["end"]
        node_finish[node] = max(node_finish.get(node, finish), finish)
        node_finish[oid,"final"] = max(node_finish.get((oid,"final"),finish),finish)

    for oid in sorted(set(required) - selected):
        errors.append(f"{oid} 必做委托单未排")
    for oid in sorted(selected):
        order = orders[oid]
        for step in order["steps"]:
            if (oid, step["id"]) not in present:
                errors.append(f"{oid}/{step['id']} 已选单缺少工序")
        for dep in order.get("requires", []):
            if (dep["order"], dep["node"]) not in node_finish:
                errors.append(f"{oid} 缺少前置 {dep['order']} 节点 {dep['node']}")
        for begin, _, sid in by_order[oid]:
            start = steps[oid, sid]["start"]
            preds = [(oid, start)] + [(d["order"], d["node"])
                                      for d in order.get("requires", []) if d["at"] == start]
            for pred in preds:
                if pred in node_finish and begin < node_finish[pred]:
                    errors.append(f"{oid}/{sid} 开始时前置 {pred[0]} 节点 {pred[1]} 尚未完成")

    for wid, seq in occupied.items():
        seq.sort()
        for previous, current in zip(seq, seq[1:]):
            if previous[1] > current[0]:
                errors.append(f"人员 {wid} 在 {previous[2]} 与 {current[2]} 重复占用")
    for a, b in data.get("mutex", []):
        for left, right, sid in by_order[a]:
            for start, end, other in by_order[b]:
                if left < end and start < right:
                    errors.append(f"{a}/{sid} 与 {b}/{other} 违反施工互斥")
    return errors
