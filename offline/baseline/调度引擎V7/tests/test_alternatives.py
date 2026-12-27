import unittest,json
from pathlib import Path
from planner.alternatives import alternatives,reconsider
from planner.coordination import signature


def case():
    return json.loads((Path(__file__).resolve().parents[1]/"examples/dispatch.json").read_text("utf8"))


class OptionsTest(unittest.TestCase):
    def test_bounded_tolerance(self):
        for mode in ("time","people","overtime"):
            c=dict(case(),attempts=3,objective=mode,tolerance=1)
            res=alternatives(c)
            self.assertEqual("feasible",res["status"])
            p,b=res["primary"],res["balanced"]
            self.assertTrue(p["verified"] and b["verified"])
            self.assertGreaterEqual(p["soft_score"],b["soft_score"])
            self.assertLessEqual(b["value"],p["value"]+1)
            self.assertEqual(p["scope_counts"],b["scope_counts"])
            self.assertFalse(res["optimality_proven"])

    def test_soft_weights(self):
        c=dict(case(),attempts=1)
        low=alternatives(c)["balanced"]
        high=alternatives(dict(c,soft_weights={"replacements":90}))["balanced"]
        self.assertEqual(high["soft_score"]-low["soft_score"],70*low["replacements"])
        self.assertEqual(high["selected"],low["selected"])

    def test_review(self):
        d=case()
        before=signature(d)
        self.assertRaises(ValueError,reconsider,d,["A"])
        result=reconsider(d,["E"])
        self.assertTrue(result["affected"])
        self.assertNotIn("E",result["result"]["selected"])
        self.assertEqual(before,signature(d))

    def test_executing(self):
        self.assertEqual("review",alternatives(dict(case(),stage="executing"))["status"])
