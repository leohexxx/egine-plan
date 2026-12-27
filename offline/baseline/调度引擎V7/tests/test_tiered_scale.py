"""T03 分层样例的容量、时间下界、校验器反例和文件回放。"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.timeline import audit_rows
from planner.verify import check_schedule
from tools.tiered_scale import measure


class TieredScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = measure()
        cls.report = cls.files["summary"]

    def test_q60_t03_scopes_include_lower_priority_prerequisites(self):
        original = self.files["T03"]
        self.assertEqual((150, 150), (len(original["workers"]), len(original["orders"])))
        for tier, total in zip(self.report["tiers"], [90, 120, 150]):
            self.assertEqual(total, tier["bounds"]["orders"])
            for mode in ("support", "normal", "adjusted"):
                case = self.files[tier["scope"] + "-" + mode]
                self.assertEqual(5 * total, len(case["rows"]))
                self.assertTrue(case["summary"]["verified"])
                self.assertEqual(total, len({r["order"] for r in case["rows"]}))
                self.assertTrue({"O001", "O002", "O003"} <= {r["order"] for r in case["rows"]})
        p0 = self.files["P0-support"]["plan"]["orders"]
        self.assertEqual(3, sum(o["priority"] == "P2" for o in p0))
        self.assertEqual(87, sum(o["priority"] == "P0" for o in p0))

    def test_q50_t03_people_lower_bound(self):
        # 每人原窗口只够 15 个半小时工作段。拿掉任一工种的一人都达不到工时需求。
        for scope, total, gap in (("P0", 120, 0), ("P1", 160, 12), ("P2", 200, 50)):
            w = self.files[scope + "-support"]
            by_trade = {k: set() for k in ("钳工", "焊工", "电工")}
            for r in w["rows"]:
                for k, staff in r["crew"].items():
                    by_trade[k].update(staff)
            for trade, group in by_trade.items():
                n = 2 if trade == "钳工" else 1
                demand = n * len(w["rows"])
                self.assertEqual(demand, len(group) * 15)
                self.assertGreater(demand, (len(group) - 1) * 15)
            self.assertEqual(total, len(set.union(*by_trade.values())))
            self.assertEqual(gap, w["summary"]["added"])

    def test_q62_t03_support_periods(self):
        for scope, expected in (("P1", {"钳工": 10, "焊工": 2, "电工": 0}),
                                ("P2", {"钳工": 30, "焊工": 12, "电工": 8})):
            result = self.files[scope + "-support"]
            workers = result["support"]
            self.assertEqual(sum(expected.values()), len({x["worker"] for x in workers}))
            self.assertEqual(sum(expected.values()) * 450, result["summary"]["added_minutes"])
            for trade, count in expected.items():
                self.assertEqual(count, sum(x["trade"] == trade for x in workers))
            for row in workers:
                self.assertEqual([[30, 270], [390, 600]], row["periods"])
                self.assertEqual(15, sum(row["worker"] in r["crew"][row["trade"]]
                                         for r in result["rows"]))

    def test_q65_t03_earliest_finish_by_shift(self):
        for tier, steps, normal, adjusted in zip(self.report["tiers"], (450, 600, 750),
                                                 (0, 930, 1050), (0, 90, 210)):
            slots = tier["bounds"]["slots_lower_bound"]
            self.assertLess((slots - 1) * 35, steps)
            self.assertGreaterEqual(slots * 35, steps)
            self.assertEqual((normal, adjusted),
                             (tier["normal"]["extension"], tier["adjusted"]["extension"]))
            self.assertEqual(0, tier["normal"]["overtime"])
        self.assertEqual(22800, self.files["P2-adjusted"]["summary"]["overtime"])
        self.assertEqual(660, self.files["P2-adjusted"]["summary"]["max_24"])

    def test_q23_t03_maximum_selected_and_dependency(self):
        result = self.report["selection"]
        self.assertEqual({"P0": 87, "P1": 15, "P2": 3}, result["counts"])
        self.assertEqual(105, len(result["selected"]))
        self.assertEqual(45, len(result["deferred"]))
        self.assertFalse(set(result["selected"]) & set(result["deferred"]))
        self.assertGreater(106 * 5 * 2, 70 * 15)
        chosen = self.files["select"]
        no_parent = [r for r in chosen["rows"] if r["order"] != "O001"]
        errors = check_schedule(chosen["plan"], no_parent)
        self.assertTrue(any("缺少前置" in e for e in errors))

    def test_q59_t03_remove_worker_or_shorten_window(self):
        full = deepcopy(self.files["P2-support"])
        full["plan"]["workers"].pop()
        errors = check_schedule(full["plan"], full["rows"])
        self.assertTrue(any("不在人员库" in e for e in errors))
        original = self.files["P2-normal"]
        reduced = dict(original["plan"], window=original["plan"]["window"] - 30)
        self.assertTrue(any("超出" in e for e in check_schedule(reduced, original["rows"])))

    def test_q28_t03_consecutive_rolling_and_overtime(self):
        approved = self.files["P2-adjusted"]
        plan, rows = approved["plan"], approved["rows"]
        for field, code in (("rolling", "ROLLING_24"), ("max_work", "MAX_WORK")):
            limits = dict(plan["rules"], **{field: 659})
            self.assertIn(code, str(audit_rows(plan, rows, limits)["errors"]))
        denied = dict(plan, overtime=[])
        self.assertIn("SHIFT", str(audit_rows(denied, rows)["errors"]))

    def test_q113_t03_replay_all_ten_witnesses(self):
        folder = Path(__file__).resolve().parents[1] / "results" / "tiered"
        for name, data in self.files.items():
            file = folder / f"{name}.json"
            item = json.loads(file.read_text(encoding="utf-8"))
            self.assertEqual(data, item)
            if name in ("T03", "summary"):
                continue
            plan, rows = item["plan"], item["rows"]
            required = {o["id"] for o in plan["orders"]}
            self.assertEqual([], check_schedule(plan, rows, required=required))
            audit = audit_rows(plan, rows)
            self.assertTrue(audit["ok"])
            self.assertEqual([], audit["warnings"])


if __name__ == "__main__":
    unittest.main()
