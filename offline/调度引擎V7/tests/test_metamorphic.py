"""T01 精确解变形关系。只比较已证最优的指标，不限定等价解的名单。"""
from copy import deepcopy
import unittest

from planner.exact import optimize


def plan(*, window=150, tolerance=30):
    orders = []
    for oid, priority in zip("ABCD", ("P0", "P1", "P2", "P2")):
        step = dict(id="s", start=1, end=2, minutes=30, kind="work", crew={"钳": 1})
        orders.append(dict(id=oid, standard="S" + oid, priority=priority,
                           steps=[step], requires=[]))
    orders[0]["requires"] = [dict(order="C", at=1, node=2)]
    # X 熟悉所有标准。Y 有资格但跨工种，无历史。两人均可工作至停机窗口以外。
    workers = [
        dict(id="X", trades={"钳": 2}, main="钳", available=[[0, 360]],
             history=[o["standard"] for o in orders]),
        dict(id="Y", trades={"钳": 2, "焊": 2}, main="焊", available=[[0, 360]], history=[]),
    ]
    return dict(orders=orders, workers=workers, mutex=[["A", "D"]], tick=30,
                delivery=30, restart=30, window=window, tolerance=tolerance,
                weights={"unfamiliar": 2, "secondary": 1})


class MetamorphicTests(unittest.TestCase):
    def scores(self, data):
        out = optimize(data)
        self.assertEqual("optimal", out["status"])
        self.assertEqual("optimal", out["balanced_status"])

        def score(rows):
            selected = {row["order"] for row in rows}
            levels = [o["priority"] for o in data["orders"] if o["id"] in selected]
            resume = max(r["finish"] for r in rows) + data["restart"]
            # 本例每道工序均只用一名钳工，非主工种且无履历的人员每次计 3 分。
            secondary = {w["id"] for w in data["workers"] if w["main"] != "钳"}
            cost = 3 * sum(r["crew"]["钳"][0] in secondary for r in rows)
            return (-levels.count("P1"), -levels.count("P2"), resume, cost)

        main, balanced = score(out["primary"]), score(out["balanced"])
        self.assertEqual(main[:2], balanced[:2])
        self.assertLessEqual(main[2], balanced[2])
        self.assertLessEqual(balanced[2], min(data["window"], main[2] + data["tolerance"]))
        return main, balanced

    def test_add_qualified_worker(self):
        more = plan()
        fewer = deepcopy(more)
        fewer["workers"].pop()
        # 多完成 P2 的收益优先于匹配罚分。
        self.assertLess(self.scores(more)[0], self.scores(fewer)[0])

    def test_larger_window(self):
        data = plan(window=120)
        data["workers"].pop()
        before = self.scores(data)[0]
        data["window"] += 30
        # 多完成 P1 时允许更晚复机，比较完整的词典序。
        self.assertLess(self.scores(data)[0], before)

    def test_redundant_mutex(self):
        data = plan()
        before = self.scores(data)
        data["mutex"].append(["C", "A"])  # C 已是 A 的前置
        self.assertEqual(before, self.scores(data))

    def test_relabel_and_permute(self):
        data = plan()
        before = self.scores(data)
        renamed = dict(zip("ABCD", ("单七", "单五", "单三", "单一")))
        data["orders"].reverse()
        data["workers"].reverse()
        for worker in data["workers"]:
            worker["id"] = "工号" + worker["id"]
        for order in data["orders"]:
            order["id"] = renamed[order["id"]]
            for dep in order["requires"]:
                dep["order"] = renamed[dep["order"]]
        data["mutex"] = [[renamed[a], renamed[b]] for a, b in data["mutex"]]
        self.assertEqual(before, self.scores(data))

    def test_tolerance_cannot_extend_outage(self):
        strict, a = self.scores(plan(tolerance=0))
        normal, b = self.scores(plan(tolerance=30))
        loose, c = self.scores(plan(tolerance=300))
        self.assertEqual(strict, normal)
        self.assertEqual(normal, loose)
        self.assertLess(b[3], a[3])
        self.assertEqual(b, c)  # 仍受 150 分钟原窗口限制，不能再多等一段

    def test_infeasible_path_survives_extra_staff(self):
        # 交付及试车各 30 分钟，只剩 30 分钟，C→A 两次作业必须串行。
        data = plan(window=90)
        for n in (1, 2):
            with self.subTest(workers=n):
                out = optimize(dict(data, workers=data["workers"][:n]))
                self.assertEqual("infeasible", out["status"])
                self.assertFalse(out.get("primary"))
                self.assertFalse(out.get("balanced"))
