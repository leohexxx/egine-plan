"""四机组分时试借的真实历史班表与边界测试。"""
from copy import deepcopy
import unittest

import support84
import views84


def req(**overrides):
    values = dict(plan="J2", company="检修二部", trade="钳工", grade=1,
                  begin=840, finish=870, count=3, source="")
    values.update(overrides)
    return values


def person(result, wid):
    return next(p for p in result["eligible"] + result["rejected"] if p["worker"] == wid)


def activity(start, end):
    return dict(worker="W019", order="日修-W019", step="已排作业", category="日修", kind="work",
                trade="钳工", begin=start, finish=end, plant="冷轧", unit="酸轧",
                equipment="酸轧测试", locked=True)


class DirectSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = views84.load()
        cls.archive = views84.history()

    def setUp(self):
        self.data = deepcopy(self.base)
        self.sol = deepcopy(self.archive["v81"])
        self.w19 = next(w for w in self.data["workers"] if w["id"] == "W019")

    def query(self, **kwargs):
        return support84.query(self.data, self.sol, req(**kwargs))

    def test_w105_already_travelling_and_then_briefing(self):
        for version, n in (("v81", 4), ("v82", 9)):
            result = support84.query(self.data, self.archive[version], req())
            self.assertEqual(len(result["eligible"]), n)
            self.assertIn("转场", person(result, "W105")["reason"])
            self.assertNotIn("W105", result["recommended"])
            self.assertEqual(len(result["recommended"]), 3)
            self.assertEqual(result["shortage"], 0)
            self.assertFalse(any(p["company"] == "检修二部" for p in result["eligible"]))
        result = self.query(begin=870, finish=900)
        self.assertIn("交底", person(result, "W105")["reason"])

    def test_source_and_net_minutes(self):
        result = self.query(source="检修三部", count=10)
        self.assertEqual(len(set(result["recommended"])), 2)
        self.assertEqual(result["shortage"], 8)
        self.assertEqual({w["company"] for w in result["eligible"] + result["rejected"]}, {"检修三部"})
        item = person(result, "W004")
        # 15+15 分新转场取代原有 15 分，净增 15 分。
        self.assertEqual((item["approach"], item["onward"], item["travel"]), (15, 15, 15))
        self.assertEqual(item["overtime"], 15)

    def test_pin_donor_day_jobs_and_verify_both_travel_legs(self):
        self.w19["validity"]["钳工"] = [[0, 1000]]
        self.data["events"].extend([activity(780, 810), activity(900, 930)])
        result = person(self.query(), "W019")
        self.assertEqual((result["approach"], result["onward"], result["travel"]), (30, 30, 60))
        self.assertEqual((result["leave"], result["ready"], result["overtime"]), (810, 900, 30))
        for end1, start2, label in ((811, 900, "去程"), (810, 899, "后续")):
            self.data["events"][-2]["finish"] = end1
            self.data["events"][-1]["begin"] = start2
            self.assertRegex(person(self.query(), "W019")["reason"], f"{label}.*少 1 分")

    def test_explicit_daily_bookings_are_not_available(self):
        self.data["events"].append(activity(840, 870))
        self.assertIn("日修-W019", person(self.query(), "W019")["reason"])

    def test_certificate_unavailability_and_grade(self):
        # W019 部分时段不可用，整段释放时不计。证件覆盖的短时支援可试借。
        self.assertIn("W019", self.query()["recommended"])
        self.assertIn("证件", person(self.query(begin=870, finish=901), "W019")["reason"])
        self.assertIn("等级", person(self.query(grade=3), "W019")["reason"])
        self.w19["unavailable"] = [[869, 900]]
        self.assertIn("不可用", person(self.query(), "W019")["reason"])

    def test_query_has_no_side_effects(self):
        request = req()
        original = deepcopy((self.data, self.sol, request))
        support84.query(self.data, self.sol, request)
        self.assertEqual((self.data, self.sol, request), original)

    def test_invalid_inputs(self):
        for args in (dict(source="检修二部"), dict(source="不存在"), dict(plan="J9"),
                     dict(company="不存在"), dict(trade="未知"), dict(grade=-1), dict(grade=True),
                     dict(count=0), dict(begin=629), dict(finish=1171), dict(finish=840)):
            with self.subTest(**args), self.assertRaises(ValueError):
                self.query(**args)
        self.sol["rows"].pop()
        with self.assertRaises(ValueError):
            self.query()


if __name__ == "__main__":
    unittest.main()
