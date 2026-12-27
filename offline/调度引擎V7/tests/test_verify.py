"""T01 结果校验回归。仅构造排程结果，不调用求解器。"""
import unittest

from planner.verify import check_schedule


def operation(sid, start, end, minutes=30):
    return dict(id=sid, start=start, end=end, minutes=minutes, crew={"钳工": 1})


def row(order, step, begin, finish, worker):
    return dict(order=order, step=step, begin=begin, finish=finish,
                crew={"钳工": [worker]} if worker else {})


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "window": 240, "delivery": 30, "restart": 30, "tick": 30,
            "workers": [
                {"id": "甲", "trades": {"钳工": 2, "焊工": 1}, "available": [[30, 210]]},
                {"id": "乙", "trades": {"钳工": 1}, "available": [[30, 210]]},
            ],
            "orders": [
                {"id": "A", "priority": "P0", "steps": [
                    operation("a1", 1, 2), operation("a2", 2, 3), operation("a3", 2, 4)],
                 "requires": [{"at": 2, "order": "B", "node": 4}]},
                {"id": "B", "priority": "P2", "steps": [
                    operation("b1", 1, 4, 60),
                    dict(id="b2", start=1, end=4, kind="wait", minutes=120, crew={}),
                    operation("b3", 4, 5)]},
            ],
        }
        self.rows = [
            row("A", "a1", 30, 60, "甲"),
            row("A", "a2", 150, 180, "甲"),
            row("A", "a3", 150, 180, "乙"),
            row("B", "b1", 30, 90, "乙"),
            row("B", "b2", 30, 150, None),
            row("B", "b3", 180, 210, "甲"),
        ]

    def assert_issue(self, text):
        self.assertIn(text, " ".join(check_schedule(self.data, self.rows)))

    def test_join_does_not_require_whole_predecessor_finished(self):
        self.assertEqual([], check_schedule(self.data, self.rows[::-1]))

    def test_all_outgoing_steps_wait_for_last_incoming(self):
        self.rows[1].update(begin=90, finish=120)
        self.rows[2].update(begin=120, finish=150)
        self.assert_issue("A/a2 开始时前置 B 节点 4")
        self.assert_issue("A/a3 开始时前置 B 节点 4")

    def test_local_dependency(self):
        self.rows[-1].update(begin=120, finish=150)
        self.assert_issue("B/b3 开始时前置 B 节点 4")

    def test_missing_branches_or_whole_predecessor(self):
        del self.rows[3]
        self.assert_issue("B/b1 已选单缺少工序")
        del self.rows[3:]
        self.assert_issue("缺少前置 B")

    def test_mandatory_and_explicit_scope(self):
        self.rows = self.rows[3:]
        self.assert_issue("A 必做委托单未排")
        self.assertIn("A 必做委托单未排", check_schedule(self.data, self.rows, required={"B"}))
        self.data["orders"][0]["priority"] = "P1"
        self.assertEqual([], check_schedule(self.data, self.rows, required={"B"}))

    def test_mutex_allows_interleaving_but_forbids_wait_overlap(self):
        self.data["mutex"] = [["A", "B"]]
        self.rows[0].update(begin=90, finish=120)
        self.assert_issue("B/b2 违反施工互斥")
        self.rows[4].update(finish=90)
        self.data["orders"][1]["steps"][1]["minutes"] = 60
        self.assertEqual([], check_schedule(self.data, self.rows))

    def test_window_tick_and_duration(self):
        self.rows[0].update(begin=0, finish=30)
        self.rows[-1].update(begin=181, finish=215)
        self.assert_issue("A/a1 超出可检修窗口")
        self.assert_issue("B/b3 超出可检修窗口")
        self.assert_issue("粒度或持续时长不符")

    def test_occupation_half_open(self):
        self.rows[2]["crew"] = {"钳工": ["甲"]}
        self.assert_issue("重复占用")
        self.rows[2].update(begin=120, finish=150)
        self.assertNotIn("重复占用", " ".join(check_schedule(self.data, self.rows)))

    def test_grades_and_multi_trade(self):
        step = self.data["orders"][0]["steps"][0]
        step["grades"] = {"钳工": [2, 1]}
        self.rows[0]["crew"] = {"钳工": ["乙"]}
        self.assert_issue("等级不满足")
        step["crew"]["焊工"] = 1
        self.rows[0]["crew"] = {"钳工": ["甲"], "焊工": ["甲"]}
        self.assert_issue("重复占岗")
        self.rows[0]["crew"]["焊工"] = ["乙"]
        self.assert_issue("无 焊工 资格")

    def test_worker_unavailable_or_reserve(self):
        self.data["workers"][0]["available"] = [[30, 60], [160, 210]]
        self.assert_issue("超出人员 甲 的可用时段")
        self.data["workers"][1]["reserve"] = True
        self.assert_issue("专门保驾人员 乙")

    def test_wrong_headcount_unknown_worker_and_artificial_wait_crew(self):
        self.rows[0]["crew"] = {"钳工": []}
        self.rows[1]["crew"] = {"钳工": ["未知人员"]}
        self.rows[4]["crew"] = {"钳工": ["乙"]}
        self.assert_issue("人数与维标不符")
        self.assert_issue("不在人员库")
        self.assert_issue("B/b2 工种与维标不符")

    def test_invalid_rows(self):
        self.rows.extend([dict(self.rows[0]), {"order": "X", "step": "x"}])
        self.assert_issue("工序重复")
        self.assert_issue("委托单或工序不存在")


if __name__ == "__main__":
    unittest.main()
