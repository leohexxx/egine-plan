"""Read-only blast-furnace replay and small in-memory negative edits."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from planner import multistart
from planner.coordination import signature
from planner.dispatch import validate_dispatch
from tools import furnace_probe as furnace


class FurnaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("planner.multistart.solve",side_effect=AssertionError("回放不可重新求解")), \
             patch("planner.dispatch.Builder._try_step",side_effect=AssertionError("回放不可重新派人")):
            cls.report = furnace.replay()
        if not cls.report["ok"]:
            raise AssertionError(cls.report["errors"])

    def test_same_roster_and_network_only_end_time_changed(self):
        shorter = furnace.generate(16)
        longer = furnace.generate(20)
        self.assertEqual(960,shorter["plans"][0]["window"])
        self.assertEqual(1200,longer["plans"][0]["window"])
        shorter["plans"][0]["window"]+=240
        self.assertEqual(shorter,longer)
        for h,case in self.report["cases"].items():
            self.assertEqual([1,500,2500,700],[case[k] for k in ("plans","orders","steps","workers")])
            self.assertGreater(case["prior_events"],0)
            self.assertGreater(case["multitrade"],0)
            self.assertGreater(case["dependencies"],0)
            self.assertGreater(case["required"],case["priorities"]["P0"])
            expected = signature(furnace.generate(int(h)))
            for profile in ("original","release"):
                result = furnace._read(furnace.TARGET/case[profile]["solution"])
                self.assertEqual(expected,result["input_signature"])

    def test_first_failure_is_conditional_not_global(self):
        self.assertFalse(self.report["original_all_feasible"])
        self.assertTrue(self.report["release_all_feasible"])
        for r in self.report["cases"].values():
            self.assertEqual("unknown",r["original"]["status"])
            self.assertIsNone(r["original"]["selected"])
            self.assertIsNone(r["original"]["first_seconds"])
            self.assertEqual(4,r["original"]["attempts"])
            trace = r["first_block"]
            self.assertEqual("高炉-85",trace["order"])
            self.assertEqual({510},set(trace["groups"].values()))
            clocks = trace["bounds"]["电工"]
            self.assertEqual(0,clocks["can_work_after_ready_at_most"])
            self.assertLessEqual(clocks["last_finish"],trace["earliest"])
            self.assertGreater(clocks["can_brief_at_most"],0)

    def test_release_first_and_best_verified_with_all_original_rules(self):
        for r in self.report["cases"].values():
            plan = r["release"]
            self.assertTrue(plan["verified"])
            self.assertEqual("feasible",plan["status"])
            self.assertEqual(4,plan["attempts"])
            self.assertGreater(plan["first_seconds"],0)
            self.assertLessEqual(plan["first_seconds"],plan["seconds"])
            self.assertGreaterEqual(plan["first_selected"],r["required"])
            self.assertEqual(r["priorities"]["P0"],plan["by_priority"]["P0"])
            self.assertEqual(500,plan["selected"]+len(plan["deferred"]))
            self.assertEqual({510,780},set(plan["groups"].values()))
            self.assertLessEqual(plan["peak_round"],600)
            self.assertLessEqual(plan["peak_24"],780)
            self.assertLessEqual(plan["assigned"],700)
            self.assertEqual(1,plan["simultaneous_working_units"])
            for kind in ("plant","unit","equipment"):
                self.assertGreater(plan["transfer_counts"][kind],0)
            self.assertLessEqual(plan["resume_minute"],480+r["hours"]*60)

    def test_broken_briefing_and_expired_worker_cannot_pass(self):
        case = furnace.generate(16)
        first = furnace._read(furnace.TARGET/"16h.release.first.json.gz")
        altered = deepcopy(first["briefings"])
        evening = next(b for b in altered if b["begin"]==780)
        evening["workers"].pop()
        self.assertFalse(validate_dispatch(case,first["rows"],altered)["ok"])
        work = next(r for r in first["rows"] if "焊工" in r["crew"])
        worker = next(w for w in case["workers"] if w["id"]==work["crew"]["焊工"][0])
        worker["validity"]["焊工"] = [[0,work["begin"]]]
        check = validate_dispatch(case,first["rows"],first["briefings"])
        self.assertFalse(check["ok"])
        self.assertIn("资格",str(check["errors"]))

    def test_changed_window_and_forged_first_result_rejected(self):
        first = furnace._read(furnace.TARGET/"16h.release.first.json.gz")
        self.assertFalse(multistart.replay(furnace.generate(20),first)["ok"])
        first["selected"].pop()
        self.assertFalse(multistart.replay(furnace.generate(16),first)["ok"])


if __name__=="__main__":
    unittest.main()
