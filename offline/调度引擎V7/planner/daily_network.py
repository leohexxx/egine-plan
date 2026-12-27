"""日修实名占用的先后关系。只在已说明的整单前置和明确的工序顺序上移动。"""
from collections import defaultdict
from graphlib import TopologicalSorter, CycleError


def network(events):
    """一个节点是一组同时工作的人员。依赖未明时禁止生成调动建议。"""
    groups = defaultdict(list)
    sequence = defaultdict(set)
    for job in events:
        if job.get("category") != "日修" or job.get("kind", "work") != "work":
            continue
        order, step = job.get("order"), job.get("daily_sequence", 0)
        if (not isinstance(order, str) or not order or type(step) is not int
                or ("daily_sequence" in job and step < 1)):
            raise ValueError("日修单号或工序序号缺失")
        groups[order, step].append(job)
        sequence[order].add(step)
    parents = {key: set() for key in groups}
    for oid, steps in sequence.items():
        ordered = sorted(steps)
        if len(steps) > 1:
            if ordered != list(range(1,len(steps)+1)):
                raise ValueError(f"{oid} 多段日修须提供从 1 开始的连续顺序")
            for a,b in zip(ordered,ordered[1:]):
                parents[oid,b].add((oid,a))
    for key,jobs in groups.items():
        for event in jobs:
            dependencies = event.get("requires", [])
            if not isinstance(dependencies, list):
                raise ValueError("日修前置须为列表")
            for link in dependencies:
                if isinstance(link,dict) and set(link) != {"order"}:
                    raise ValueError("日修事件只接受明确的整单前置，请核实节点")
                pred = link.get("order") if isinstance(link,dict) else link
                if not isinstance(pred,str) or pred not in sequence:
                    raise ValueError(f"{key[0]} 前置日修不在占用清单中")
                parents[key].add((pred,max(sequence[pred])))
    graph = TopologicalSorter(parents)
    try:
        graph.prepare()
    except CycleError as exc:
        raise ValueError("日修有循环依赖") from exc
    order = []
    while graph.is_active():
        batch = graph.get_ready()
        order.extend(sorted(batch,key=lambda k: min(
            (e["latest_finish"] for e in groups[k] if type(e.get("latest_finish")) is int),
            default=float("inf"))))
        graph.done(*batch)
    return groups,parents,order


def check_daily(events):
    """独立按最终全表检查，涵盖未动后继、多人及在施人员保留的施工段。"""
    groups,parents,order=network(events)
    for key in order:
        for pred in parents[key]:
            if max(e["finish"] for e in groups[pred]) > min(e["begin"] for e in groups[key]):
                raise ValueError(f"日修 {key[0]} 早于前置 {pred[0]} 完成")
    return True
