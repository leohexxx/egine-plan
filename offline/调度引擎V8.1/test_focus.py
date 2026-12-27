"""Cold focus-unit regressions using the unchanged business validator."""
from copy import deepcopy
from time import perf_counter
from unittest import TestCase, main
from unittest.mock import patch

import v81base
import focus
import bench
import hybrid
import joint_search


def tiny(window=300):
    data = bench.read(bench.V7/"examples/external_plan.json")
    p = data["plans"][0]
    p.update(key_unit=True, window=window)
    a = p["orders"][0]
    b = dict(deepcopy(a), id="B", standard="S-B", priority="P2")
    c = dict(deepcopy(a), id="C", standard="S-C", priority="P1",
             requires=[dict(at=1, order="B", node=2)])
    p["orders"] = [a,b,c]
    data["briefing_strategy"] = "release"
    return hybrid.context(data)


class FocusTests(TestCase):
    def test_closure_and_unchanged_priority(self):
        d = tiny()
        orig = deepcopy(d)
        plan = focus._batch(d, ["C"], perf_counter()+3.)
        self.assertIsNotNone(plan)
        result = joint_search.recheck(d,*plan[:2])
        self.assertEqual(d,orig)
        self.assertEqual(result["rank"][:2],[-1,-1])
        self.assertEqual(set(result["required"]),{"J001"})
        times = {r["order"]:(r["begin"],r["finish"]) for r in plan[0]}
        self.assertLessEqual(times["B"][1],times["C"][0])

    def test_no_admission_if_predecessor_blocks_required(self):
        d = tiny(180)
        self.assertIsNone(focus._batch(d, ["C"], perf_counter()+2))
        seen = []
        def accept(rows,talks,meta):
            z=hybrid.score(d,rows,talks)
            self.assertIn("J001",z["selected"])
            self.assertNotIn("C",z["selected"])
            seen.append(z["rank"])
        stats=focus.run(d,771,perf_counter()+.8,accept)
        self.assertTrue(seen)
        self.assertEqual(stats["best_rank"],min(seen))

    def test_scope_or_special_routes_are_not_projected(self):
        for extras,args in [({},dict(scope="unit")), ({"resource_mode":"check"},{}),
                            ({"external":{}},{}), ({"stage":"executing"},{}),
                            ({},dict(record={"some":"memory"})), ({},dict(goal="people"))]:
            d=dict(tiny(),**extras)
            with patch.object(focus.joint_hybrid,"run",return_value="unmodified") as fallback:
                self.assertEqual(focus.run(d,113,perf_counter()+3,None,**args),"unmodified")
                self.assertEqual(fallback.call_count,1)

    def test_no_work_on_expired_budget(self):
        d=tiny()
        z=focus.run(d,5,perf_counter()-1,lambda *_:self.fail("late submission"))
        self.assertEqual(z["emitted"],0)

    def test_focus_repair_after_renumbering(self):
        d=hybrid.context(bench.dataset("J100K"))
        remap={o["id"]:f"REN-{i}" for i,o in
               enumerate(o for p in d["plans"] for o in p["orders"])}
        for p in d["plans"]:
            for o in p["orders"]:
                o["id"]=remap[o["id"]]
                for dep in o.get("requires",[]):
                    dep["order"]=remap[dep["order"]]
        original=deepcopy(d)
        seen=[]
        def accept(rows,talks,meta):
            checked=hybrid.score(d,rows,talks)
            self.assertEqual(checked["rank"],meta["rank"])
            self.assertTrue(checked["hours_checked"])
            seen.append(checked["rank"])
        z=focus.run(d,907,perf_counter()+4.5,accept)
        self.assertEqual(original,d)
        self.assertEqual(z["status"],"verified")
        self.assertEqual(z["best_rank"],min(seen))
        self.assertEqual(z["best_rank"][:2],[-30,-25])
        self.assertTrue(any(x.get("batch") and x.get("deferred")==[] for x in z["construction"]))
        self.assertGreater(z["exact_calls"],0)


if __name__=="__main__":
    main()
