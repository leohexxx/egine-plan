"""用小规模全枚举独立核对两轮排程，不引用生产评分或校验器。"""
import itertools
import random
import unittest


def small_plan(seed, window, tolerance):
    rng = random.Random(seed)
    orders = []
    for oid, priority in zip("ABCD", ("P0", "P1", "P2", "P2")):
        step = dict(id="s", start=1, end=2, kind="work", minutes=rng.choice([30, 60]),
                    crew={rng.choice(["钳", "焊"]): 1})
        orders.append(dict(id=oid, standard="S" + oid, priority=priority,
                           requires=[], steps=[step]))
    # 交替检查 P2 是 P0 的必要前置，以及 P2 可独立延期两种情况。
    orders[seed % 2]["requires"] = [dict(at=1, order="C", node=2)]
    workers = [dict(id=wid, trades={"钳": 2, "焊": 1}, main=trade,
                    available=[[start, 150]], history=rng.sample(["SA", "SB", "SC", "SD"], 2))
               for wid, trade, start in [("X", "钳", 30), ("Y", "焊", 60)]]
    return dict(tick=30, delivery=30, restart=30, window=window, tolerance=tolerance,
                orders=orders, workers=workers, mutex=[["A", "D"]],
                weights={"secondary": 3, "unfamiliar": 5})


def enumerate_plans(data):
    """每单一工序、一工种、一人。键为实际排布，值为可手算的目标向量。"""
    options = {}
    for o in data["orders"]:
        step, = o["steps"]
        trade, = step["crew"]
        options[o["id"]] = [] if o["priority"] == "P0" else [None]
        for w in data["workers"]:
            cost = 0 if trade == w["main"] else data["weights"]["secondary"]
            if o["standard"] not in w["history"]:
                cost += data["weights"]["unfamiliar"]
            for start in range(data["delivery"], data["window"], data["tick"]):
                end = start + step["minutes"]
                if end <= data["window"] - data["restart"] and any(
                        a <= start and end <= b for a, b in w["available"]):
                    options[o["id"]].append((start, end, w["id"], trade, cost))

    results = {}
    for choices in itertools.product(*options.values()):
        active = {oid: task for oid, task in zip(options, choices) if task}
        if any(dep["order"] not in active or active[dep["order"]][1] > active[o["id"]][0]
               for o in data["orders"] if o["id"] in active for dep in o["requires"]):
            continue
        if any(max(a[0], b[0]) < min(a[1], b[1]) and
               (a[2] == b[2] or any({i, j} == set(pair) for pair in data["mutex"]))
               for (i, a), (j, b) in itertools.combinations(active.items(), 2)):
            continue
        priorities = [o["priority"] for o in data["orders"] if o["id"] in active]
        resume = max(task[1] for task in active.values()) + data["restart"]
        key = tuple(sorted((i, "s", a, b, trade, w)
                           for i, (a, b, w, trade, _) in active.items()))
        results[key] = (-priorities.count("P1"), -priorities.count("P2"), resume,
                        sum(task[-1] for task in active.values()))
    return results


def placement(rows):
    key = []
    for r in rows:
        (trade, (wid,)), = r["crew"].items()
        key.append((r["order"], r["step"], r["begin"], r["finish"], trade, wid))
    return tuple(sorted(key))


class ExhaustiveOracleTests(unittest.TestCase):
    def test_optimize_against_all_legal_schedules(self):
        from planner.exact import optimize

        # 包括必做前置无解、优先级取舍，以及同一实例在两种容差下的最小罚分。
        cases = [(0, 150, 30), (1, 150, 30), (15, 120, 30), (2, 180, 0), (2, 180, 30)]
        for seed, window, tolerance in cases:
            with self.subTest(seed=seed, window=window, tolerance=tolerance):
                data = small_plan(seed, window, tolerance)
                truth = enumerate_plans(data)
                out = optimize(data)
                if not truth:
                    self.assertEqual("infeasible", out["status"])
                    continue
                self.assertEqual("optimal", out["status"])
                best = min(truth.values())
                limit = best[2] + tolerance
                min_cost = min(s[3] for s in truth.values()
                               if s[:2] == best[:2] and s[2] <= limit)
                for name in ("primary", "balanced"):
                    key = placement(out[name])
                    self.assertIn(key, truth, f"{name} 未通过独立穷举校验：{key}")
                    score = truth[key]
                    self.assertEqual(best[:2], score[:2])
                    if name == "primary":
                        self.assertEqual(best[2], score[2])
                    else:
                        self.assertLessEqual(score[2], limit)
                        self.assertEqual(min_cost, score[3])


if __name__ == "__main__":
    unittest.main()
