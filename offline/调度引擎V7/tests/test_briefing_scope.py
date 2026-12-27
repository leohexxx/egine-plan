"""Independent short-form fixtures for briefings and both shortage measurements."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.fixed import gaps, solve_fixed
from planner.report import render_html
from planner.service import trial


def example(size=1):
    plan=json.loads((Path(__file__).resolve().parents[1]/"examples/gaps.json").read_bytes())
    plan["orders"]=plan["orders"][:size]
    for order in plan["orders"]:
        order.update(team="甲班",has_briefing=True)
    return plan


class BriefingScopeTests(unittest.TestCase):
    def test_q52_q55_real_minutes_post_stop_and_relative_clock(self):
        plan=example()
        plan.update(tick=15,start_minute=540,delivery=0,restart=0)
        plan["orders"][0]["steps"][0]["minutes"]=15
        worker=plan["workers"][0]
        worker.update(available=[[0,45]],normal=[[0,45]],validity={"焊工":[[30,45]]})
        before=deepcopy(plan)
        for mode in ("select","time","people","overtime"):
            result=trial(plan,mode=mode)
            self.assertTrue(result["business_verified"])
            self.assertIn("安全交底",render_html(result))
            self.assertEqual(2,len(result["solutions"]))
            for candidate in result["solutions"]:
                b,=candidate["briefings"]
                row,=candidate["rows"]
                self.assertEqual((0,30,30,45),(b["begin"],b["finish"],row["begin"],row["finish"]))
                self.assertEqual(row["crew"]["焊工"],b["workers"])
                t=candidate["timeline"]
                self.assertEqual([(540,570),(570,585)],[(e["begin"],e["finish"]) for e in t["events"]])
                self.assertEqual((30,15,45),tuple(t["totals"][k] for k in ("briefing","work","total")))
        self.assertEqual(plan,before)

    def test_q15b_completed_preparation_and_explicit_briefing_share_one_order(self):
        plan=example()
        order=plan["orders"][0]
        order.pop("has_briefing")
        order["steps"][:0]=[dict(id="倒运",start=-1,end=0,minutes=120,crew={"焊工":1},pre_completed=True),
                            dict(id="交底",kind="briefing",start=0,end=1)]
        before=deepcopy(plan)
        for result in (trial(plan),solve_fixed(plan),gaps(plan)):
            self.assertEqual(["倒运"],[x["step"] for x in result["decisions"]])
            if "solutions" in result:
                primary=result["solutions"][0]
            elif "tiers" in result:
                primary=result["tiers"][0]["normal"]["primary"]
            else:
                primary=result["primary"]
            self.assertEqual((180,30),(primary["resume"],primary["briefing_minutes"]))
            self.assertEqual(["01"],[r["step"] for r in primary["rows"]])
        self.assertEqual(plan,before)

    def test_q59_q65_replay_each_tier_including_the_simulated_roster(self):
        plan=example(3)
        before=deepcopy(plan)
        tiers=gaps(plan)["tiers"]
        self.assertEqual(3,len(tiers))
        for n,t in enumerate(tiers):
            self.assertEqual(n+1,len(t["orders"]))
            support=t["support"]["primary"]
            self.assertEqual(n,support["added"])
            self.assertEqual(120*n,support["added_minutes"])
            self.assertEqual((0,150,240)[n],t["normal"]["extension"])
            self.assertEqual((0,90,180)[n],t["adjusted"]["extension"])
            self.assertEqual(60 if n else 0,t["overtime_change"])
            for person in support["support"].values():
                self.assertEqual(30,person["briefing"])
                self.assertEqual([(30,60),(60,150)],[(r["begin"],r["finish"]) for r in person["periods"]])
            for kind in ("support","normal","adjusted"):
                out=t[kind]["primary"]
                self.assertEqual(t["orders"],out["selected"])
                self.assertTrue(out["timeline"]["ok"])
                b,=out["briefings"]
                self.assertEqual({w for r in out["rows"] for w in r["crew"]["焊工"]},set(b["workers"]))
                self.assertEqual(30*len(b["workers"]),out["timeline"]["totals"]["briefing"])
        self.assertEqual(plan,before)

    def test_finished_order_does_not_add_a_participant_or_require_support(self):
        plan=example(3)
        plan["orders"][1]["pre_completed"]=True
        before=deepcopy(plan)
        tiers=gaps(plan)["tiers"]
        self.assertEqual([["O1"],["O1"],["O1","O3"]],[t["orders"] for t in tiers])
        self.assertEqual([0,0,1],[t["support"]["primary"]["added"] for t in tiers])
        self.assertEqual([30,30,60],[t["support"]["primary"]["briefing_minutes"] for t in tiers])
        self.assertEqual(plan,before)

    def test_per_operation_overtime_grants_use_the_short_clock(self):
        plan=example()
        plan.update(strict_overtime=True,overtime=[[60,150]])
        w=plan["workers"][0]
        w.update(normal=[[30,60]],available=[[30,150]],overtime=[[60,150]])
        order=plan["orders"][0]
        order["overtime"]=[[60,150]]
        step=order["steps"][0]
        step["overtime"]=[[60,150]]
        self.assertEqual(90,solve_fixed(plan)["primary"]["overtime"])
        for row in (step,order):
            row["overtime"]=[[60,149]]
            self.assertNotIn("primary",solve_fixed(plan))
            row["overtime"]=[[60,150]]

    def test_q59_structural_impossibility_is_distinct_from_unknown(self):
        plan=example()
        plan["orders"][0]["briefing"]=60
        t=gaps(plan)["tiers"][0]
        self.assertEqual(210,t["minimum_window"])
        self.assertEqual("insufficient_time",t["support"]["support_effect"])
        self.assertEqual(30,t["support"]["minimum_extension"])
        self.assertEqual(30,t["adjusted"]["extension"])
        self.assertNotIn("primary",t["support"])
        plan=example()
        plan["gap_options"]["support_limit"]=0
        plan["workers"]=[]
        limited=gaps(plan)["tiers"][0]
        self.assertEqual("unknown",limited["support"]["support_effect"])
        self.assertNotIn("primary",limited["support"])
        self.assertNotIn("extension",limited["normal"])

    def test_q59_continuous_twenty_one_hours_across_three_shifts(self):
        plan=example()
        plan.update(start_minute=0,min_segment=60,delivery=0,restart=0,window=1200,allow_night=True)
        plan["gap_options"].update(max_window=1320,support_available=[[0,1200]])
        order=plan["orders"][0]
        order.pop("has_briefing")
        order["steps"][0].update(minutes=1260,split=False,change=True)
        plan["workers"]=[dict(id=str(i),trades={"焊工":2},normal=[[a,b]],available=[[a,b]])
                         for i,(a,b) in enumerate([(0,420),(390,840),(810,1320)])]
        t=gaps(plan)["tiers"][0]
        self.assertEqual("insufficient_time",t["support"]["support_effect"])
        self.assertEqual(60,t["support"]["minimum_extension"])
        self.assertEqual(60,t["normal"]["extension"])
        actual=t["normal"]["primary"]
        self.assertEqual(2,actual["replacements"])
        self.assertEqual(0,actual["splits"])
        self.assertEqual(1260,actual["timeline"]["totals"]["work"])
        self.assertEqual(60,actual["timeline"]["totals"]["transfer"])

    def test_q65_natural_elapsed_time_crosses_midnight(self):
        plan=example()
        plan.update(start_minute=960,window=120,delivery=0,restart=0)
        plan["gap_options"].update(max_window=1080,support_available=[[0,120]])
        plan["workers"][0].update(normal=[[960,1080]],available=[[960,1080]],extra=[[120,240]])
        t=gaps(plan)["tiers"][0]
        self.assertEqual((960,120),(t["normal"]["extension"],t["adjusted"]["extension"]))
        self.assertEqual(120,t["overtime_change"])
        # Only the explicitly approved plan and company intervals may overlap.
        plan.update(overtime=[],company_calendars={"甲":{"normal":[[960,1080]],"overtime":[[120,240]]}})
        worker=plan["workers"][0]
        worker.pop("normal")
        worker["company"]="甲"
        self.assertEqual(960,gaps(plan)["tiers"][0]["adjusted"]["extension"])
        plan["overtime"]=[[120,240]]
        self.assertEqual(120,gaps(plan)["tiers"][0]["adjusted"]["extension"])

    def test_split_sessions_require_explicit_authorization(self):
        plan=example(2)
        plan.update(delivery=0,restart=0,window=240)
        for i,o in enumerate(plan["orders"]):
            o.update(priority="P0")
            o["steps"][0].update(crew={str(i):1})
        plan["workers"]=[dict(id=str(i),trades={str(i):1},normal=[[a,b]],available=[[a,b]])
                         for i,(a,b) in enumerate([(0,120),(120,240)])]
        self.assertFalse(trial(plan)["business_verified"])
        plan["allow_split_briefing"]=True
        answer=trial(plan)["solutions"][0]
        self.assertTrue(answer["business_verified"])
        self.assertEqual([(0,30,["0"]),(120,150,["1"])],
                         [(b["begin"],b["finish"],b["workers"]) for b in answer["briefings"]])
        self.assertEqual(60,answer["briefing_minutes"])
        plan["allow_split_briefing"]="true"
        with self.assertRaises(ValueError):
            trial(plan)

    def test_incomplete_inputs_and_locks_never_reassign(self):
        for key in ("start_minute","plant","equipment"):
            plan=example()
            del plan[key]
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,"交底"):
                trial(plan)
        for mode in ("order","time","workers"):
            plan=example()
            for level in (plan,plan["orders"][0],plan["orders"][0]["steps"][0]):
                level["lock_scope"]=mode
                with self.assertRaisesRegex(ValueError,"重排"):
                    gaps(plan)
                del level["lock_scope"]
