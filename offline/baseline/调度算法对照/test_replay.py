"""Check the evidence protocol independently of whether an algorithm wins."""
import unittest
from copy import deepcopy
from verify import *


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task=("T01H","CP",113,1.5)
        cls.d=dataset("T01H")
        cls.r=read(path_for(OUT,*cls.task[:3]))

    def bad(self,edit):
        r=deepcopy(self.r)
        edit(r)
        with self.assertRaises((ValueError,AssertionError)):
            replay_one(r,self.d,self.task)

    def test_evidence(self):
        x=replay_one(self.r,self.d,self.task)
        self.assertTrue(x["ok"])
        self.assertEqual(x["count"],6)

    def test_over_budget_rejected(self):
        self.bad(lambda a:a['trace'][-1].update(at=1.501))

    def test_missing_source_rejected(self):
        self.bad(lambda a:a["code"].pop("short_exact"))

    def test_score_not_trusted(self):
        self.bad(lambda a:a['trace'][-1].update(rank=[-30,-50,2,0]))

    def test_missing_work_even_if_digest_is_recomputed(self):
        def drop(a):
            a['best']['rows'].pop()
            a['trace'][-1].update(sha=digest(a['best']))
        self.bad(drop)

    def test_input_and_budget_preserved(self):
        self.bad(lambda a:a.update(input="2"*64))
        self.bad(lambda a:a.update(core=5))
        self.bad(lambda a:a.update(budget=100))

    def test_pairing(self):
        tasks=suite()
        self.assertEqual(len(tasks),306)
        self.assertEqual(len({t[:3] for t in tasks}),306)
        self.assertEqual(len({(t[0],t[2]) for t in tasks}),30)
        group=[replay_one(read(path_for(OUT,*t[:3])),self.d,t) for t in tasks if t[0]=='T01H' and t[2]==113]
        self.assertEqual(len(group),11)
        self.assertEqual(outcomes(group)[0][0]["valid"],11)
        with self.assertRaises(AssertionError):outcomes(group[1:])
        group[0]['seconds']*=2
        with self.assertRaises(AssertionError):outcomes(group)

    def test_no_witness_is_not_a_winner(self):
        a=[dict(case="Z",seed=5,input="K",seconds=1,method=m,ok=False,rank=None,
             family="joint",verified_optimal=False,fallback=False) for m in MAIN]
        groups,stats=outcomes(a)
        self.assertEqual(groups[0]["winners"],[])
        self.assertTrue(all(x["none"]==1 and x["top"]==0 and x["ties"]==0 for x in stats))

    def test_p1_before_p2_and_ties(self):
        rows=[dict(case="Z",seed=5,input="K",seconds=1,method=m,ok=True,rank=[-3,-4,5,2],
             family="joint",verified_optimal=False,fallback=False,count=7,best_at=.5,first_at=.2) for m in MAIN]
        for r in rows:
            if r["method"] in ("ALNS","CP"):r.update(rank=[-4,0,8,1000],count=4)
        groups,stats=outcomes(rows)
        self.assertEqual(set(groups[0]["winners"]),{"CP","ALNS"})
        self.assertEqual(sum(s["wins"] for s in stats),2)

if __name__=="__main__":
    unittest.main()
