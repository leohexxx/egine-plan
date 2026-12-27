"""V8.4 三机组算例与班表边界。只在内存操作。"""
import copy
import unittest
from collections import Counter, defaultdict

import tri84 as tri


class TriScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.five, cls.six = tri.build()

    def test_explicit_deficits_and_all_eight_orders(self):
        for data, expected in ((self.five, (0, 2, 4)), (self.six, (0, 3, 5))):
            orders = {o["id"]: o for o in data["orders"]}
            plans = {p["plan"]: p for p in data["plans"]}
            for mode, count in zip(("unit", "direct", "company"), expected):
                with self.subTest(case=data["id"], mode=mode):
                    v = data["variants"][mode]
                    self.assertEqual((v["covered"], v["shortage"]), (count, 5 - count))
                    self.assertEqual(v["feasible"], count == 5)
                    self.assertEqual(len(v["rows"]), 8)
                    self.assertEqual(set(orders), {r["order"] for r in v["rows"]})
                    self.assertEqual(sum(g["count"] for g in v["gaps"]), 5 - count)
                    gap_ids = {g["order"] for g in v["gaps"]}
                    busy = defaultdict(list)
                    loans = []
                    for row in v["rows"]:
                        order = orders[row["order"]]
                        plan = plans[order["plan"]]
                        self.assertGreaterEqual(row["begin"], plan["begin"] + plan["delivery"])
                        self.assertLessEqual(row["finish"] + plan["restart"], plan["begin"] + plan["window"])
                        self.assertEqual(row["finish"] - row["begin"], 60)
                        crew = row["crew"]["焊工"]
                        self.assertEqual(len(crew), 0 if row["order"] in gap_ids else 1)
                        for wid in crew:
                            busy[wid].append((row["begin"], row["finish"]))
                            if order["plan"] != "J2":
                                loans.append(wid)
                                self.assertEqual((row["begin"], row["finish"]), (540, 600))
                    self.assertEqual(len(set(loans)), len(loans))
                    self.assertEqual(len(loans), count)
                    for slots in busy.values():
                        slots.sort()
                        for before, after in zip(slots, slots[1:]):
                            self.assertLessEqual(before[1], after[0])
                    self.assertEqual(len(v["events"]), 3 + count)
                    self.assertFalse(v["conflicts"])
                    self.assertFalse(v["deferral_candidates"])

    def test_isolated_is_diagnostic(self):
        for data, expected in ((self.five, 3), (self.six, 2)):
            v = data["variants"]["isolated"]
            dup = {w for w, n in Counter(e["worker"] for e in v["events"]).items() if n > 1}
            self.assertEqual(len(dup), expected)
            self.assertEqual(dup, {c["worker"] for c in v["conflicts"]})
            self.assertNotIn("B001", dup)
            self.assertFalse(v["feasible"])
            self.assertIsNone(v["covered"])

    def test_donor_hard_lock_and_no_double_count(self):
        for case in (self.five, self.six):
            direct = case["variants"]["direct"]
            company = case["variants"]["company"]
            self.assertEqual(company["covered"] - direct["covered"], 2)
            self.assertEqual(set(company["moved"]), {"B02", "B03"})
            self.assertFalse(direct["moved"])
            for v in case["variants"].values():
                row = next(r for r in v["rows"] if r["order"] == "B01")
                self.assertEqual((row["begin"], row["finish"], row["crew"]["焊工"]),
                                 (540, 600, ["B001"]))
        self.assertEqual(self.five["variants"]["company"]["alternatives"],
                         [{"J1": 2, "J3": 2}, {"J1": 3, "J3": 1}])

    def test_unavailable_and_credentials(self):
        data = tri.sample()
        data["workers"][3]["validity"] = {"焊工": [[540, 599]]}
        data["workers"][4]["unavailable"] = [[599, 600]]
        self.assertEqual(tri.solve(data, "direct")["covered"], 0)
        self.assertEqual(tri.solve(data, "company")["covered"], 2)
        data["workers"][4]["unavailable"] = [[600, 601]]
        self.assertEqual(tri.solve(data, "direct")["covered"], 1)
        data["workers"][4]["trades"] = {"焊工": 1}
        self.assertEqual(tri.solve(data, "direct")["covered"], 0)

    def test_two_more_workers_locked(self):
        data = tri.sample()
        for o in data["orders"]:
            if o["assigned"]:
                o["locked"] = True
        self.assertEqual(tri.solve(data, "company")["covered"], 2)

    def test_optional_slot_never_silently_removed(self):
        data = tri.sample()
        data["orders"][-1]["priority"] = "P2"
        original = copy.deepcopy(data)
        result = tri.solve(data, "company")
        self.assertEqual(result["deferral_candidates"], ["C02"])
        self.assertEqual(len(result["rows"]), 8)
        self.assertEqual(result["gaps"], [dict(order="C02", step="焊接", begin=540, finish=600,
                                               priority="P2", count=1, trade="焊工")])
        self.assertFalse(result["feasible"])
        self.assertEqual(data, original)

    def test_required_predecessor_is_protected(self):
        data = tri.sample()
        orders = {o["id"]: o for o in data["orders"]}
        orders["C02"]["priority"] = "P2"
        orders["B02"]["requires"] = ["C02"]
        original = copy.deepcopy(data)
        result = tri.solve(data, "company")
        self.assertFalse(result["deferral_candidates"])
        self.assertEqual(len(result["gaps"]), 1)
        self.assertNotEqual(result["gaps"][0]["order"], "C02")
        rows = {r["order"]: r for r in result["rows"]}
        self.assertLessEqual(rows["C02"]["finish"], rows["B02"]["begin"])
        self.assertEqual(data, original)

    def test_restore_transfer_changes_donor_and_actual_capacity(self):
        data = tri.sample(True)
        data["rules"]["transfer"] = [15, 30, 60]
        v = tri.solve(data, "company")
        self.assertTrue(v["feasible"])
        self.assertEqual([(e["begin"], e["finish"]) for e in v["events"] if e["kind"] == "transfer"],
                         [(600, 630), (600, 630)])
        self.assertEqual([r["finish"] for r in v["rows"] if r["order"] in v["moved"]], [690, 690])
        # 若乙的复机承诺提前，差一分钟就无法完成上述返程。
        for o in data["orders"]:
            if o["assigned"] and not o["locked"]:
                o["latest_finish"] = 689
        self.assertEqual(tri.solve(data, "company")["covered"], 3)


