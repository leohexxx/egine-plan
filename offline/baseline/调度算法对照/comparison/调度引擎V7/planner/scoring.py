"""Common comparison metrics. All engines return half-open, minute-based rows."""


def penalty(data, order, worker, trade):
    weights = data.get("weights", {})
    if "experience_weights" in data:
        from .experience import explain
        if worker.get("simulated"):
            # 显式空表阻止按班组反查真实人员的历史。
            worker = dict(worker, history={}, history_days={}, team_history={}, team_history_days={})
        return (explain(data, order, worker)["penalty"]
                + weights.get("secondary", 1) * (trade != worker.get("main", trade)))
    secondary = trade != worker.get("main", trade)
    if worker.get("simulated"):
        return weights.get("unfamiliar", 2) + weights.get("secondary", 1) * secondary
    unfamiliar = order["standard"] not in worker.get("history", [])
    return (weights.get("unfamiliar", 2) * unfamiliar
            + weights.get("secondary", 1) * secondary
            + weights.get("team", 1) * bool(worker.get("team_history") is not None)
            * unfamiliar * (order["standard"] not in worker.get("team_history", [])))


def metrics(data, rows):
    orders = {o["id"]: o for o in data["orders"]}
    workers = {w["id"]: w for w in data["workers"]}
    used, selected = set(), set()
    deltas = {}
    cost = person_minutes = 0
    for row in rows:
        order = orders[row["order"]]
        selected.add(order["id"])
        for trade, ids in row["crew"].items():
            for wid in ids:
                used.add(wid)
                cost += penalty(data, order, workers[wid], trade)
                person_minutes += row["finish"] - row["begin"]
                for t, delta in ((row["begin"], 1), (row["finish"], -1)):
                    deltas[t] = deltas.get(t, 0) + delta
    peak = current = 0
    for t in sorted(deltas):
        current += deltas[t]
        peak = max(peak, current)
    resume = max((r["finish"] for r in rows), default=data["delivery"]) + data["restart"]
    return dict(selected=sorted(selected), deferred=sorted(orders.keys() - selected),
                p1=sum(orders[k]["priority"] == "P1" for k in selected),
                p2=sum(orders[k]["priority"] == "P2" for k in selected),
                resume=resume, peak=peak, people=len(used), person_minutes=person_minutes, cost=cost)


def rank(m):
    return (-m["p1"], -m["p2"], m["resume"], m["cost"])
