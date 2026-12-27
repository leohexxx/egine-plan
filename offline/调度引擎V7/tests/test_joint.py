"""T02 真实调用联合构造器。扰动用例从同一个已验证结果复制，不改输入文件。"""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from planner.dispatch import dispatch, validate_dispatch

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "T02_joint.json"


def two_fitters():
    """两名完全同质人员，同一台设备两道先后工作，每道只需一人。"""
    plan = dict(plan="J", unit="U", plant="P", begin=480, window=180, delivery=0,
                restart=0, orders=[])
    for oid in ("A", "B"):
        plan["orders"].append(dict(id=oid, standard="S" + oid, equipment="E", priority="P0",
                                   steps=[dict(id="1", start=1, end=2, minutes=30,
                                               crew={"钳工": 1})]))
    plan["orders"][1]["requires"] = [dict(at=1, order="A", node=2)]
    return dict(plans=[plan], tick=30, min_segment=30,
                workers=[dict(id=k, trades={"钳工": 2}, main="钳工", normal=[[480, 660]])
                         for k in ("W1", "W2")],
                rules=dict(max_work=600, rest=480, rolling=720, transfer=[10, 20, 30], night=[]))


class JointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = json.loads(SAMPLE.read_text(encoding="utf-8"))
        cls.result = dispatch(cls.case)
        cls.rows = cls.result["rows"]

    def reject(self, rows, briefings, reason):
        check = validate_dispatch(self.case, rows, briefings)
        self.assertFalse(check["ok"])
        self.assertIn(reason, str(check["errors"]))

    def test_q113_t02_joint(self):
        result = self.result
        self.assertEqual("feasible", result["status"])
        self.assertTrue(result["verified"])
        self.assertEqual([], result["timeline"]["warnings"])
        self.assertEqual((30, 50), (len(result["selected"]), len(self.case["workers"])))
        self.assertEqual(150, len({(r["order"], r["step"]) for r in self.rows}))
        self.assertEqual([], result["deferred"])
        for plan in self.case["plans"]:
            self.assertLessEqual(result["resume"][plan["plan"]], plan["begin"] + plan["window"])

    def test_q09_t02_join_and_two_orders(self):
        # C 等 A 节点 3 和 B 节点 5。B 的并行分支时长不同，必须等到长分支也做完。
        def at(oid, sid, which="finish"):
            return next(r[which] for r in self.rows if r["order"] == oid and r["step"] == sid)
        self.assertEqual(at("U1-1B", "2", "begin"), at("U1-1B", "3", "begin"))
        self.assertGreaterEqual(at("U1-1B", "4", "begin"), at("U1-1B", "3"))
        barrier = max(at("U1-1A", "2"), at("U1-1A", "3"), at("U1-1B", "5"))
        self.assertGreaterEqual(at("U1-1C", "1", "begin"), barrier)
        self.assertTrue({"U1-1A", "U1-1B", "U1-1C"}.issubset(self.result["required"]))
        broken = deepcopy(self.rows)
        first = next(r for r in broken if r["order"] == "U1-1C" and r["step"] == "1")
        first.update(begin=barrier - 30, finish=barrier)
        self.reject(broken, self.result["briefings"], "节点")

    def test_q46_t02_single_relief(self):
        entries = [r for r in self.rows if r["order"] == "U1-1A" and r["step"] == "1"]
        self.assertEqual([(480, 570), (570, 600)], [(r["begin"], r["finish"]) for r in entries])
        self.assertEqual(entries[0]["crew"]["钳工"], entries[1]["crew"]["钳工"])
        self.assertNotEqual(entries[0]["crew"]["仪表工"], entries[1]["crew"]["仪表工"])
        self.assertEqual((0, 2), (self.result["splits"], self.result["replacements"]))
        travel = [e for e in self.result["timeline"]["events"] if e.get("tier") == "handover"]
        self.assertEqual({("W002", 555, 570), ("W027", 555, 570)},
                         {(e["worker"], e["begin"], e["finish"]) for e in travel})
        bad = deepcopy(self.case)
        bad["plans"][0]["orders"][0]["steps"][0]["change"] = False
        check = validate_dispatch(bad, self.rows, self.result["briefings"])
        self.assertIn("禁止换人", str(check["errors"]))

    def test_q53_t02_briefings(self):
        briefings = self.result["briefings"]
        self.assertEqual(6, len(briefings))
        for item in briefings:
            plan = next(p for p in self.case["plans"] if p["plan"] == item["plan"])
            group = {o["id"] for o in plan["orders"]
                     if o["team"] == item["team"] and o["briefing"]}
            actual = [r for r in self.rows if r["order"] in group]
            required = {w for r in actual for ids in r["crew"].values() for w in ids}
            self.assertEqual(sorted(required), item["workers"])
            self.assertLessEqual(plan["begin"], item["begin"])
            self.assertLessEqual(item["finish"], min(r["begin"] for r in actual))
            self.assertEqual(30, item["finish"] - item["begin"])
        self.assertEqual(sum(len(b["workers"]) * 30 for b in briefings),
                         self.result["timeline"]["totals"]["briefing"])
        self.reject(self.rows, briefings[1:], "交底")

    def test_q106_t02_mutex(self):
        for plan in self.case["plans"]:
            for left, right in plan["mutex"]:
                a = [r for r in self.rows if r["order"] == left]
                b = [r for r in self.rows if r["order"] == right]
                self.assertTrue(a and b)
                self.assertFalse(any(x["begin"] < y["finish"] and y["begin"] < x["finish"]
                                     for x in a for y in b))
        broken = deepcopy(self.rows)
        at = next(r["begin"] for r in broken if r["order"] == "U1-1D")
        next(r for r in broken if r["order"] == "U1-1E").update(begin=at, finish=at + 30)
        self.reject(broken, self.result["briefings"], "干涉")

    def test_q47_same_order_continuity(self):
        case = two_fitters()
        orders = case["plans"][0]["orders"]
        orders[0]["steps"].append(dict(id="2", start=2, end=3, minutes=30, crew={"钳工": 1}))
        orders.pop()
        result = dispatch(case)
        self.assertTrue(result["verified"])
        self.assertEqual([["W1"], ["W1"]], [r["crew"]["钳工"] for r in result["rows"]])
        case["workers"][0]["normal"] = [[480, 510]]
        replaced = dispatch(case)
        self.assertTrue(replaced["verified"])
        self.assertEqual([["W1"], ["W2"]], [r["crew"]["钳工"] for r in replaced["rows"]])

    def test_q48_balance_comparable_workers(self):
        case = two_fitters()
        result = dispatch(case)
        self.assertTrue(result["verified"])
        self.assertEqual([["W1"], ["W2"]], [r["crew"]["钳工"] for r in result["rows"]])
        # 对照组仅取消 A 对人工的占用，其余时间、能力和 B 的需求全部不变。
        case["plans"][0]["orders"][0]["steps"][0].update(kind="wait", crew={})
        control = dispatch(case)
        self.assertTrue(control["verified"])
        self.assertEqual(result["rows"][1]["begin"], control["rows"][1]["begin"])
        self.assertEqual(["W1"], control["rows"][1]["crew"]["钳工"])
        # 若轻负荷工人无有效资质，不能为均衡牺牲施工资格。
        case = two_fitters()
        case["workers"][1]["validity"] = {"钳工": [[480, 510]]}
        protected = dispatch(case)
        self.assertTrue(protected["verified"])
        self.assertEqual(["W1"], protected["rows"][1]["crew"]["钳工"])


if __name__ == "__main__":
    unittest.main()
