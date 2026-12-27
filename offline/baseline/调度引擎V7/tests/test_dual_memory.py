from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from run import read,main,EXAMPLES
from planner.memory_ga import compare,solve,save_record,load_record,validate,clean
from planner.scoring import rank
from tools.ga_study import sample


class DualMemory(unittest.TestCase):
    def setUp(self):
        self.parent=solve(read(EXAMPLES/"memory.json"),evaluations=32,seed=125)["record"]
        self.data=read(EXAMPLES/"memory_next.json")

    def test_actual_choice(self):
        parent=solve(sample(150),evaluations=32,seed=125)["record"]
        data=sample(150,10)
        r=compare(data,record=parent,seed=2,evaluations=28)
        c=r["comparison"]
        self.assertEqual(c["total_attempts"],56)
        self.assertTrue(c["history_applied"])
        self.assertFalse(validate(clean(data),r["rows"]))
        self.assertEqual(rank(r["score"]),min(rank(a["score"]) for a in c["runs"].values()))
        self.assertEqual(c["winner"],"warm")
        self.assertFalse(c["tie"])

    def test_bad_record_reverts_to_cold(self):
        r=compare(self.data,record={"bad":True},evaluations=30)
        c=r["comparison"]
        self.assertTrue(c["tie"])
        self.assertFalse(c["history_applied"])
        self.assertEqual(c["winner"],"cold")

    def test_no_feasible_result_when_no_valid_staff(self):
        d=deepcopy(self.data)
        for w in d["workers"]:
            w["unavailable"]=[[0,d["window"]]]
        r=compare(d,record=self.parent,evaluations=4)
        self.assertIsNone(r["comparison"]["winner"])
        self.assertFalse(r["verified"])
        self.assertNotIn("record",r)

    def test_cli_emits_verified_record_for_winner(self):
        with TemporaryDirectory() as t:
            dest=Path(t)
            h=dest/"saved.json"
            save_record(h,self.parent)
            self.assertEqual(main([str(EXAMPLES/"memory_next.json"),"--mode","memory",
                        "--compare","--memory-in",str(h),"--evaluations","32","--out",t]),0)
            r=read(dest/"memory_next-memory.json")
            self.assertEqual(r["comparison"]["total_attempts"],64)
            self.assertEqual(load_record(dest/r["record_file"])["rows"],r["rows"])
            self.assertEqual(load_record(h),self.parent)
