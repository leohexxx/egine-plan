"""大规模合成输入的覆盖、复核与反例。无需运行求解器，不写结果文件。"""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from planner.dispatch import validate_dispatch
from tools.extended_cases import make_case, construct, verify, _stats, _counterexamples


class ExtendedTests(unittest.TestCase):
    def validate_case(self, code):
        case = make_case(code)
        rows = construct(case)
        checked = verify(case, rows)
        self.assertTrue(checked["verified"], checked["errors"][:3] + checked["warnings"][:3])
        s = _stats(case, rows, checked)
        self.assertEqual(5 * s["orders"], s["steps"])
        self.assertEqual(s["steps"], s["scheduled_rows"])
        self.assertTrue(all(p["resume"] <= p["deadline"] for p in s["plans"]))
        self.assertLessEqual(s["peak_round"], case["rules"]["max_work"])
        self.assertLessEqual(s["peak_24"], case["rules"]["rolling"])
        self.assertEqual(s["totals"]["total"], s["totals"]["work"] + s["totals"]["transfer"])
        self.assertEqual(s["totals"]["total"], s["totals"]["normal"] + s["totals"]["overtime"])
        return s

    def test_q98_t05_eight_day_headcounts(self):
        s = self.validate_case("T05")
        self.assertEqual(2160, s["orders"])
        self.assertEqual([450] * 8, s["daily"])
        self.assertEqual(450, s["participants"])
        self.assertGreater(s["totals"]["night"], 0)
        self.assertEqual({"equipment"}, set(s["transfer_minutes"]))

    def test_q98_t06_four_simultaneous_units(self):
        s = self.validate_case("T06")
        self.assertEqual([340, 160, 140, 120], [p["orders"] for p in s["plans"]])
        self.assertEqual((2000, 1900), (s["pool"], s["participants"]))
        self.assertEqual({"plant", "unit", "equipment"}, set(s["transfer_minutes"]))
        self.assertGreater(sum(p["people"] for p in s["plans"]), s["participants"])

    def test_q98_t07_twelve_simultaneous_units(self):
        s = self.validate_case("T07")
        self.assertEqual(12, len(s["plans"]))
        self.assertEqual((2000, 1980), (s["pool"], s["participants"]))
        self.assertEqual(s["participants"], s["peak_occupied"])
        self.assertEqual({"plant", "unit", "equipment"}, set(s["transfer_minutes"]))

    def test_q113_disk_snapshots_pass_dispatch_verifier(self):
        base = Path(__file__).resolve().parents[1] / "results" / "extended"
        for code in ("T05", "T06", "T07"):
            with self.subTest(code=code):
                case = json.loads((base / f"{code}.json").read_text(encoding="utf-8"))
                result = json.loads((base / f"{code}-result.json").read_text(encoding="utf-8"))
                self.assertEqual(make_case(code), case)
                self.assertEqual(construct(case), result["rows"])
                check = validate_dispatch(case, result["rows"], [])
                self.assertTrue(check["ok"], check["errors"][:3])
                self.assertFalse(check["defects"])
                self.assertEqual(result["curves"], check["timeline"]["curves"])
                self.assertEqual(result["summary"]["totals"], check["timeline"]["totals"])
                self.assertTrue(all(result["summary"]["negative_rejections"].values()))

    def test_q113_missing_precedence_and_global_double_booking(self):
        case = make_case("T06")
        rows = construct(case)
        issues = _counterexamples(case, rows)
        self.assertIn("覆盖异常", issues["missing"])
        self.assertIn("前置", issues["early"])
        self.assertIn("OVERLAP", issues["double_assignment"])
        self.assertTrue(verify(case, rows)["verified"])

    def test_q108_grade_shortfall_and_duplicate_leg(self):
        case = make_case("T06")
        rows = construct(case)
        wid = rows[0]["crew"]["钳工"][0]
        w = next(w for w in case["workers"] if w["id"] == wid)
        w["trades"]["钳工"] = 1
        checked = verify(case, [*rows, deepcopy(rows[0])])
        self.assertFalse(checked["verified"])
        self.assertTrue(any("等级" in issue for issue in checked["errors"]))
        self.assertTrue(any("覆盖异常" in issue for issue in checked["errors"]))

    def test_q28_rolling_cap_includes_travel(self):
        case = make_case("T06")
        case["rules"]["rolling"] = 300
        checked = verify(case, construct(case))
        self.assertFalse(checked["verified"])
        self.assertTrue(any("ROLLING_24" in e for e in checked["errors"]))
        self.assertLessEqual(max(t["totals"]["work"] for t in checked["timeline"]["workers"].values()),
                             case["rules"]["rolling"])

    def test_q113_outside_template(self):
        with self.assertRaisesRegex(ValueError, "仅支持"):
            make_case("T04")


if __name__ == "__main__":
    unittest.main()
