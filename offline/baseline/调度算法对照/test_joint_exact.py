"""Single-threaded regression on a small verifiable neighbourhood plus the V7 fixture."""
from collections import Counter
from copy import deepcopy
import json
from random import Random
from time import perf_counter
import unittest
from unittest.mock import patch

import boot
import joint_exact as je
from planner.multistart import _score


def fixture():
    orders = [dict(id=k,priority="P1" if k=="C" else "P0",team="作业甲",company="本部",
                   equipment="E",briefing=30,standard="S"+k,
                   steps=[dict(id="S",start=1,end=2,minutes=30,crew={"钳":1})])
              for k in "ABC"]
    orders[1]["requires"] = [dict(at=1,order="A",node=2)]
    plan = dict(plan="M",unit="U",plant="F",begin=480,window=360,delivery=0,restart=0,
                allow_night=False,orders=orders)
    staff = [dict(id="W"+str(i),company="支援" if i<=2 else "本部",main="钳",
                  trades={"钳":2},normal=[[480,840]]) for i in range(1,6)]
    case = dict(plans=[plan],workers=staff,events=[],tick=30,min_segment=60,
                rules=dict(max_work=600,rest=480,rolling=720,transfer=[10,20,30],
                           handover=15,night=[[0,360],[1320,1440]]))
    origin = _score(case,"time","company",[row("A",570,"W1"),row("B",630,"W2")],
                    [dict(plan="M",team="作业甲",begin=480,finish=510,workers=["W1","W2"])])
    return case,origin


def row(oid,t,w):
    return dict(order=oid,step="S",begin=t,finish=t+30,crew={"钳":[w]})


def make_neighbourhood():
    case,origin = fixture()
    stats = Counter()
    stats["statuses"]=Counter()
    nb = je.Neighbourhood(case,origin,Random(7),stats,perf_counter()+5)
    nb.build([], "all", 0)
    nb.columns.clear()
    nb.seen.clear()
    return nb


class JointExactTests(unittest.TestCase):
    def test_both_solvers_recombine_different_orders_and_rebuild_briefing(self):
        for method in ("CP","MIP"):
            with self.subTest(method=method):
                nb = make_neighbourhood()
                nb._offer("A",[row("A",510,"W3")],"repack")
                nb._offer("B",[row("B",600,"W4")],"repack")
                self.assertEqual(len(nb.columns),2)
                result,chosen=je._refine(nb,method,18,perf_counter()+5,nb.stats)
                self.assertEqual(chosen,[0,1])
                self.assertEqual(result["briefings"][0]["workers"],["W3","W4"])
                self.assertEqual(result["value"],150)
                self.assertLess(result["rank"],nb.origin["rank"])
                self.assertEqual(nb.stats["solve_calls"],1)

    def test_screen_predecessor_briefing_and_worker(self):
        nb=make_neighbourhood()
        nb._offer("A",[row("A",480,"W3")],"early")
        nb._offer("B",[row("B",570,"W3")],"early")
        self.assertFalse(nb.columns)
        nb._offer("A",[row("A",510,"W3")],"crew")
        nb._offer("B",[row("B",600,"W3")],"crew")
        model=je._model(nb)
        for method in ("CP","MIP"):
            status,chosen=je._solve(model,2,method,18,perf_counter()+3)
            self.assertEqual(status,"optimal")
            self.assertEqual(len(chosen),1)

    def test_missing_p1_can_enter_and_be_rechecked(self):
        nb=make_neighbourhood()
        nb._insert("C",840,perf_counter()+3)
        self.assertTrue(nb.columns)
        result,_=je._refine(nb,"CP",7,perf_counter()+5,nb.stats)
        self.assertEqual(result["selected"],["A","B","C"])
        self.assertEqual(result["scope_counts"],[1,0])
        self.assertFalse(result["timeline"]["warnings"])

    def test_original_score_failure_cuts_combination_and_resolves(self):
        nb=make_neighbourhood()
        nb._offer("A",[row("A",510,"W3")],"repack")
        nb._offer("B",[row("B",600,"W4")],"repack")
        # Inject a malformed two-column merge. The actual V7 validator must reject it.
        merge=nb.merge
        def broken(indices):
            rows,brief=merge(indices)
            return rows,[] if len(indices)==2 else brief
        with patch.object(nb,"merge",broken):
            result,chosen=je._refine(nb,"CP",7,perf_counter()+3,nb.stats)
        self.assertEqual(len(chosen),1)
        self.assertEqual(nb.stats["rejected"],1)
        self.assertEqual(nb.stats["cuts"],1)
        self.assertEqual(nb.stats["solve_calls"],2)
        self.assertTrue(result["verified"])

    def test_replay_v7_and_immutable_strict_improvements(self):
        case=json.loads((boot.V7/"examples/T02_joint.json").read_text(encoding="utf-8-sig"))
        original=deepcopy(case)
        for method in ("CP","MIP","ALNS_CP"):
            with self.subTest(method=method):
                submissions=[]
                stats=je.run(case,method,113,perf_counter()+1.5,lambda *a:submissions.append(a))
                self.assertTrue(submissions)
                self.assertGreater(stats["solve_calls"],0)
                self.assertGreater(stats["columns"],1)
                self.assertFalse(stats["optimality_proven"])
                self.assertEqual(stats["solver_threads"],1)
                ranks=[]
                for rows,brief,meta in submissions:
                    checked=_score(case,"time","company",rows,brief)
                    self.assertEqual(checked["rank"],meta["rank"])
                    if ranks:
                        self.assertLess(checked["rank"],ranks[-1])
                    ranks.append(checked["rank"])
                self.assertEqual(stats["best_rank"],ranks[-1])
                if method=="ALNS_CP":
                    self.assertIn("operator_weights",stats)
                json.dumps(stats,allow_nan=False)
                self.assertEqual(case,original)

    def test_no_execution_replan_or_late_emission(self):
        case,_=fixture()
        for data,until in ((dict(case,stage="executing"),perf_counter()+1),(case,perf_counter()-1)):
            result=je.run(data,"CP",7,until,lambda *a:self.fail("unexpected schedule"))
            self.assertEqual(result["solve_calls"],0)
            self.assertEqual(result["status"],"no_initial_solution")


if __name__=="__main__":
    unittest.main()
