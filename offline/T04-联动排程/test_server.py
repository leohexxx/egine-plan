"""直接测试联动试算入口。不绑定端口，不打开浏览器，不写班表。"""
import copy
import json
import unittest
from unittest.mock import patch

import server
import validate_live


def dependency(source="O0001", end="s1", target="O0002", start="s1"):
    return {"from": source, "end": end, "to": target, "start": start}


def request(*extra, **changes):
    payload = dict(plan=0, links=validate_live.base_links() + list(extra), goal="stable",
                   seconds=12, calendar={})
    payload.update(changes)
    return payload


def first_pair(rows, step="s1"):
    selected = {r["order"]: r for r in rows
                if r["step"] == step and r["order"] in {"O0001", "O0002"}}
    return selected["O0001"]["finish"], selected["O0002"]["begin"]


class TestCalculate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.file = server.STATIC / "data.json"
        cls.original = cls.file.read_bytes()
        cls.plans = json.loads(cls.original)["plans"]
        cls.baseline = copy.deepcopy(server.BASES)

    def tearDown(self):
        # 每次成功、拒绝或超时后，三套基线的内存记录与原始文件都保持不变。
        self.assertTrue(server.SNAPSHOT["plans"] == self.plans, "内存中的原始班表被修改")
        self.assertTrue(self.file.read_bytes() == self.original, "归档文件被修改")
        self.assertEqual(server.BASES, self.baseline)

    def check_feasible(self, payload):
        original = copy.deepcopy(payload)
        result = server.calculate(payload)
        self.assertTrue(payload == original, "试算不应改写前端提交的关系或选项")
        self.assertEqual(result["status"], "feasible", result["message"])
        self.assertEqual(result["before"], self.baseline[payload["plan"]])
        rows = result["rows"]
        # 不采信引擎返回的人数、工期、总人时。
        jobs = {(r["order"], r["step"]) for r in rows}
        self.assertEqual(jobs, validate_live.REQUIRED)
        self.assertEqual(len(rows), 1795)
        people = {w for r in rows for crew in r["crew"].values() for w in crew}
        minutes = sum((r["finish"] - r["begin"]) * len(crew)
                      for r in rows for crew in r["crew"].values())
        after = result["after"]
        self.assertEqual(after["people"], len(people))
        self.assertEqual(after["minutes"], minutes)
        self.assertEqual(minutes, 132300)
        self.assertGreaterEqual(min(r["begin"] for r in rows), 30)
        self.assertEqual(after["finish"], max(r["finish"] for r in rows) + 30)
        self.assertLessEqual(after["finish"], 480)
        return result

    def test_one_new_link_moves_real_work(self):
        self.assertEqual(first_pair(self.plans[0]["rows"]), (60, 30))
        result = self.check_feasible(request(dependency()))
        self.assertEqual(result["edges"], 2281)
        finish, begin = first_pair(result["rows"])
        self.assertLessEqual(finish, begin)
        self.assertGreater(begin, 30)

    def test_people_can_reuse_only_compatible_history(self):
        # 两张单在 689 人基线中同时进行 s2，318 人存档的时刻已满足新增搭接。
        self.assertEqual(first_pair(self.plans[0]["rows"], "s2"), (120, 60))
        self.assertEqual(first_pair(self.plans[2]["rows"], "s2"), (120, 180))
        result = self.check_feasible(request(dependency(end="s2", start="s2"), goal="people"))
        finish, begin = first_pair(result["rows"], "s2")
        self.assertLessEqual(finish, begin)
        self.assertLessEqual(result["after"]["people"], 318)

    def test_people_must_repair_incompatible_history(self):
        self.assertEqual(first_pair(self.plans[2]["rows"]), (60, 30))
        result = self.check_feasible(request(dependency(), goal="people"))
        finish, begin = first_pair(result["rows"])
        self.assertLessEqual(finish, begin)
        self.assertLess(result["after"]["people"], 622)

    def test_rest_day_is_soft_and_fixed_date_is_hard(self):
        day = "2026-12-26"  # 周六
        fixed = self.check_feasible(request(plan=1, calendar={"date": day}))
        self.assertEqual(fixed["calendar"]["selected"], day)
        self.assertGreater(fixed["calendar"]["penalty"], 0)
        movable = self.check_feasible(request(plan=2, calendar={"date": day, "after": 2}))
        self.assertEqual(movable["calendar"]["selected"], "2026-12-28")
        self.assertEqual(movable["calendar"]["penalty"], 0)
        for index, result in ((1, fixed), (2, movable)):
            self.assertTrue(result["rows"] == self.plans[index]["rows"])
            self.assertEqual(result["before"], result["after"])

    def test_date_shift_cannot_override_window(self):
        # 三份无跨单依赖的项目改成串行。即使允许移动停机日，施工时长也不能突破 420 分钟。
        payload = request(dependency("O0006", "s5", "O0010"),
                          dependency("O0010", "s5", "O0011"),
                          goal="time", calendar={"date": "2026-12-26", "after": 2})
        result = server.calculate(payload)
        self.assertEqual(result["status"], "infeasible")
        self.assertIn("窗口", result["message"])
        self.assertNotIn("rows", result)
        self.assertNotIn("after", result)

    def test_missing_predecessor_cycle_and_duplicate_rejected_before_search(self):
        with patch("engine_live.solve") as solve:
            for edge, reason in ((dependency("O0017"), "未排入"),
                                 (dependency(target="O0001", end="s5"), "循环"),
                                 (dependency(target="O0001", start="s2"), "重复")):
                with self.subTest(edge=edge), self.assertRaisesRegex(ValueError, reason):
                    server.calculate(request(edge))
            solve.assert_not_called()

    def test_bad_input_rejected_before_search(self):
        bad = [None, {}, request(extra=True), request(plan=True), request(plan=3),
               request(seconds=False), request(seconds=0), request(seconds=61),
               request(goal="speed"), request(links={}), request(links=[{}] * 10001),
               request(calendar={"date": "2026-02-30"}), request(calendar={"after": 31}),
               request(dependency(end="n1"))]
        with patch("engine_live.solve") as solve:
            for i, payload in enumerate(bad):
                with self.subTest(case=i), self.assertRaises(ValueError):
                    server.calculate(payload)
            solve.assert_not_called()

    def test_engine_cannot_discard_link_or_modify_baseline(self):
        def broken_engine(rows, edges, **kwargs):
            edges.clear()
            rows.reverse()
            return {"status": "feasible", "rows": rows}
        with patch("engine_live.solve", side_effect=broken_engine), self.assertRaisesRegex(ValueError, "搭接"):
            server.calculate(request(dependency()))

    def test_engine_cannot_discard_work(self):
        broken = {"status": "feasible", "rows": self.plans[0]["rows"][1:]}
        with patch("engine_live.solve", return_value=broken), self.assertRaisesRegex(ValueError, "缺少"):
            server.calculate(request())

    def test_timeout_never_exposes_partial_schedule(self):
        partial = {"status": "unknown", "rows": self.plans[0]["rows"][:1], "message": "试算超时"}
        with patch("engine_live.solve", return_value=partial):
            result = server.calculate(request())
        self.assertEqual(result["status"], "unknown")
        self.assertNotIn("after", result)
        self.assertNotIn("rows", result)


if __name__ == "__main__":
    unittest.main()
