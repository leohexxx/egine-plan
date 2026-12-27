"""Regression tests for agreement between the short-shift solvers and independent checker."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.exact import optimize
from planner.fixed import gaps, solve_fixed
from planner.heuristics import heuristic
from planner.verify import check_schedule


def tiny():
    return dict(window=60, delivery=0, restart=0, tick=30,
                orders=[dict(id="A", standard="SA", priority="P0", steps=[
                    dict(id="1", minutes=30, start=1, end=2, crew={"焊": 1}),
                    dict(id="2", minutes=30, start=2, end=3, crew={"焊": 1})])],
                workers=[dict(id="X", trades={"焊": 1})])


class ShortShiftAudit(unittest.TestCase):
    def test_raw_default_schedule_checks_without_explicit_availability(self):
        data = tiny()
        for rows in (optimize(data)["primary"], heuristic(data)):
            self.assertEqual(check_schedule(data, rows), [])

    def test_raw_absence_and_busy_are_not_available(self):
        for key in ("busy", "unavailable"):
            data = tiny()
            rows = optimize(data)["primary"]
            data["workers"][0].update(available=[[0, 60]], **{key: [[15, 45]]})
            with self.subTest(key=key):
                self.assertTrue(check_schedule(data, rows))
                self.assertEqual(optimize(data)["status"], "infeasible")
                self.assertIsNone(heuristic(data))

    def test_fixed_preserves_reported_priority(self):
        data = tiny()
        data["orders"][0]["priority"] = "P2"
        original = deepcopy(data)
        for mode in ("time", "people", "overtime"):
            with self.subTest(mode=mode):
                result = solve_fixed(data, mode)
                self.assertEqual(result["primary"]["p2"], 1)
                self.assertEqual(result["balanced"]["p2"], 1)
        self.assertEqual(data, original)

    def test_different_qualification_windows_break_worker_symmetry(self):
        data = tiny()
        data["workers"] = [dict(id=key, trades={"焊": 1}, available=[[0, 60]],
                                simulated=True, validity={"焊": [[0, expiry]]})
                           for key, expiry in [("早到期", 30), ("全段有效", 60)]]
        result = solve_fixed(data, "support")
        for key in ("primary", "balanced"):
            self.assertEqual(result[key]["added"], 1)
            self.assertEqual(set(result[key]["support"]), {"全段有效"})
            self.assertEqual(result[key]["added_minutes"], 60)

    def test_gaps_normalizes_wait_and_infers_default_availability(self):
        data = tiny()
        data["orders"][0]["steps"][1].pop("crew")
        data["orders"][0]["steps"][1]["kind"] = "wait"
        data["gap_options"] = dict(max_window=120, support_available=[[0, 60]])
        original = deepcopy(data)
        for tier in gaps(data)["tiers"]:
            self.assertEqual(tier["normal"]["extension"], 0)
            self.assertEqual(tier["support"]["primary"]["added"], 0)
        self.assertEqual(data, original)

    def test_precedence_omission_is_not_a_free_start(self):
        data = tiny()
        data["orders"][0]["requires"] = [dict(at=1, order="未开", node=4)]
        self.assertEqual(optimize(data)["status"], "invalid")
        with self.assertRaisesRegex(ValueError, "前置"):
            heuristic(data)

    def test_non_grid_duration_is_never_silently_shortened(self):
        data = tiny()
        data["orders"][0]["steps"][0]["minutes"] = 45
        self.assertEqual(optimize(data)["status"], "invalid")
        with self.assertRaisesRegex(ValueError, "工时"):
            heuristic(data)

    def test_empty_wait_crew_is_optional(self):
        data = tiny()
        s = data["orders"][0]["steps"][0]
        del s["crew"]
        s["kind"] = "wait"
        for rows in (optimize(data)["primary"], heuristic(data)):
            self.assertEqual(rows[0]["crew"], {})
            self.assertEqual(check_schedule(data, rows), [])

    def test_support_limit_rejects_negative_count(self):
        data = tiny()
        data["gap_options"] = dict(max_window=120, support_available=[[0, 60]], support_limit=-1)
        with self.assertRaisesRegex(ValueError, "增援"):
            gaps(data)


def linked_support():
    data = tiny()
    s2 = data["orders"][0]["steps"].pop()
    data["orders"].append(dict(id="B", standard="SB", priority="P0", steps=[s2],
                               requires=[dict(at=2, order="A", node=2)]))
    data.update(workers=[], start_minute=480, plant="厂", unit="机组", equipment="同地",
                rules=dict(max_work=60, rest=30, rolling=90, transfer=[10, 20, 30],
                           handover=15, night=[[0, 360], [1320, 1440]]),
                gap_options=dict(max_window=90, support_available=[[0, 60]], support_limit=2))
    return data


class IndividualHoursAudit(unittest.TestCase):
    def test_one_support_id_for_two_orders_and_absolute_timeline(self):
        data = linked_support()
        original = deepcopy(data)
        trial = gaps(data)["tiers"][0]["support"]
        self.assertEqual(trial["hours_status"], "verified")
        primary = trial["primary"]
        self.assertEqual((primary["added"], primary["added_minutes"]), (1, 60))
        wid, = primary["support"]
        self.assertEqual([p["order"] for p in primary["support"][wid]["periods"]], ["A", "B"])
        timeline = primary["timeline"]
        self.assertEqual(timeline["workers"][wid]["peak_round"], 60)
        self.assertEqual([(e["begin"], e["finish"]) for e in timeline["events"]],
                         [(480, 510), (510, 540)])
        self.assertEqual(data, original)

    def test_rejected_simulated_schedule_cannot_imply_no_solution_or_zero_shortage(self):
        data = linked_support()
        for field, error in [("max_work", "MAX_WORK"), ("rolling", "ROLLING_24")]:
            with self.subTest(field=field):
                case = deepcopy(data)
                case["rules"][field] = 30
                trial = gaps(case)["tiers"][0]["support"]
                self.assertEqual((trial["status"], trial["hours_status"]), ("unknown", "failed"))
                self.assertIn(error, str(trial["audit_issues"]))
                for key in ("primary", "extension", "balanced", "added"):
                    self.assertNotIn(key, trial)

    def test_rejected_real_schedule_filters_all_modes(self):
        data = linked_support()
        data["workers"] = tiny()["workers"]
        data["rules"]["max_work"] = 45
        for mode in ("time", "people", "overtime", "support"):
            with self.subTest(mode=mode):
                outcome = solve_fixed(data, mode)
                self.assertEqual(outcome["status"], "unknown")
                self.assertNotIn("primary", outcome)
                self.assertIn("MAX_WORK", str(outcome["audit_issues"]))
        for label in ("support", "normal", "adjusted"):
            trial = gaps(data)["tiers"][0][label]
            self.assertEqual(trial["hours_status"], "failed")
            self.assertNotIn("extension", trial)

    def test_unconfigured_and_missing_location_are_distinct(self):
        data = linked_support()
        data.pop("equipment")
        trial = gaps(data)["tiers"][0]["support"]
        self.assertEqual((trial["status"], trial["hours_status"]), ("unknown", "review"))
        self.assertNotIn("primary", trial)
        del data["rules"]
        trial = gaps(data)["tiers"][0]["support"]
        self.assertEqual(trial["hours_status"], "not_checked")
        self.assertFalse(trial["primary"]["timeline"]["checked"])
        self.assertIn("未核验", trial["hours_note"])

    def test_balanced_cannot_publish_person_who_would_work_at_night(self):
        data = linked_support()
        data.update(workers=[dict(id="X", trades={"焊": 1}, available=[[0, 60]]),
                             dict(id="Y", trades={"焊": 1}, available=[[60, 120]],
                                  history=["SA", "SB"])], window=120, allow_night=False)
        data["rules"]["night"] = [[540, 600]]
        result = solve_fixed(data, mode="time", tolerance=60)
        self.assertEqual(result["hours_status"], "verified")
        self.assertEqual(result["balanced_status"], "primary_fallback")
        self.assertEqual(result["primary"], result["balanced"])
        self.assertIn("NIGHT", str(result["balanced_audit"]["audit_issues"]))

    def test_all_nine_gap_scenarios_verified(self):
        sample = Path(__file__).resolve().parents[1] / "examples" / "gaps.json"
        data = json.loads(sample.read_text("utf-8"))
        result = gaps(data)
        self.assertEqual(len(result["tiers"]), 3)
        for tier in result["tiers"]:
            for scenario in ("support", "normal", "adjusted"):
                trial = tier[scenario]
                self.assertEqual(trial["hours_status"], "verified")
                self.assertTrue(trial["primary"]["timeline"]["ok"])


if __name__ == "__main__":
    unittest.main()
