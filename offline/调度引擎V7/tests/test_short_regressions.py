"""Operational boundaries and combinations omitted by the original tiny solver fixtures."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.exact import optimize
from planner.fixed import gaps, solve_fixed
from planner.heuristics import heuristic
from planner.rapid import MaskNetwork
from planner.report import render_html
from planner.service import trial


def example(name="gaps"):
    return json.loads((Path(__file__).resolve().parents[1]/"examples"/f"{name}.json").read_bytes())


def solo():
    plan = example()
    plan["orders"] = plan["orders"][:1]
    return plan


class ShortScopeTests(unittest.TestCase):
    def test_execution_and_actuals_block_every_short_entry(self):
        for marker in (dict(stage="executing"), dict(actual_rows=[{"begin":0}]),
                       dict(stage="issued"),dict(published_rows=[{"locked":True}]),dict(now=0)):
            data = dict(solo(), **marker)
            for action in (trial,gaps,optimize,heuristic,solve_fixed):
                with self.subTest(marker=marker,action=action.__name__), self.assertRaisesRegex(ValueError,"重排"):
                    action(data)
        for k in ("locked","started","scanned","actual_begin","executed","completed"):
            data = solo()
            data["orders"][0]["steps"][0][k] = 0 if k=="actual_begin" else True
            with self.subTest(k=k), self.assertRaisesRegex(ValueError,"重排"):
                trial(data,engine="sgs")

    def test_missing_rules_distinguish_model_and_hours(self):
        plan = example("T01")
        out = trial(plan)
        self.assertTrue(out["model_verified"])
        self.assertFalse(out["business_verified"])
        for s in out["solutions"]:
            self.assertTrue(s["model_verified"])
            self.assertTrue(s["verified"])
            self.assertFalse(s["business_verified"])
            self.assertFalse(s["timeline"]["checked"])
        self.assertIn("业务验收未完成",render_html(out))
        self.assertTrue(trial(example("T01_hours"))["business_verified"])

    def test_missing_rules_never_authorize_full_day_or_ignore_night_ban(self):
        plan = solo()
        del plan["rules"]
        plan["start_minute"] = 1320
        with self.assertRaisesRegex(ValueError,"夜间"):
            trial(plan,engine="sgs")
        plan.update(window=1440,allow_night=True,delivery=0,restart=0)
        plan["workers"][0].update(normal=[[0,1440]],available=[[0,1440]])
        plan["orders"][0]["steps"][0]["minutes"] = 1440
        for action in (trial,gaps,solve_fixed,heuristic,optimize):
            with self.subTest(action=action.__name__), self.assertRaisesRegex(ValueError,"24"):
                action(plan)
        plan.update(window=60)
        plan["workers"][0]["busy"] = [[-1380,0]]
        plan["orders"][0]["steps"][0]["minutes"] = 60
        with self.assertRaisesRegex(ValueError,"24"):
            trial(plan)

    def test_missing_rules_preserve_explicit_overtime_authorization(self):
        plan=solo()
        plan.pop("allow_night")
        plan.pop("rules")
        plan["workers"][0].update(normal=[[120,150]],overtime=[])
        with self.assertRaisesRegex(ValueError,"班次"):
            trial(plan,engine="sgs")

    def test_decisions_are_scoped_unique_and_do_not_modify_input(self):
        plan = example()
        link = dict(order="O2",node=2,at=1)
        plan["orders"][0].update(requires=[link],version="v1")
        plan["link_roles"] = dict(source="测试名单",releasers=["点检员"])
        once = dict(target="O1",plan=plan["plan"],standard="S1",version="v1",action="exclude_once",
                    link=link,confirmed_by="点检员",reason="本次不适用")
        before = deepcopy(plan)
        for k,v in (("plan","其他计划"),("standard","S2"),("version","v0"),("confirmed_by"," "),
                    ("reason",""),("link",dict(link,node=3))):
            with self.subTest(k=k), self.assertRaises(ValueError):
                trial(plan,decisions=[dict(once,**{k:v})])
        with self.assertRaisesRegex(ValueError,"冲突"):
            trial(plan,decisions=[dict(once,action="keep"),once])
        missing_version = dict(once)
        missing_version.pop("version")
        with self.assertRaisesRegex(ValueError,"version"):
            trial(plan,decisions=[missing_version])
        cycle = deepcopy(plan)
        cycle["orders"][1]["requires"]=[dict(order="O1",node=2,at=1)]
        with self.assertRaisesRegex(ValueError,"循环"):
            trial(cycle,decisions=[once])
        self.assertEqual(["O1"],trial(plan,decisions=[once])["required"])
        self.assertEqual("infeasible",trial(plan)["code"])
        self.assertEqual(plan,before)

    def test_interpreting_flags_and_briefings(self):
        for value in ("false",0,1,None):
            for field in ("delivery_in_standard","restart_in_standard"):
                for action in (trial,gaps):
                    with self.subTest(value=value,field=field), self.assertRaisesRegex(ValueError,field):
                        action(dict(solo(),**{field:value}))
        for marker in (dict(has_briefing=True),dict(briefing=60),dict(has_briefing=True,briefing=0)):
            data=solo()
            data["orders"][0].update(marker)
            for action in (trial,gaps,solve_fixed):
                with self.subTest(marker=marker), self.assertRaisesRegex(ValueError,"交底"):
                    action(data)

    def test_certificates_and_simulated_staff_cannot_silently_pass(self):
        data = solo()
        step = data["orders"][0]["steps"][0]
        step["certificates"] = {"焊工":["专项证"]}
        with self.assertRaisesRegex(ValueError,"证书"):
            trial(data)
        step.pop("certificates")
        data["workers"][0]["simulated"] = True
        for fn in (trial,gaps,heuristic,optimize):
            with self.subTest(action=fn.__name__),self.assertRaisesRegex(ValueError,"模拟"):
                fn(data)

    def test_fixed_and_auto_shifts_use_one_calendar_for_all_tasks(self):
        plan = solo()
        plan["window"]=270
        worker=plan["workers"][0]
        worker.pop("normal")
        worker.update(shifts={"白班":[[150,240]]},shift="白班",available=[[30,240]],overtime=[[30,150]])
        out=trial(plan,mode="overtime")
        self.assertEqual("optimal",out["code"])
        for sol in out["solutions"]:
            self.assertEqual(150,sol["rows"][0]["begin"])
            self.assertEqual(0,sol["overtime"])
            self.assertEqual(0,sol["timeline"]["totals"]["overtime"])
        worker.pop("shift")
        worker.update(shifts={"甲":[[30,120]],"乙":[[120,210]]},overtime=[[30,210]])
        plan["orders"].append(example()["orders"][1])
        auto=trial(plan,mode="overtime")
        self.assertEqual("optimal",auto["code"])
        self.assertEqual(2,len(auto["solutions"]))
        for sol in auto["solutions"]:
            self.assertEqual(90,sol["overtime"])
            self.assertEqual(90,sol["timeline"]["totals"]["overtime"])
        plan["overtime"]=[]
        self.assertEqual("infeasible",trial(plan,mode="overtime")["code"])

    def test_already_finished_only_counts_in_trace(self):
        data=example()
        data["orders"][1]["pre_completed"]=True
        before=deepcopy(data)
        report=gaps(data)
        tier=report["tiers"][1]
        self.assertEqual(["O1"],tier["orders"])
        self.assertEqual("O2",report["decisions"][0]["order"])
        self.assertEqual(0,tier["support"]["primary"]["added"])
        self.assertEqual(0,tier["normal"]["extension"])
        self.assertEqual(0,tier["adjusted"]["extension"])
        self.assertEqual(data,before)

    def test_final_predecessor_with_two_completed_terminals(self):
        data=example()
        a,b,_=data["orders"]
        b.update(pre_completed=True)
        b["steps"].append(dict(id="branch",start=1,end=99,minutes=60,crew={"焊工":1}))
        a.update(requires=[dict(order="O2",node="final",at=1)])
        r=trial(data)
        self.assertEqual("optimal",r["code"])
        self.assertEqual([],r["missing_required"])
        self.assertEqual(["O1"],r["solutions"][0]["selected"])
        self.assertEqual(2,len(r["decisions"]))
        b.pop("pre_completed")
        b["steps"][0]["pre_completed"]=True
        self.assertEqual("infeasible",trial(data)["code"])

    def test_completed_milestone_keeps_whole_remaining_predecessor(self):
        data=example()
        first,_,third=data["orders"]
        first["requires"]=[dict(order="O3",node=2,at=1)]
        third["steps"][0]["pre_completed"]=True
        third["steps"].append(dict(id="post",start=2,end=3,minutes=60,crew={"焊工":1}))
        self.assertEqual("infeasible",trial(data)["code"])
        self.assertEqual(["O1","O3"],gaps(data)["tiers"][0]["orders"])

    def test_patch_precedes_completed_filter_and_independent_errors_are_isolated(self):
        plan=example("T01_hours")
        next(o for o in plan["orders"] if o["id"]=="F")["steps"][0]["minutes"]=None
        next(o for o in plan["orders"] if o["id"]=="B")["pre_completed"]=True
        before=deepcopy(plan)
        partial=trial(plan,engine="sgs")
        self.assertEqual("partial",partial["code"])
        self.assertNotIn("B",partial["solutions"][0]["selected"])
        patch=[dict(order="F",step="1",field="minutes",value=30)]
        result=trial(plan,patch,engine="sgs")
        self.assertEqual("feasible",result["code"])
        self.assertEqual("F",result["patches"][0]["order"])
        self.assertEqual("B",result["decisions"][0]["order"])
        self.assertEqual(plan,before)

    def test_grade_only_breaks_ties_without_weakening_other_requirements(self):
        data=solo()
        a=data["workers"][0]
        a.update(id="A",trades={"焊工":1})
        b=dict(a,id="B",trades={"焊工":3})
        data["workers"].append(b)
        for engine in ("sgs","exact","ga"):
            with self.subTest(engine=engine):
                answer=trial(data,engine=engine)
                self.assertEqual(["B"],answer["solutions"][0]["rows"][0]["crew"]["焊工"])
        network=MaskNetwork(data)
        for rotate in (0.0,0.75):
            genes=[0.0]*network.tail+[rotate]
            self.assertEqual(["B"],network.decode(genes)[0]["crew"]["焊工"])
        b["validity"]={"焊工":[[0,60]]}
        self.assertEqual(["A"],trial(data)["solutions"][0]["rows"][0]["crew"]["焊工"])
        self.assertEqual(["A"],MaskNetwork(data).decode(genes)[0]["crew"]["焊工"])
