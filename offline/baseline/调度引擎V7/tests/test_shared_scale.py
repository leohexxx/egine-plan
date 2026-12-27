"""Replay both full-roster scales without re-running any scheduling search."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from tools import shared_scale as scale


class SharedScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("planner.multistart.solve",side_effect=AssertionError("回放不可重新求解")), \
             patch("planner.multistart.dispatch",side_effect=AssertionError("回放不可重新排人")):
            cls.summary = scale.replay()
        if not cls.summary["ok"]:
            raise AssertionError(cls.summary["errors"])

    def test_500_and_1000_unpartitioned_inputs(self):
        for n in scale.SIZES:
            r = self.summary["cases"][str(n)]
            self.assertEqual((n,5*n,2*n,4),(r["orders"],r["steps"],r["workers"],r["plans"]))
            self.assertGreater(r["prior_events"],0)
            self.assertEqual(r["prior_events"]*60,r["prior_minutes"])
            self.assertGreater(r["multitrade"],0)
            self.assertGreater(r["graded_steps"],0)
            self.assertGreater(r["dependencies"],0)
            self.assertGreater(r["required"],r["input_priority"]["P0"])
            self.assertGreater(r["grade3_mandatory_steps"],0)

    def test_all_candidates_comparison_and_coverage(self):
        for r in self.summary["cases"].values():
            if not r["verified"]:
                self.assertIn(r["status"],("unknown","timeout"))
                self.assertIsNone(r["selected"])
                self.assertIsNone(r["assigned"])
                self.assertIsNone(r["best_strategy"])
                continue
            self.assertEqual("feasible",r["status"])
            self.assertEqual(4,r["attempts"])
            options=[t for t in r["trials"] if t["accepted"]]
            self.assertEqual(r["accepted"],len(options))
            self.assertEqual(min(options,key=lambda t:t["rank"])["strategy"],r["best_strategy"])
            self.assertEqual(r["selected"]+r["deferred"],r["orders"])
            self.assertGreaterEqual(r["selected"],r["required"])
            self.assertEqual(r["input_priority"]["P0"],r["by_priority"]["P0"])
            self.assertEqual(sum(r["by_plan"].values()),r["selected"])
            self.assertEqual(0,r["grade3_minimum_shortfall"])
        self.assertEqual(self.summary["all_feasible"],all(r["verified"] for r in self.summary["cases"].values()))

    def test_real_movements_and_peak_consistency(self):
        reports = [r for r in self.summary["cases"].values() if r["verified"]]
        self.assertGreater(len(reports),0)
        for r in reports:
            self.assertGreater(r["crossed_units"],r["crossed_plants"])
            self.assertGreater(r["crossed_plants"],0)
            self.assertGreater(r["borrowed"],0)
            self.assertGreater(r["briefing_groups"],0)
            self.assertGreater(r["simultaneous_working_units"],1)
            self.assertLessEqual(r["simultaneous_working_units"],4)
            self.assertLessEqual(r["peak_occupied"],r["workers"])
            self.assertGreaterEqual(r["peak_occupied"],max(r["construction_peaks"].values()))
            self.assertEqual(r["transfer_minutes"],sum(r["transfer_by_tier"].values()))
            for k in ("equipment","unit","plant"):
                self.assertGreater(r["transfer_by_tier"][k],0)
            self.assertLessEqual(r["peak_round"],600)
            self.assertLessEqual(r["peak_24"],780)

    def test_prior_history_reassignment_or_duplicate_cannot_pass(self):
        # 仅复用保存的证据，在内存中修改，不动实际存档。
        r = next(x for x in self.summary["cases"].values() if x["verified"])
        data = scale._read(scale.TARGET/r["input"])
        result = scale._read(scale.TARGET/r["solution"])
        prior = next(e for e in result["timeline"]["events"] if e.get("category")=="日修" and e["kind"]=="work")
        before = prior["begin"]
        prior["begin"] += 1
        with self.assertRaisesRegex(ValueError,"前序"):
            scale._concurrency(data,result)
        prior["begin"] = before
        work = next(e for e in result["timeline"]["events"] if e["kind"]=="work" and e.get("category")!="日修")
        result["timeline"]["events"].append(deepcopy(work))
        with self.assertRaisesRegex(ValueError,"同时占用"):
            scale._concurrency(data,result)

    def test_stale_input_rejected_even_if_counts_match(self):
        data = scale._read(scale.TARGET/"500.input.json.gz")
        result = scale._read(scale.TARGET/"500.result.json.gz")
        data["workers"][0]["unavailable"] = [[540,1410]]
        with self.assertRaisesRegex(ValueError,"不匹配"):
            scale._summarize(500,data,result)


if __name__=="__main__":
    unittest.main()
