import unittest
from copy import deepcopy
from tools.support_probe import OUT,replay
from tools.ga_study import read
from planner.support_scale import search,replay as verify
from run import EXAMPLES


class ScaleSupport(unittest.TestCase):
    def test_q63_shared_pool_replay(self):
        report=replay()
        self.assertEqual((report["orders"],report["steps"],report["regular"]),(48,240,180))
        r=report["support"]
        self.assertGreater(r["rows"],report["steps"])
        self.assertEqual(r["by_trade"],{"焊工":6})
        self.assertEqual(r["multi_unit"],4)
        self.assertEqual(r["multi_order"],5)
        self.assertFalse(report["optimality_proven"])

    def test_q64_people_then_minutes(self):
        r=read(OUT/"solution.json")
        q=r["support"]
        self.assertEqual([q["added"],q["added_minutes"]],min(x["key"][:2] for x in r["trials"] if x["accepted"]))
        self.assertEqual(sum(v["total"] for v in q["support"].values()),900)
        self.assertEqual((q["added"],q["added_minutes"]),(6,900))
        self.assertEqual(sorted(q["support"]),r["comparison_support"])

    def test_q30_same_roster_either_objective(self):
        r=read(OUT/"solution.json")
        t,o=r["time"],r["overtime"]
        self.assertEqual(set(t["support"]),set(o["support"]))
        self.assertLessEqual(t["makespan"],o["makespan"])
        self.assertLessEqual(o["overtime"],t["overtime"])
        self.assertGreaterEqual(r["accepted"],1)

    def test_rejects_changed_support_and_missing_piece(self):
        d=read(OUT/"input.json")
        r=read(OUT/"solution.json")
        r["time"]["rows"].pop()
        self.assertFalse(verify(d,r)["ok"])
        r=read(OUT/"solution.json")
        r["support"]["added_minutes"]-=30
        self.assertFalse(verify(d,r)["ok"])

    def test_no_support_cannot_be_reported_as_zero(self):
        d=read(EXAMPLES/"joint_support.json")
        d["support_pool"]=[]
        r=search(d)
        self.assertFalse(r["verified"])
        self.assertEqual(r["status"],"unknown")
        self.assertNotIn("support",r)

    def test_small_run_and_source_unchanged(self):
        d=read(EXAMPLES/"joint_support.json")
        backup=deepcopy(d)
        r=search(d)
        self.assertEqual(d,backup)
        self.assertTrue(verify(d,r)["ok"])
        self.assertEqual((r["support"]["added"],r["support"]["added_minutes"]),(1,150))
        d["plans"][0]["window"]+=30
        self.assertFalse(verify(d,r)["ok"])
