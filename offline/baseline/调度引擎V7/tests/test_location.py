from pathlib import Path
from unittest import TestCase
from run import compute,read,EXAMPLES
from planner.source import prepare_source
from planner.service import trial
from planner.timeline import audit_timeline


class SiteTests(TestCase):
    def test_confirm_history_location(self):
        missing=compute(EXAMPLES/"source.json","source")
        known=compute(EXAMPLES/"source_confirmed.json","source")
        self.assertEqual(missing["status"],"review")
        self.assertTrue(any("LOCATION" in w for w in missing["trial"]["solutions"][0]["timeline"]["warnings"]))
        self.assertEqual(known["status"],"optimal")
        axis=known["trial"]["solutions"][0]["timeline"]
        self.assertFalse(axis["warnings"])
        self.assertEqual(axis["totals"]["busy"],120)
        self.assertEqual(axis["totals"]["work"],90)
        self.assertEqual(known["net"],missing["net"])

    def test_known_other_unit_cannot_travel_during_absence(self):
        d=read(EXAMPLES/"source_confirmed.json")
        for e in d["occupancies"]:
            if e["counts_as_work"]:
                e.update(unit="其他机组")
        plan=prepare_source(d)["plan"]
        r=trial(plan)
        self.assertEqual(r["code"],"invalid")
        self.assertTrue(any("UNAVAILABLE" in msg for msg in r["solutions"][0]["issues"]))

    def test_location_conflict_no_double_count(self):
        d=read(EXAMPLES/"source_confirmed.json")
        d["occupancies"].append(dict(d["occupancies"][0],equipment="另一台设备"))
        r=trial(prepare_source(d)["plan"])
        self.assertEqual(r["code"],"invalid")
        self.assertIn("地点冲突",str(r["solutions"][0]["issues"]))

    def test_partial_site_rejected(self):
        d=read(EXAMPLES/"source.json")
        d["occupancies"][0]["unit"]="其他机组"
        with self.assertRaises(ValueError):
            prepare_source(d)