class RouteTests(unittest.TestCase):
    def setUp(self):
        case = tri.sample()
        self.person = case["workers"][0]
        self.rules = dict(case["rules"], transfer=[15, 30, 60])
        self.outward = dict(unit="乙", plant="冷轧", order="X", step="准备", equipment="乙1",
                            grade=2, begin=450, finish=510)
        self.request = dict(unit="甲", plant="冷轧", order="Y", step="焊接", equipment="甲1",
                            grade=2, begin=540, finish=600)
        self.back = dict(unit="丙", plant="热轧", order="Z", step="装配", equipment="丙1",
                         grade=2, begin=660, finish=720)

    def test_round_trip_exact_fit_overtime_and_one_minute_too_short(self):
        acts = [self.outward, self.request, self.back]
        schedule = tri.route(self.person, acts, self.rules)
        self.assertEqual([e["kind"] for e in schedule], ["work", "transfer", "work", "transfer", "work"])
        self.assertEqual([(e["begin"], e["finish"]) for e in schedule if e["kind"] == "transfer"],
                         [(510, 540), (600, 660)])
        self.assertEqual(sum(e["overtime"] for e in schedule), 30)
        with self.assertRaisesRegex(ValueError, "转场不足 1 分钟"):
            tri.route(self.person, [dict(self.outward, finish=511), *acts[1:]], self.rules)
        with self.assertRaisesRegex(ValueError, "转场不足 1 分钟"):
            tri.route(self.person, [*acts[:2], dict(self.back, begin=659)], self.rules)

    def test_all_transfer_levels(self):
        self.assertEqual(tri.transfer(self.outward, self.request, self.rules["transfer"]), 30)
        self.assertEqual(tri.transfer(self.request, self.back, self.rules["transfer"]), 60)
        same = dict(self.outward, order="X2")
        self.assertEqual(tri.transfer(self.outward, same, self.rules["transfer"]), 0)
        self.assertEqual(tri.transfer(self.outward, dict(same, equipment="乙2"), self.rules["transfer"]), 15)

    def test_transit_counts_towards_both_hour_limits(self):
        for key in ("max_work", "rolling"):
            with self.subTest(key=key):
                # 120 分施工 + 30 分转场，转场同样占用工作时间
                with self.assertRaisesRegex(ValueError, "工时超限"):
                    tri.route(self.person, [self.outward, self.request], dict(self.rules, **{key: 149}))
                tri.route(self.person, [self.outward, self.request], dict(self.rules, **{key: 150}))

    def test_short_gap_is_not_effective_rest(self):
        rules = dict(self.rules, max_work=90, transfer=[0, 0, 0], rest=31)
        with self.assertRaisesRegex(ValueError, "工时超限"):
            tri.route(self.person, [self.outward, self.request], rules)
        tri.route(self.person, [self.outward, self.request], dict(rules, rest=30))


if __name__ == "__main__":
    unittest.main()
