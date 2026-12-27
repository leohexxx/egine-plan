"""第 1–3、19、71–73、77–80、84–92、105、110 题的测算单元测试。"""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from planner.forecast import forecast


def example():
    sample = Path(__file__).resolve().parents[1] / "examples" / "forecast.json"
    return json.loads(sample.read_text(encoding="utf-8"))


def many_orders(periodic, restored):
    """复现 140 个周期候选、10 项恢复估计，已开 120+6 张的访谈例。"""
    plan = dict(plan="A", unit="a", type="M", date="2026-06-22", window=960,
                category="定修", scale=dict(orders=150), orders=[])
    data = dict(as_of="2026-06-09", plans=[plan], standards=[],
                history=[dict(plan="prior", unit="a", type="M", category="定修",
                              date="2026-05-22", restoration=10)])
    for i in range(max(140, periodic)):
        data["standards"].append(dict(id=f"S{i}", unit="a", category="定修", kind="周期",
                                      cycle_days=31, last_done="2026-05-22"))
        if i < periodic:
            plan["orders"].append(dict(id=f"O{i}", standard=f"S{i}", priority="P0"))
    for i in range(restored):
        data["standards"].append(dict(id=f"R{i}", unit="a", category="定修", kind="恢复"))
        plan["orders"].append(dict(id=f"F{i}", standard=f"R{i}", priority="P1"))
    return data


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.a, self.b, self.annual, self.daily = self.data["plans"]

    def row(self, plan="A06"):
        return forecast(self.data)["plans"][plan]

    def test_q01_read_only_confirmed_plan(self):
        saved = deepcopy(self.data)
        response = forecast(self.data)
        self.assertEqual(response, json.loads(json.dumps(response)))
        self.assertEqual("2026-06-25", response["plans"]["A06"]["date"])
        self.assertEqual("2026-06-18", response["simulation"]["A06"]["date"])
        self.assertEqual(saved, self.data)
        self.a["changes"] = [dict(effective="2026-06-15", date="2026-07-01")]
        with self.assertRaisesRegex(ValueError, "生效日"):
            forecast(self.data)

    def test_q02_unique_ids_and_units(self):
        self.assertEqual(2, self.row()["actual_count"])
        self.assertEqual(1, self.row("B06")["actual_count"])
        self.b["orders"][0].update(standard="S01")
        self.assertFalse(self.row("B06")["usable"])
        self.data["plans"].append(deepcopy(self.a))
        with self.assertRaisesRegex(ValueError, "plan 重复"):
            forecast(self.data)

    def test_q03_versioned_standard_and_duplicate_rejection(self):
        nxt = dict(self.a, date="2026-06-27", plan="A07",
                   orders=[dict(self.a["orders"][0], id="O11", version="v3")])
        del nxt["proposal"]
        self.data["plans"].append(nxt)
        self.assertEqual("v2", self.row()["orders"][0]["version"])
        self.assertEqual("v3", self.row("A07")["orders"][0]["version"])
        nxt["orders"][0]["standard"] = "unknown"
        self.assertFalse(self.row("A07")["usable"])
        self.a["orders"].append(dict(self.a["orders"][0], id="O99"))
        with self.assertRaisesRegex(ValueError, "重复开单"):
            forecast(self.data)

    def test_q84_opening_and_classification(self):
        self.assertEqual("2026-10-31", self.row("A12")["opening"])
        self.annual["date"] = "2026-08-31"
        self.assertEqual("2026-06-30", self.row("A12")["opening"])
        self.data["as_of"] = "2026-08-30"
        self.assertEqual("预测", self.row("A12")["phase"])
        self.annual["actual_only"] = True
        self.assertEqual("实单", self.row("A12")["phase"])
        self.a.pop("proposal")
        self.a["orders"].append(dict(id="X", standard="D04", priority="P1"))
        self.assertFalse(self.row()["usable"])
        self.a["orders"][-1]["approved_exception"] = True
        self.assertTrue(self.row()["usable"])
        self.annual["orders"] = [dict(id="A", standard="R01", priority="P0")]
        self.assertFalse(self.row("A12")["usable"])

    def test_q85_day_plan_weekly_snapshot_and_adjustment(self):
        daily = self.row("D01")
        self.assertEqual("2026-06-04", daily["opening"])
        self.assertEqual([], daily["notes"])
        self.daily["finalized_at"] = "2026-06-04"
        self.daily["orders"][0]["active"] = False
        self.assertTrue(self.row("D01")["notes"])
        self.assertEqual(0, self.row("D01")["demand_count"])

    def test_q85_only_last_actual_resets_cycle(self):
        before = self.row()["cycles"][0]
        self.assertEqual(("2026-06-01", "2026-06-30"), (before["due"], before["latest"]))
        self.a["orders"][0]["active"] = False
        withdrawn = self.row()["cycles"][0]
        self.assertEqual(before["due"], withdrawn["due"])
        self.assertIsNone(withdrawn["actual"])
        self.data["standards"][0]["last_done"] = "2026-05-08"
        self.assertEqual("2026-06-07", self.row()["cycles"][0]["due"])
        self.data["standards"][0]["last_done"] = "2026-06-09"
        with self.assertRaisesRegex(ValueError, "实际实施日"):
            forecast(self.data)

    def test_q85_carry_near_and_early_cutoff(self):
        s = self.data["standards"][1]
        self.assertEqual(["S02"], self.row()["periodic_candidates"])
        self.data["near_days"] = 0
        self.assertEqual([], self.row()["periodic_candidates"])
        s["carry"] = True
        self.assertEqual(["S02"], self.row()["periodic_candidates"])
        s["cycle_days"] = 56  # 停机日恰好提前半个周期
        self.assertEqual([], self.row()["periodic_candidates"])
        self.data["boundary_inclusive"] = True
        self.assertEqual(["S02"], self.row()["periodic_candidates"])
        s["earliest"] = "2026-06-26"
        self.assertEqual([], self.row()["periodic_candidates"])

    def test_q86_scale_is_advisory_and_history_is_grouped(self):
        r = self.row()["reference"]
        self.assertEqual((5.5, 3, 2), (r["seasonal_order_mean"], r["seasonal_staff_mean"],
                                      r["restoration_mean"]))
        self.data["history"][0]["date"] = "2026-03-15"
        self.assertEqual(6, self.row()["reference"]["seasonal_order_mean"])
        many = forecast(many_orders(143, 12))["plans"]["A"]
        self.assertEqual((155, 5), (many["actual_count"], many["reference"]["actual_minus_expected"]))
        self.assertTrue(many["usable"])

    def test_q86_annual_frequency(self):
        extra = dict(self.annual, plan="A13", date="2026-11-01")
        self.data["plans"].append(extra)
        self.assertFalse(self.row("A12")["usable"])
        self.assertFalse(self.row("A13")["usable"])
        extra["date"] = "2027-01-01"
        self.assertTrue(self.row("A12")["usable"])
        extra.update(date="2026-11-01", unit="酸轧B")
        self.assertTrue(self.row("A13")["usable"])

    def test_q86_machine_calendar_separate_from_project(self):
        self.assertEqual("2026-06-15", self.row()["reference"]["type_due"])
        self.assertEqual("2026-06-01", self.row()["cycles"][0]["due"])
        y = self.row("A12")
        self.assertEqual(["Y01"], y["periodic_candidates"])
        self.assertEqual("2026-12-31", y["cycles"][0]["due"])
        self.data["standards"][-2]["cycle_days"] = 365
        with self.assertRaisesRegex(ValueError, "项目周期"):
            forecast(self.data)

    def test_q87_longer_maintenance_retains_short_plan_orders(self):
        longer = dict(plan="long", unit="酸轧A", type="A20", category="定修",
                      date=self.a["date"], start_minute=480, window=1200)
        self.data["plans"].append(longer)
        r = self.row()
        self.assertEqual("long", r["covered_by"])
        self.assertEqual(2, r["actual_count"])
        self.assertIsNone(r["demand_count"])
        self.assertTrue(self.row("long")["usable"])
        longer["window"] = self.a["window"]
        self.assertFalse(self.row("long")["usable"])
        longer.update(date="2026-06-26", start_minute=0)
        self.assertTrue(self.row()["usable"])  # 相邻半开时段无交叠

    def test_q88_history_range_advisory_explicit_limits_binding(self):
        self.assertEqual(41, self.row()["gaps"]["previous"])
        self.assertTrue(any("参考" in note for note in self.row()["notes"]))
        self.assertTrue(self.row()["usable"])
        self.a["limits"]["max_interval_days"] = 40
        self.assertFalse(self.row()["usable"])
        self.a["limits"] = dict(locked=True)
        self.assertFalse(forecast(self.data)["simulation"]["A06"]["usable"])
        self.a["limits"] = dict(earliest="2026-06-19")
        self.assertFalse(forecast(self.data)["simulation"]["A06"]["usable"])
        self.assertTrue(self.row()["usable"])

    def test_q89_forecast_recalculated_before_cutover(self):
        self.a["changes"] = [dict(effective="2026-06-05", date="2026-06-23")]
        self.assertEqual([], self.row()["periodic_candidates"])
        self.assertEqual("预测", self.row()["phase"])
        self.a["changes"][0]["date"] = "2026-06-25"
        self.assertEqual(["S02"], self.row()["periodic_candidates"])
        r = forecast(many_orders(120, 12))["plans"]["A"]
        self.assertEqual((0, 152), (r["restoration_remaining"], r["demand_count"]))

    def test_q90_calendar_holiday_and_weekend_makeup(self):
        self.assertEqual("2026-06-13", self.row()["opening"])
        self.data["calendar"]["makeup"] = []
        self.assertEqual("2026-06-12", self.row()["opening"])
        self.data["calendar"]["weekdays"] = []
        with self.assertRaisesRegex(ValueError, "工作日"):
            forecast(self.data)

    def test_q90_exact_cutover_and_rolling_substitution(self):
        data = many_orders(120, 6)
        r = forecast(data)["plans"]["A"]
        self.assertEqual(20, len(r["periodic_candidates"]))
        self.assertEqual((126, 4, 150), (r["actual_count"], r["restoration_remaining"], r["demand_count"]))
        data["as_of"] = "2026-06-10"
        r = forecast(data)["plans"]["A"]
        self.assertEqual(([], 0, 126), (r["periodic_candidates"], r["restoration_remaining"], r["demand_count"]))

    def test_q91_order_identity_retained_during_move(self):
        before = self.row()["orders"]
        self.assertEqual([], self.row()["released"])
        self.a["changes"] = [dict(effective="2026-06-04", date="2026-06-27")]
        self.assertEqual(before, self.row()["orders"])
        self.assertEqual([["2026-06-25T08:00", "2026-06-26T00:00"]], self.row()["released"])

    def test_q92_trial_cross_month_vs_cancellation(self):
        data = many_orders(120, 6)
        plan = data["plans"][0]
        data["as_of"] = "2026-06-11"
        plan["proposal"] = dict(date="2026-07-01")
        rows = forecast(data)
        trial = rows["simulation"]["A"]
        self.assertEqual(("2026-07-01", 126), (trial["date"], trial["demand_count"]))
        self.assertEqual([], rows["plans"]["A"]["released"])
        self.assertEqual(1, len(trial["released"]))
        plan.pop("proposal")
        plan["changes"] = [dict(effective="2026-06-11", cancelled=True)]
        r = forecast(data)["plans"]["A"]
        self.assertEqual(("撤销", 126, None), (r["phase"], r["actual_count"], r["demand_count"]))
        self.assertEqual(1, len(r["released"]))
        plan["changes"].append(dict(effective="2026-06-11", date="2026-07-01"))
        with self.assertRaisesRegex(ValueError, "撤销"):
            forecast(data)

    def test_q92_release_only_future_interval(self):
        self.daily["date"] = self.data["as_of"]
        self.daily["changes"] = [dict(effective=self.data["as_of"], effective_minute=540, cancelled=True)]
        self.assertEqual([["2026-06-08T09:00", "2026-06-08T10:00"]], self.row("D01")["released"])
        self.daily["changes"][0]["effective_minute"] = 620
        self.assertEqual([], self.row("D01")["released"])

    def test_q105_late_or_unknown_following_window_flags_risk(self):
        r = self.row()
        self.assertEqual("P2", r["orders"][0]["priority"])
        self.assertEqual("可能超周期", r["deferral_checks"][0]["status"])
        self.a["orders"][0]["next_window"] = "2026-06-30"
        self.assertEqual("未超最晚期限", self.row()["deferral_checks"][0]["status"])
        self.a["orders"][0].pop("next_window")
        self.assertEqual("下次窗口未知", self.row()["deferral_checks"][0]["status"])
        self.data["plans"].append(dict(unit=self.a["unit"], type=self.a["type"], plan="next",
                                       category="定修", date="2026-07-20", window=960))
        self.assertEqual("可能超周期", self.row()["deferral_checks"][0]["status"])
        self.data["standards"][0]["latest"] = "2026-06-24"
        self.assertFalse(self.row()["usable"])
        self.data["standards"][0].pop("last_done")
        self.assertFalse(self.row()["usable"])  # 缺实绩也不得绕过明示限制

    def test_q105_move_does_not_treat_old_next_date_as_safe(self):
        self.a.pop("proposal")
        self.a["orders"][0]["next_window"] = "2026-06-27"
        self.a["changes"] = [dict(effective="2026-06-04", date="2026-06-28")]
        r = self.row()
        self.assertEqual("下次窗口未知", r["deferral_checks"][0]["status"])
        self.assertTrue(any("未晚于" in n for n in r["notes"]))

    def test_q110_cutover_sticks_when_retimed_then_orders_change(self):
        data = many_orders(120, 6)
        data["as_of"] = "2026-06-10"
        plan = data["plans"][0]
        plan["changes"] = [dict(effective=data["as_of"], date="2026-06-18")]
        self.assertEqual(126, forecast(data)["plans"]["A"]["demand_count"])
        plan["changes"].append(dict(effective=data["as_of"], date="2026-07-01"))
        self.assertEqual(126, forecast(data)["plans"]["A"]["demand_count"])
        plan["orders"][0]["active"] = False
        for i in (120, 121):
            plan["orders"].append(dict(id=f"O{i}", standard=f"S{i}", priority="P1"))
        self.assertEqual(127, forecast(data)["plans"]["A"]["demand_count"])
        data["plans"][0].update(changes=[], actual_only=True, date="2026-07-01")
        self.assertEqual(127, forecast(data)["plans"]["A"]["demand_count"])
        data["plans"][0]["actual_only"] = False
        self.assertNotEqual("实单", forecast(data)["plans"]["A"]["phase"])


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.scans = self.data["scans"]

    def experience(self):
        return forecast(self.data)["experience"]

    def test_q19_phone_lookup_and_unknown_order(self):
        self.assertEqual(1, self.experience()["people"]["W01"]["R01"]["visits"])
        self.scans[0]["worker"] = "W02"
        with self.assertRaisesRegex(ValueError, "手机号"):
            forecast(self.data)
        self.scans[0].pop("worker")
        self.scans[0]["order"] = "X"
        with self.assertRaisesRegex(ValueError, "单号"):
            forecast(self.data)

    def test_q71_separate_day_and_project_completion(self):
        o = self.experience()["orders"]["R05"]
        self.assertEqual(["W01", "W02", "W03"], o["workers"])
        self.assertEqual(["2026-05-15"], o["day_ends"])
        self.assertEqual("2026-05-16", o["project_end"])
        self.scans.pop()
        self.assertIsNone(self.experience()["orders"]["R05"]["project_end"])

    def test_q72_two_orders_same_day_no_double_credit(self):
        base = self.experience()
        self.assertEqual({"S02", "R01"}, set(base["people"]["W01"]))
        self.scans.append(self.scans[0])
        self.assertEqual(base, self.experience())
        self.assertEqual({"A05": 3}, base["plan_headcount"])

    def test_q73_no_hours_from_scan_or_future_entries(self):
        self.assertEqual({"visits", "days"}, set(self.experience()["people"]["W01"]["R01"]))
        original = self.experience()
        self.scans.append(dict(date="2026-06-09", event="start", order="O04", worker="W02"))
        self.assertEqual(original, self.experience())
        self.scans.append(dict(date="2026-05-17", event="start", order="R05", worker="W01"))
        with self.assertRaisesRegex(ValueError, "完工后"):
            forecast(self.data)

    def test_q77_q78_no_invented_personal_history(self):
        self.data["workers"].append(dict(id="W04", team="甲"))
        profile = self.experience()
        self.assertIn("R01", profile["teams"]["甲"])
        self.assertNotIn("W04", profile["people"])
        self.assertNotIn("S02", profile["people"]["W02"])
        self.assertEqual([], profile["profiles"]["W04"]["history"])
        self.assertEqual(["R01", "S02"], profile["profiles"]["W04"]["team_history"])

    def test_q79_team_is_worker_affiliation(self):
        self.data["scan_orders"][0]["team"] = "甲"
        teams = self.experience()["teams"]
        self.assertEqual(2, teams["甲"]["R01"]["visits"])
        self.assertEqual(1, teams["乙"]["R01"]["visits"])
        self.assertNotIn("S02", teams["乙"])

    def test_q80_visits_and_days_across_orders(self):
        self.scans.append(dict(date="2026-05-14", event="start", order="R05", worker="W01"))
        self.assertEqual(dict(visits=1, days=3), self.experience()["people"]["W01"]["R01"])
        self.assertEqual(dict(visits=2, days=4), self.experience()["teams"]["甲"]["R01"])
        self.data["scan_orders"].append(dict(id="R04", plan="A04", standard="R01"))
        self.scans.append(dict(date="2026-04-15", event="start", order="R04", worker="W01"))
        self.assertEqual(dict(visits=2, days=4), self.experience()["people"]["W01"]["R01"])


if __name__ == "__main__":
    unittest.main()
