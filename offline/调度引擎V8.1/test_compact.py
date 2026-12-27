"""Acceptance tests for small multi-unit CP-SAT dispatch and its V8 fallback."""
from copy import deepcopy
from time import perf_counter as now
from unittest import TestCase, main
from unittest.mock import patch

import v81base
import bench
import compact
import hybrid
import joint_search


def pair():
    raw=bench.read(bench.V7/"examples/external_plan.json")
    p=raw["plans"][0]
    p.update(window=300)
    q=deepcopy(p)
    q.update(plan="P02",unit="U02")
    q["orders"][0].update(id="J002",standard="S002",equipment="E02")
    raw.update(plans=[p,q],briefing_strategy="release")
    return hybrid.context(raw)


def later_rows():
    return [dict(order=f"J00{i+1}",step="1",crew={"焊工":["W001"]},begin=t,finish=t+60)
            for i,t in enumerate((570,660))]


class CompactTest(TestCase):
    def test_move_coupled_jobs_and_leave_real_travel_time(self):
        d=pair()
        origin=joint_search.recheck(d,later_rows(),[])
        log={}
        y=compact._retime(d,origin,137,now()+2.,log)
        self.assertIsNotNone(y)
        self.assertEqual(log["status"],"OPTIMAL")
        self.assertEqual(log["solve_calls"],1)
        self.assertEqual(y["rank"][2],330)
        self.assertLess(y["rank"],origin["rank"])
        a,b=sorted(y["rows"],key=lambda x:x["begin"])
        self.assertEqual(b["begin"]-a["finish"],30)
        self.assertEqual(hybrid.score(d,y["rows"],[])["rank"],y["rank"])

    def test_relaxed_retiming_cannot_override_original_calendar(self):
        d=pair()
        d["workers"][0]["normal"]=[[570,1080]]
        origin=joint_search.recheck(d,later_rows(),[])
        log={}
        self.assertIsNone(compact._retime(d,origin,139,now()+2.,log))
        self.assertTrue(log["rejected"])

    def test_multiple_initialisations_and_joint_validation(self):
        d=hybrid.context(bench.dataset("J30"))
        before=deepcopy(d)
        scores=[]
        deadline=now()+4.
        def emit(rows,talks,meta):
            self.assertLessEqual(now(),deadline)
            score=hybrid.score(d,rows,talks)
            self.assertEqual(meta["rank"],score["rank"])
            self.assertTrue(score["hours_checked"])
            self.assertEqual(len(score["selected"]),30)
            scores.append(score["rank"])
        stats=compact.run(d,307,deadline,emit)
        self.assertEqual(d,before)
        self.assertEqual(stats["status"],"verified")
        self.assertFalse(stats["optimality_proven"])
        self.assertEqual(stats["solver_threads"],1)
        self.assertEqual(stats["best_rank"],min(scores))
        self.assertGreater(stats["exact_calls"],0)
        self.assertTrue(any(r.get("flexible_seats",0)>0 for r in stats["retiming"]))
        self.assertTrue(any(r["scope"]=="unit" for r in stats["construction"]))
        self.assertLess(stats["best_rank"][2],scores[0][2])

    def test_protected_records_and_unsupported_modes_use_v8(self):
        for extras,kwargs in [({"stage":"executing"},{}),({"resource_mode":"check"},{}),
                              ({"external":{}},{}),({"published_rows":[{}]},{}),
                              ({},{"goal":"overtime"}),({},{"scope":"unit"}),({},{"record":{}})]:
            with self.subTest(extras=extras,kwargs=kwargs):
                with patch.object(compact.joint_hybrid,"run",return_value="fallback") as prior:
                    r=compact.run(dict(pair(),**extras),113,now()+1.,self.fail,**kwargs)
                    self.assertEqual(r,"fallback")
                    self.assertEqual(prior.call_count,1)

    def test_rejected_callbacks_are_not_counted(self):
        x=compact.run(pair(),131,now()+1.,lambda *_:False)
        self.assertEqual(x["status"],"unknown")
        self.assertEqual(x["emitted"],0)

    def test_no_candidate_after_deadline_or_with_synthetic_worker(self):
        self.assertNotEqual(compact.run(pair(),113,now()-1.,self.fail)["status"],"verified")
        d=pair()
        d["workers"][0]["simulated"]=True
        self.assertEqual(compact.run(d,113,now()+1.,self.fail)["status"],"review")


if __name__=="__main__":main()
