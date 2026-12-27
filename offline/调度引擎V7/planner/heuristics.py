"""短日班对照算法。串行优先规则和随机键遗传搜索共用同一可行性解码器。"""
from collections import defaultdict
from heapq import heappop, heappush
from random import Random

from .inputs import normalize
from .short_scope import prepare_short
from .scoring import penalty
from .qualification import qualified


def _match(slots, free):
    """用增广路匹配人员和岗位。稀缺岗位优先，必要时重新分配多能工。"""
    owner = {}

    def place(i, seen):
        people = slots[i][1]
        for w in people:
            if w not in owner and free(w):
                owner[w] = i
                return True
        for w in people:
            if w in owner and w not in seen:
                seen.add(w)
                if place(owner[w], seen):
                    owner[w] = i
                    return True
        return False

    for i in range(len(slots)):
        if not place(i, set()):
            return None
    crew = defaultdict(list)
    for w, i in owner.items():
        crew[slots[i][0]].append(w)
    return dict(crew)


class _Network:
    def __init__(self, data):
        self.tick = data["tick"]
        self.first = (data["delivery"] + self.tick - 1) // self.tick
        self.end = (data["window"] - data["restart"]) // self.tick
        self.orders = {o["id"]: o for o in data["orders"]}
        self.steps = {(o["id"], s["id"]): s for o in data["orders"] for s in o["steps"]}
        self.workers = {w["id"]: w for w in data["workers"] if not w.get("reserve")}
        self.check_dates = any(w.get("validity") for w in self.workers.values())
        self.mutex = defaultdict(set)
        for a, b in data.get("mutex", []):
            self.mutex[a].add(b)
            self.mutex[b].add(a)
        incoming = defaultdict(list)
        sources = defaultdict(list)
        for key, s in self.steps.items():
            incoming[key[0], s["end"]].append(key)
        self.ancestors = defaultdict(set)
        for oid, o in self.orders.items():
            for d in o.get("requires", []):
                self.ancestors[oid].add(d["order"])
                sources[oid, d["at"]].extend(incoming[d["order"], d["node"]])
        self.pred, self.succ = {}, defaultdict(list)
        for key, s in self.steps.items():
            node = key[0], s["start"]
            self.pred[key] = set(incoming[node] + sources[node])
            for p in self.pred[key]:
                self.succ[p].append(key)

        # 为每种工序长度预先列出可完整覆盖的起始位置，不能跨越班次空档。
        self.available, self.roles, self.cost = {}, {}, {}
        for k, step in self.steps.items():
            duration = step["minutes"] // self.tick
            if duration not in self.available:
                self.available[duration] = {
                    w: {t for a, b in person["available"]
                        for t in range(max(self.first, (a + self.tick - 1) // self.tick),
                                       min(self.end, b // self.tick) - duration + 1)}
                    for w, person in self.workers.items()}
            roles = []
            for trade, count in step.get("crew", {}).items():
                level, minimum = step.get("grades", {}).get(trade, [0, 0])
                for i in range(count):
                    candidates = []
                    for w, person in self.workers.items():
                        if trade not in person["trades"]:
                            continue
                        if i < minimum and person["trades"][trade] < level:
                            continue
                        self.cost[k, trade, w] = penalty(data, self.orders[k[0]], person, trade)
                        candidates.append(w)
                    roles.append((trade, candidates))
            self.roles[k] = sorted(roles, key=lambda r: len(r[1]))

    def decode(self, keys):
        # 三段随机键依次控制选单、工序优先顺序、人员择优。全零为确定性 SGS。
        genes = iter(keys)
        orders = sorted(self.orders, key=lambda o: (self.orders[o]["priority"], next(genes)))
        rank = {key: next(genes) for key in self.steps}
        preference = {worker: next(genes) for worker in self.workers}
        selected, finish, rows = set(), {}, []
        busy = dict.fromkeys(self.workers, 0)
        active = dict.fromkeys(self.orders, 0)
        cost = 0

        def insert(group):
            nonlocal cost
            # 单据闭包整体接纳或回滚。跨单穿插按工序拓扑，不要求单据图无环。
            pending = list(group)
            while pending:
                for other in self.ancestors[pending.pop()] - group - selected:
                    group.add(other)
                    pending.append(other)
            degree, ready = {}, []
            for oid in group:
                for step in self.orders[oid]["steps"]:
                    k = oid, step["id"]
                    degree[k] = len(self.pred[k] - finish.keys())
                    if not degree[k]:
                        heappush(ready, (rank[k], k))
            while ready:
                _, key = heappop(ready)
                oid, sid = key
                duration = self.steps[key]["minutes"] // self.tick
                start = max((finish[p] for p in self.pred[key]), default=self.first)
                slots = [(trade, sorted(ws, key=lambda w: (preference[w],
                          self.cost[key, trade, w], -self.workers[w]["trades"][trade], w)))
                         for trade, ws in self.roles[key]]
                available = self.available[duration]
                for t in range(start, self.end - duration + 1):
                    mask = ((1 << duration) - 1) << t
                    if any(active[o] & mask for o in self.mutex[oid] if o in active):
                        continue
                    candidates = slots
                    if self.check_dates:
                        candidates = [(trade, [w for w in ids if qualified(
                            self.workers[w], trade, t*self.tick, (t+duration)*self.tick)])
                            for trade, ids in slots]
                    crew = _match(candidates, lambda w: t in available[w] and not busy[w] & mask)
                    if crew is not None:
                        break
                else:
                    return False
                finish[key] = t + duration
                active[oid] |= mask
                for trade, ids in crew.items():
                    for w in ids:
                        busy[w] |= mask
                        cost += self.cost[key, trade, w]
                rows.append(dict(order=oid, step=sid, begin=t * self.tick,
                                 finish=finish[key] * self.tick, crew=crew))
                del degree[key]
                for successor in self.succ[key]:
                    if successor in degree:
                        degree[successor] -= 1
                        if not degree[successor]:
                            heappush(ready, (rank[successor], successor))
            if degree:
                return False
            selected.update(group)
            return True

        if not insert({o for o in orders if self.orders[o]["priority"] == "P0"}):
            return (1, -len(rows)), None
        for oid in orders:
            if oid in selected:
                continue
            snapshot = busy.copy(), active.copy(), finish.copy(), cost, len(rows)
            if not insert({oid}):
                busy, active, finish, cost, n = snapshot
                del rows[n:]
        counts = [sum(self.orders[o]["priority"] == p for o in selected) for p in ("P1", "P2")]
        score = (0, -counts[0], -counts[1], max(finish.values(), default=0), cost)
        return score, sorted(rows, key=lambda row: (row["begin"], row["order"], row["step"]))


def heuristic(data, *, genetic=False, seed=0, evaluations=60):
    """返回当前最佳排程。None 仅表示未找到可行方案。"""
    if evaluations < 1:
        raise ValueError("评估次数须为正数")
    pre, _ = prepare_short(data)
    if pre["errors"]:
        problem = pre["errors"][0]
        raise ValueError(f"{problem['order']} 预检未通过，{problem['message']}")
    required = set(pre["required"])
    for order in pre["data"]["orders"]:
        if order["id"] in required:
            order["priority"] = "P0"
    net = _Network(normalize(pre["data"]))
    size = len(net.orders) + len(net.steps) + len(net.workers)
    base = [0.] * size
    score, rows = net.decode(base)
    if not genetic or not size:
        return rows
    rng = Random(seed)
    limit = min(12, max(2, evaluations // 4))
    population = [(score, base, rows)]

    def select():
        return min(rng.choices(population, k=3), key=lambda item: item[0])[1]

    for iteration in range(1, evaluations):
        if iteration < limit:
            child = [rng.random() for _ in base]
        else:
            left, right = select(), select()
            child = [x if rng.random() < .5 else y for x, y in zip(left, right)]
            for _ in range(max(1, size // 12)):
                child[rng.randrange(size)] = rng.random()
        score, rows = net.decode(child)
        population.append((score, child, rows))
        population.sort(key=lambda item: item[0])
        del population[limit:]
    return population[0][2]
