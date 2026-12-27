"""Independent checks of optional experience weights. All scenarios are synthetic."""
from copy import deepcopy
import json
import math
import unittest

from planner.experience import checked, compare_weights, explain
from planner.memory_ga import clean
from planner.rescue import recommend_rescue
from planner.scoring import penalty
from planner.service import trial
from planner.source import prepare_source
from tools.experience_study import sample, study


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        self.data = sample()
        self.plan = self.data["plan"]

    def configured(self, **weights):
        self.plan["experience_weights"] = weights
        return prepare_source(self.data)

    def test_q18_q77_default_unchanged(self):
        before = deepcopy(self.data)
        result = prepare_source(self.data)
        self.assertEqual(self.data, before)
        self.assertNotIn("experience_policy", result)
        self.assertNotIn("experience_policy", result["rescue"])
        self.assertNotIn("history_days", result["plan"]["workers"][0])
        choice = result["rescue"]["selected"][0]
        self.assertNotIn("preference", choice)
        self.assertEqual("V", choice["worker"])
        self.assertAlmostEqual(16 + 5 * math.log1p(3), choice["score"], places=6)
        o = result["plan"]["orders"][0]
        self.assertEqual([0, 0, 2, 2, 3],
                         [penalty(result["plan"], o, w, "焊") for w in result["plan"]["workers"][:5]])

    def test_q18_q77_sensitivity_by_dimension(self):
        result = study()
        self.assertFalse(result["calibrated"])
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        expected = dict(personal_visits="V", personal_days="D", team_visits="TV",
                        team_days="TD", cross_team="L", combined="V")
        for profile, worker in expected.items():
            with self.subTest(profile=profile):
                r = result["profiles"][profile]
                self.assertEqual("optimal", r["status"])
                self.assertTrue(r["verified"])
                self.assertEqual(30, r["resume"])
                self.assertEqual("recommended", r["rescue"]["status"])
                self.assertEqual({"regular": [worker], "rescue": [worker]},
                                 result["selections"][profile])
                self.assertEqual(r["assignments"][0]["preference"],
                                 r["rescue"]["selected"][0]["preference"])
        td = result["profiles"]["team_days"]["assignments"][0]["preference"]
        self.assertEqual({"personal_visits": 0, "personal_days": 0, "team_visits": 1,
                          "team_days": 9}, td["counts"])
        self.assertEqual(12, td["penalty"])

    def test_q18_cross_team_soft_and_skill_hard(self):
        for change in ("absent", "expired", "low_grade"):
            with self.subTest(change=change):
                data = sample()
                plan = data["plan"]
                plan["experience_weights"] = {"cross_team": 10000}
                local = next(w for w in plan["workers"] if w["id"] == "L")
                if change == "absent":
                    local["available"] = []
                elif change == "expired":
                    local["validity"] = {"焊": [[0, 29]]}
                else:
                    local["trades"]["焊"] = 2
                snapshot = prepare_source(data)
                sol = trial(snapshot["plan"])["solutions"][0]
                self.assertTrue(sol["verified"])
                self.assertNotIn("L", sol["rows"][0]["crew"]["焊"])
                self.assertNotIn("L", [c["worker"] for c in snapshot["rescue"]["candidates"]])
                self.assertEqual("recommended", snapshot["rescue"]["status"])

    def test_q18_score_components_and_no_group_guess(self):
        snap = self.configured(personal_visits=60, personal_days=30,
                               team_visits=12, team_days=12, cross_team=6)
        d = snap["plan"]
        order, worker = d["orders"][0], d["workers"][0]
        result = explain(d, order, worker)
        self.assertEqual(dict(personal_visits=15, personal_days=7, team_visits=3,
                              team_days=3, cross_team=6), result["costs"])
        self.assertEqual(34, result["penalty"])
        self.assertEqual(35, penalty(d, order, dict(worker, main="钳"), "焊"))
        unknown = explain(d, dict(order, team=None), worker)
        self.assertIsNone(unknown["cross_team"])
        self.assertEqual(28, unknown["penalty"])

    def test_q18_q77_self_scans_not_history(self):
        self.data["scans"].append(dict(self.data["scans"][0]))
        self.data["scans"].append(dict(order="O", date="2026-06-01", worker="L", event="start"))
        out = self.configured(personal_visits=120)
        self.assertTrue(out["plan"]["orders"][0]["scanned"])
        self.assertEqual(1, out["experience"]["people"]["L"]["S"]["visits"])
        workers = {w["id"]: w for w in out["plan"]["workers"]}
        self.assertEqual({}, workers["L"]["history"])
        self.assertEqual({}, workers["L"]["team_history_days"])
        self.assertEqual({"S": 3}, workers["V"]["history_days"])
        self.assertEqual("V", out["rescue"]["selected"][0]["worker"])
        with self.assertRaisesRegex(ValueError, "尚未开工"):
            compare_weights(self.data, {"days": {"personal_days": 60}})

    def test_q77_direct_team_days_with_no_duplicate_credit(self):
        workers = [dict(id="A", team="甲", trades={"焊": 3}, normal=[[0, 120]]),
                   dict(id="B", team="乙", trades={"焊": 3}, normal=[[0, 120]]),
                   dict(id="C", team="乙", trades={"钳": 3}, normal=[[0, 120]],
                        history={"S": 2}, history_days={"S": 8})]
        d = dict(workers=workers, rules=self.plan["rules"], experience_weights={"team_days": 90},
                 request=dict(begin=0, minutes=30, crew={"焊": 1}, standard="S"))
        for supplied in (False, True):
            if supplied:
                workers[1].update(team_history={"S": 2}, team_history_days={"S": 8})
            result = recommend_rescue(d)
            candidate = result["selected"][0]
            self.assertEqual("B", candidate["worker"])
            self.assertEqual(8, candidate["preference"]["counts"]["team_days"])
            self.assertEqual(10, candidate["preference"]["penalty"])
            self.assertEqual(2, candidate["team_jobs"])
        d["request"]["certificates"] = {"焊": ["现场焊工资质"]}
        self.assertEqual("shortage", recommend_rescue(d)["status"])

    def test_q18_q77_invalid_weights_and_history(self):
        for wrong in ({}, None, {"team_days": -1}, {"team_visits": 0.1},
                      {"unknown": 1}, {"cross_team": True}, {"personal_days": 10001}):
            with self.subTest(config=wrong), self.assertRaises(ValueError):
                checked(wrong)
        plan = self.configured(personal_days=80)["plan"]
        worker = plan["workers"][0]
        worker["history_days"]["S"] = -1
        with self.assertRaisesRegex(ValueError, "非负整数"):
            penalty(plan, plan["orders"][0], worker, "焊")
        with self.assertRaises(ValueError):
            clean(plan)

    def test_q18_q77_compare_without_mutation(self):
        self.plan["experience_weights"] = {"cross_team": 10}
        before = deepcopy(self.data)
        profiles = {"by_days": {"personal_days": 60}, "local": {"cross_team": 100}}
        result = compare_weights(self.data, profiles)
        self.assertEqual(self.data, before)
        self.assertEqual("L", result["profiles"]["local"]["assignments"][0]["worker"])
        self.assertEqual("D", result["profiles"]["by_days"]["assignments"][0]["worker"])
        self.assertNotIn("winner", result)
        with self.assertRaisesRegex(ValueError, "default"):
            compare_weights(self.data, {"default": {"cross_team": 60}})
