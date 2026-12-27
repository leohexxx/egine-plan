"""Large deterministic joint-dispatch witnesses and small adversarial replays."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from tools import large_joint as lj


class LargeJointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = lj.generate(20)
        cls.witness = lj.search(cls.case)

    def test_q98_dispatch_calls_only_repair_conflicts(self):
        case = deepcopy(self.case)
        with patch.object(lj, "dispatch", wraps=lj.dispatch) as invoked:
            result = lj.search(case)
        self.assertEqual(case, self.case)
        self.assertEqual(invoked.call_count, 5)
        self.assertEqual(result["summary"]["conflict_pairs"], 1)
        self.assertTrue(result["groups"][0]["initial_accepted"])
        self.assertIn("OVERLAP", str(result["groups"][1]["initial_errors"]))
        self.assertTrue(result["summary"]["verified"])
        self.assertFalse(result["summary"]["optimality_proven"])

    def test_q113_replay_saved_500_and_1000_globally(self):
        report = json.loads((lj.TARGET/"summary.json").read_text(encoding="utf8"))
        self.assertEqual([c["orders"] for c in report["cases"]], [500,1000])
        self.assertEqual(report["processes"], 1)
        for summary in report["cases"]:
            n = summary["orders"]
            with self.subTest(n=n):
                case = json.loads((lj.TARGET/summary["input"]).read_text(encoding="utf8"))
                witness = json.loads((lj.TARGET/summary["solution"]).read_text(encoding="utf8"))
                self.assertEqual(case, lj.generate(n))
                self.assertEqual(witness["summary"], summary)
                self.assertEqual(summary["workers"], n*2)
                self.assertEqual(summary["steps"], n*5)
                self.assertEqual(summary["plans"], 4)
                self.assertEqual(summary["dispatch_calls"], n//5 + summary["conflict_pairs"])
                self.assertTrue(0 < summary["conflict_pairs"] < n//10)
                self.assertEqual(sum(len(p["orders"]) for p in case["plans"]), n)
                self.assertEqual(len(case["events"]), n//5)
                checked = lj.audit(case, witness["rows"], witness["briefings"])
                self.assertTrue(checked["ok"], checked["errors"][:1])
                totals = checked["timeline"]["totals"]
                for field in ("transfer","overtime","night","briefing"):
                    self.assertGreater(totals[field], 0)
                    self.assertEqual(summary[field+"_minutes"], totals[field])
                self.assertEqual(checked["splits"], summary["splits"])
                self.assertGreater(checked["splits"], 0)
                self.assertEqual(checked["replacements"], summary["replacements"])
                self.assertGreater(checked["replacements"], 0)
                self.assertEqual(len(witness["briefings"]), n//5)
                self.assertFalse(checked["timeline"]["warnings"])
                self.assertEqual(summary["peak_work"], max(w["peak_round"] for w in
                                 checked["timeline"]["workers"].values()))

    def test_q28_historical_work_raises_rolling_peak(self):
        row = self.case["events"][0]
        wid = row["worker"]
        before = lj.audit(self.case, self.witness["rows"], self.witness["briefings"])
        after = lj.audit(dict(self.case, events=self.case["events"][1:]),
                         self.witness["rows"], self.witness["briefings"])
        delta = (before["timeline"]["workers"][wid]["peak_24"]
                 - after["timeline"]["workers"][wid]["peak_24"])
        self.assertEqual(delta, row["finish"]-row["begin"])
        forbidden = lj._negative_checks(self.case, self.witness)
        self.assertIn("MAX_WORK", str(forbidden["over_limit"]))
        self.assertIn("交底", str(forbidden["missing_briefing"]))

    def test_q35_split_and_handover_cannot_be_revoked_after_solving(self):
        case = deepcopy(self.case)
        for p in case["plans"]:
            for o in p["orders"]:
                if o["id"].endswith("C"):
                    o["steps"][0]["split"] = False
                if o["id"].endswith("D"):
                    o["steps"][0]["change"] = False
        result = lj.audit(case, self.witness["rows"], self.witness["briefings"])
        self.assertIn("非法拆分", str(result["errors"]))
        self.assertIn("禁止换人", str(result["errors"]))

    def test_q39_transfer_and_qualification_mutations_rejected(self):
        case = deepcopy(self.case)
        case["rules"]["transfer"] = [15,30,61]
        for w in case["workers"]:
            if w["id"].endswith("共享"):
                w["validity"] = {"无损检测":[[420,779]]}
        errors = lj.audit(case, self.witness["rows"], self.witness["briefings"])["errors"]
        self.assertIn("资格", str(errors))
        # Check travel separately. Ineligible people are intentionally omitted from
        # reconstructed timelines, so a simultaneous expiry can mask their travel.
        case["workers"] = self.case["workers"]
        errors = lj.audit(case, self.witness["rows"], self.witness["briefings"])["errors"]
        self.assertIn("OVERLAP", str(errors))

    def test_q113_all_requested_including_optional_and_group_membership(self):
        rows = [r for r in self.witness["rows"] if not r["order"].endswith("E")]
        result = lj.audit(self.case, rows, self.witness["briefings"])
        self.assertFalse(result["ok"])
        self.assertIn("固定清单", str(result["errors"]))
        forged = deepcopy(self.witness["rows"])
        row = next(r for r in forged if r["order"] == "G001-1C" and r["step"] == "2")
        row["crew"]["无损检测"] = ["G002-共享"]
        result = lj.audit(self.case, forged, self.witness["briefings"])
        self.assertIn("责任组外", str(result["errors"]))

    def test_late_release_does_not_emit_partial_witness(self):
        case = lj.generate(10)
        job = next(o for p in case["plans"] for o in p["orders"] if o["id"] == "G001-2C")
        job["steps"][0]["earliest"] = 780
        with self.assertRaisesRegex(ValueError, "未覆盖全部清单"):
            lj.search(case)


if __name__ == "__main__":
    unittest.main()
