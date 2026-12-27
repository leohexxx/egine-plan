"""Read-only replay of the 500-step exercise. Actual search is confined to two-order fixtures."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from planner import multistart
from planner.dispatch import dispatch,validate_dispatch
from tools import shared_probe as probe


def _small():
    def order(oid,minimum):
        s = dict(id="1",start=1,end=2,crew={"焊工":1},minutes=60,grades={"焊工":[minimum,1]})
        return dict(id=oid,priority="P0",company="甲",standard="S"+oid,equipment="E",steps=[s])
    return dict(tick=30,min_segment=60,
                rules=dict(max_work=600,rolling=720,rest=480,transfer=[15,30,60],
                           night=[[0,360],[1320,1440]],handover=30),
                workers=[dict(id="A",company="甲",normal=[[480,540]],trades={"焊工":3}),
                         dict(id="B",company="甲",normal=[[480,600]],trades={"焊工":1})],
                plans=[dict(plan="J",unit="U",plant="厂",begin=480,delivery=0,restart=0,window=120,
                            orders=[order("普通",1),order("高级",3)])])


class MultiStartTests(unittest.TestCase):
    def test_grade_first_preserves_every_constraint_and_crew_pool(self):
        data = _small()
        original = deepcopy(data)
        self.assertEqual("unknown",dispatch(data)["status"])
        result = multistart.solve(data,attempts=6,seed=42)
        self.assertEqual(("feasible",True,"grade_first"),
                         (result["status"],result["verified"],result["best_strategy"]))
        self.assertEqual({"高级":["A"],"普通":["B"]},{r["order"]:r["crew"]["焊工"] for r in result["rows"]})
        self.assertEqual(6,len(result["trial_log"]))
        self.assertEqual(data,original)
        replay = multistart.replay(data,json.loads(json.dumps(result)))
        self.assertTrue(replay["ok"],replay)
        self.assertGreaterEqual(replay["checked"],3)
        self.assertFalse(result["optimality_proven"])

    def test_malformed_witness_and_false_metadata_rejected(self):
        data = _small()
        data["plans"][0]["orders"].reverse()
        good = dispatch(data)
        for field in ("crew","selected","verified"):
            bad = deepcopy(good)
            if field=="crew":
                bad["rows"][0]["crew"]["焊工"] = ["B"]
            else:
                bad[field] = [] if field=="selected" else False
            with patch("planner.multistart.dispatch",return_value=bad):
                r = multistart.solve(data,attempts=1)
            self.assertFalse(r["verified"])
            self.assertEqual("review",r["status"])

    def test_replay_checks_losing_witness_order_rank_winner_and_input(self):
        data = _small()
        result = multistart.solve(data)
        self.assertTrue(multistart.replay(data,result)["ok"])
        for k in ("loser","order","ranking","winner","snapshot"):
            variant,r = deepcopy(data),deepcopy(result)
            if k=="loser":
                r["trial_log"][2]["rows"][0]["finish"] += 30
            elif k=="order":
                r["trial_log"][1]["order"]["J"].reverse()
            elif k=="ranking":
                r["trial_log"][1]["rank"][2] += 1
            elif k=="winner":
                r["best_attempt"] = 3
            else:
                variant["workers"][0]["validity"] = {"焊工":[]}
            self.assertFalse(multistart.replay(variant,r)["ok"],k)

    def test_unit_scope_execution_stage_and_lock_are_not_relaxed(self):
        data = _small()
        data["workers"][0]["company"] = "外部"
        self.assertTrue(multistart.solve(data)["verified"])
        self.assertFalse(multistart.solve(data,scope="unit")["verified"])
        data["plans"][0]["orders"][1]["locked"] = True
        self.assertFalse(multistart.solve(data)["verified"])
        data["stage"] = "executing"
        r = multistart.solve(data)
        self.assertEqual("review",r["status"])
        self.assertTrue(r["execution"]["read_only"])

    def test_two_scores_and_budget(self):
        data = _small()
        for mode in ("overtime","people"):
            data["objective"] = mode
            r = multistart.solve(data)
            self.assertEqual(r["value"],{"overtime":0,"people":2}[mode])
            self.assertTrue(multistart.replay(data,r)["ok"])
        with self.assertRaises(ValueError):
            multistart.solve(data,attempts=0)
        with self.assertRaises(ValueError):
            multistart.solve(data,seconds=-1)
        self.assertEqual(1,multistart.solve(data,seconds=1e-12)["evaluated"])

    def test_no_relaxation_when_certificates_expired(self):
        data = _small()
        data["workers"][0]["validity"] = {"焊工":[[0,510]]}
        result = multistart.solve(data)
        self.assertEqual("unknown",result["status"])
        self.assertIsNone(result["best_attempt"])
        self.assertFalse(multistart.replay(data,result)["ok"])


class SharedPoolReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("planner.multistart.dispatch",side_effect=AssertionError("禁止整批重算")), \
             patch("planner.multistart.solve",side_effect=AssertionError("禁止整批重算")):
            cls.s = probe.replay()
        if not cls.s["ok"]:
            raise AssertionError(cls.s["errors"])
        cls.data = probe.scenarios()
        cls.base = probe._read(probe.TARGET/"base.result.json")

    def test_unpartitioned_four_plans_real_crossings(self):
        stats,r = self.s["input"],self.s["base"]
        self.assertEqual([4,100,500,180],[stats[k] for k in ("plans","orders","steps","workers")])
        self.assertGreater(stats["dependencies"],0)
        self.assertGreater(stats["multitrade"],0)
        self.assertEqual("unknown",r["original_status"])
        self.assertEqual("feasible",r["status"])
        self.assertGreaterEqual(r["accepted"],2)
        self.assertGreater(r["crossed_units"],0)
        self.assertGreater(r["crossed_plants"],0)
        self.assertGreater(r["borrowed"],0)
        self.assertGreater(r["briefing_groups"],0)
        self.assertGreater(r["history_matched_minutes"],0)
        self.assertGreater(r["prior_minutes"],0)
        for tier in ("equipment","unit","plant"):
            self.assertGreater(r["transfer_counts"][tier],0)
        self.assertGreater(r["required"],stats["by_priority"]["P0"])
        self.assertEqual(r["by_priority"]["P0"],stats["by_priority"]["P0"])
        self.assertLess(r["selected"],stats["orders"])
        self.assertGreaterEqual(len(r["example_plans"]),2)

    def test_focus_changes_tradeoff_without_changing_input_constraints(self):
        compared = deepcopy(self.data["focus"])
        self.assertTrue(compared["plans"][2].pop("key_unit"))
        self.assertEqual(self.data["base"],compared)
        a,b,d = self.s["base"],self.s["focus"],self.s["delta"]
        self.assertGreater(b["by_plan"]["J3"],a["by_plan"]["J3"])
        self.assertTrue(d["added"] and d["removed"])
        self.assertEqual(b["selected"]-a["selected"],len(d["added"])-len(d["removed"]))
        self.assertGreater(d["transfer_minutes"],0)
        self.assertGreater(d["overtime_minutes"],0)
        self.assertEqual(a["required"],b["required"])

    def test_certificate_bound_is_independent_of_solver_status(self):
        r = self.s["shortage"]
        self.assertEqual("unknown",r["solver_status"])
        self.assertGreater(r["demand_minutes"],r["capacity_upper_bound"])
        self.assertEqual(180,r["minimum_shortfall"])
        self.assertEqual(0,probe.qualification_bound(self.data["base"])["minimum_shortfall"])
        self.assertTrue(r["old_rows_rejected"])
        # 同一张证的重叠有效期不能重复计入上界。
        trial = deepcopy(self.data["shortage"])
        for person in trial["workers"]:
            if person["id"] in r["eligible_minutes"]:
                person["validity"]["焊工"] *= 2
        self.assertEqual(r["capacity_upper_bound"],probe.qualification_bound(trial)["capacity_upper_bound"])

    def test_prior_job_and_shared_briefing_cannot_be_ignored(self):
        data = deepcopy(self.data["base"])
        rows,briefs = self.base["rows"],self.base["briefings"]
        self.assertFalse(validate_dispatch(data,rows,briefs[1:])["ok"])
        p = self.s["base"]["example_worker"]
        job = next(e for e in data["events"] if e["worker"]==p)
        # 前序日修延长一分钟，出发转场的时段即发生冲突。
        job["finish"] += 1
        check = validate_dispatch(data,rows,briefs)
        self.assertFalse(check["ok"])
        self.assertIn("OVERLAP",str(check["errors"]))


if __name__=="__main__":
    unittest.main()
