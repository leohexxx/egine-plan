"""Cold search, replay and paired search must honor the same short-shift policy."""
from copy import deepcopy
import unittest

from planner.memory_ga import clean, compare, solve, validate


def night_plan():
    return dict(plan="P", plant="厂", unit="U", equipment="E", type="短班",
                window=180, tick=30, delivery=30, restart=30, start_minute=1320,
                allow_night=True,
                orders=[dict(id="O", standard="S", priority="P0",
                             steps=[dict(id="1", start=1, end=2, minutes=90, crew={"焊":1})])],
                workers=[dict(id="甲", trades={"焊":2}, available=[[30,150]])],
                rules=dict(max_work=480, rest=480, rolling=720,
                           transfer=[10,30,60], night=[[0,360],[1320,1440]]))


class MemoryHoursRegressionTests(unittest.TestCase):
    def setUp(self):
        self.plan=night_plan()
        self.good=solve(self.plan,evaluations=1)
        self.record=self.good["record"]

    def test_ban_without_night_windows_cannot_be_bypassed_by_omitting_normal(self):
        plan=dict(self.plan,allow_night=False)
        for rules in (None, {}, dict(plan["rules"],night=[])):
            d=dict(plan,rules=rules)
            with self.subTest(rules=rules):
                for fn in (solve,compare):
                    with self.assertRaisesRegex(ValueError,"夜间"):
                        fn(d,record=self.record,evaluations=1)
                with self.assertRaisesRegex(ValueError,"夜间"):
                    solve(d,record=self.record,replay_only=True,evaluations=1)
                self.assertIn("夜间",validate(d,self.good["rows"])[0])

    def test_changed_rules_invalidate_pinned_rows_and_exact_replay(self):
        self.assertTrue(self.good["business_verified"])
        same=solve(self.plan,record=self.record,replay_only=True,evaluations=1)
        self.assertTrue(same["memory"]["exact_reuse"])
        self.assertTrue(same["model_verified"] and same["business_verified"])
        limits=self.plan["rules"]
        for change in (dict(allow_night=False), dict(rules=dict(limits,max_work=60)),
                       dict(rules=dict(limits,rolling=60))):
            d=dict(self.plan,**change)
            with self.subTest(change=change):
                replay=solve(d,record=self.record,replay_only=True,evaluations=1)
                self.assertFalse(replay["memory"]["exact_reuse"])
                self.assertEqual(0,replay["memory"]["pinned"])
                paired=compare(d,record=self.record,evaluations=1)
                for out in (replay,paired,*paired["comparison"]["runs"].values()):
                    self.assertFalse(out["verified"] or out["business_verified"])
                    self.assertNotIn("rows",out)
                    self.assertNotIn("record",out)

    def test_model_only_never_claims_hours_verified_even_on_exact_replay(self):
        d=deepcopy(self.plan)
        del d["rules"]
        simple=solve(d,evaluations=1)
        replay=solve(d,record=simple["record"],replay_only=True,evaluations=1)
        self.assertTrue(replay["memory"]["exact_reuse"])
        for result in (simple,replay):
            self.assertTrue(result["verified"] and result["model_verified"])
            self.assertFalse(result["business_verified"])
        for field in (dict(busy=[[-1260,0]]),dict(normal=[],overtime=[]),
                      dict(shifts={}),dict(shift_flex={"later":60})):
            worker=dict(d["workers"][0],**field)
            with self.subTest(field=field),self.assertRaises(ValueError):
                solve(dict(d,workers=[worker]),record=simple["record"],replay_only=True,evaluations=1)

    def test_replay_does_not_drop_new_execution_markers_or_change_source(self):
        for marker in (dict(actual_finish=0),dict(published_rows=self.good["rows"]),
                       dict(frozen=True),dict(kind="briefing"),dict(stage="completed")):
            plan=night_plan()
            plan["orders"][0]["steps"][0].update(marker)
            with self.subTest(marker=marker),self.assertRaises(ValueError):
                solve(plan,record=self.record,replay_only=True,evaluations=1)
        for field in ("delivery_in_standard","restart_in_standard","allow_night"):
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,field):
                clean(dict(self.plan,**{field:"false"}))
        d=dict(self.plan,delivery_in_standard=True,restart_in_standard=True)
        initial=deepcopy(d)
        ready=clean(d)
        self.assertEqual((0,0),(ready["delivery"],ready["restart"]))
        self.assertEqual(initial,d)
