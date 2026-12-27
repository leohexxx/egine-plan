"""Fixed-scope joint staffing, travel, standby and objective comparisons."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.joint_support import compare_joint, replay_joint


def scenario():
    return json.loads((Path(__file__).resolve().parents[1] / "examples" / "joint_support.json")
                      .read_text(encoding="utf8"))


def timeslots(size=1, duration=120, location2="机组甲"):
    case = scenario()
    case["workers"] = []
    case["support_pool"] = [dict(id=f"S{i+1}", trades={"焊工": 2}, normal=[[480, 1080]])
                            for i in range(size)]
    case["rules"].update(max_work=480, rolling=540, rest=180)
    for i, p in enumerate(case["plans"]):
        p.update(begin=(480, 840)[i], window=duration)
        if i:
            p["unit"] = location2
        o = p["orders"][0]
        o["equipment"] = "设备"
        o["steps"] = [dict(id="1", start=1, end=2, minutes=duration, split=False,
                           change=False, crew={"焊工": size})]
    return case


class JointSupportTests(unittest.TestCase):
    def test_q21_only_welder_is_protected_across_roles(self):
        data = scenario()
        original = deepcopy(data)
        result = compare_joint(data)
        self.assertEqual(data, original)
        self.assertTrue(result["search_complete"])
        self.assertFalse(result["optimality_proven"])
        for key in ("support", "time", "time_balanced", "overtime", "overtime_balanced"):
            with self.subTest(candidate=key):
                sol = result[key]
                crew = sol["rows"][0]["crew"]
                self.assertEqual(crew["钳工"], ["W2"])
                self.assertEqual(crew["焊工"], ["W1"])
                self.assertTrue(replay_joint(data, sol)["ok"])
        # The same person cannot fill both jobs even if highly qualified.
        data["workers"] = data["workers"][:1]
        self.assertFalse(compare_joint(data)["verified"])

    def test_q21_prior_work_keeps_sole_welder_available_for_next_plan(self):
        case = scenario()
        for p in case["plans"]:
            p.update(begin=480, window=60)
        case["plans"][0]["orders"][0]["steps"][0] = dict(
            id="1", start=1, end=2, minutes=60, crew={"钳工": 1})
        case["plans"][1]["orders"][0]["steps"][0]["crew"] = {"焊工": 1}
        case["support_pool"] = []
        result = compare_joint(case)
        self.assertEqual(result["support"]["rows"][0]["crew"], {"钳工": ["W2"]})
        self.assertEqual(result["support"]["rows"][1]["crew"], {"焊工": ["W1"]})
        case["workers"][0]["validity"] = {"焊工": [[480, 539]]}
        self.assertNotIn("support", compare_joint(case))

    def test_q21_qualification_before_preference_then_main_trade(self):
        case = scenario()
        case["workers"].append(dict(id="W3", trades={"焊工": 3}, main="焊工",
                                    normal=[[480,540]], history=["SA"]))
        case["workers"].append(dict(id="W4", trades={"焊工": 4}, main="焊工",
                                    normal=[[480,540]], history=["SA"], reserve=True))
        def welders():
            return compare_joint(case)["support"]["rows"][0]["crew"]["焊工"]
        self.assertEqual(welders(), ["W3"])
        case["workers"][2]["trades"]["焊工"] = 1
        self.assertEqual(welders(), ["W1"])

    def test_q30_time_and_overtime_comparable_roster_and_original_windows(self):
        case = scenario()
        r = compare_joint(case)
        self.assertEqual((r["time"]["makespan"], r["time"]["overtime"]), (150, 60))
        self.assertEqual((r["overtime"]["makespan"], r["overtime"]["overtime"]), (240, 0))
        self.assertEqual(r["comparison_support"], ["S1"])
        for key in ("time", "time_balanced", "overtime", "overtime_balanced"):
            sol = r[key]
            self.assertEqual(sorted(sol["support"]), ["S1"])
            self.assertEqual(sol["selected"], ["A", "B"])
            self.assertLessEqual(sol["resume"]["J2"], 720)
            self.assertTrue(sol["timeline"]["ok"])
        case["tolerances"]["time"] = 60
        loose = compare_joint(case)
        self.assertEqual((loose["time_balanced"]["makespan"], loose["time_balanced"]["overtime"]),
                         (210, 30))
        self.assertEqual(loose["time"]["makespan"], 150)

    def test_q30_overtime_on_transfer_and_plan_permission(self):
        case = scenario()
        case["support_pool"] = case["support_pool"][:1]
        case["plans"][1]["overtime"] = []
        result = compare_joint(case)
        # Travel from 600 to 630 would count as overtime even if work starts at 630.
        self.assertEqual(result["time"]["resume"]["J2"], 720)
        self.assertEqual(result["time"]["overtime"], 0)

    def test_q63_three_people_two_orders_twelve_person_hours(self):
        case = timeslots(size=3)
        result = compare_joint(case)
        sol = result["support"]
        self.assertEqual((sol["added"], sol["added_minutes"]), (3, 12 * 60))
        self.assertEqual(sol["by_trade"], {"焊工": 3})
        for worker in sol["support"].values():
            self.assertEqual(worker["gaps"], [[600, 840]])
            self.assertEqual(worker["wait"], 0)
            self.assertEqual(len(worker["periods"]), 2)
        self.assertTrue(replay_joint(case, sol)["ok"])

    def test_q63_factory_transfer_and_failed_return_block_reuse(self):
        case = timeslots()
        middle = deepcopy(case["plans"][1])
        middle.update(plant="热轧", unit="机组丙", plan="J3", begin=660, window=120)
        middle["orders"][0].update(id="C", standard="SC")
        case["plans"].append(middle)
        sol = compare_joint(case)["support"]
        self.assertEqual(sol["added"], 1)
        self.assertEqual(sol["support"]["S1"]["transfer"], 120)
        self.assertEqual(sol["added_minutes"], 480)
        middle["begin"] += 30
        none = compare_joint(case)
        self.assertEqual(none["status"], "unknown")
        self.assertNotIn("support", none)
        case["support_pool"].append(dict(id="S2", trades={"焊工": 2}, normal=[[480,1080]]))
        self.assertEqual(compare_joint(case)["support"]["added"], 2)

    def test_q63_rolling_and_continuous_hours_change_the_number_needed(self):
        for rule in ("max_work", "rolling"):
            with self.subTest(rule=rule):
                case = timeslots()
                case["rules"].update(rest=480)
                case["rules"][rule] = 239
                case["support_pool"].append(dict(id="S2", trades={"焊工": 2}, normal=[[480,1080]]))
                sol = compare_joint(case)["support"]
                self.assertEqual(sol["added"], 2)
                case["rules"][rule] = 240
                self.assertEqual(compare_joint(case)["support"]["added"], 1)

    def test_q63_briefing_union_once_and_occupied(self):
        case = timeslots()
        case["plans"] = case["plans"][:1]
        p = case["plans"][0]
        p.update(window=270)
        a = p["orders"][0]
        a.update(team="小组", briefing=30)
        p["orders"].append(dict(a, id="C", standard="SC"))
        sol = compare_joint(case)["support"]
        self.assertEqual(len(sol["briefings"]), 1)
        self.assertEqual(sol["support"]["S1"]["briefing"], 30)
        self.assertEqual(sol["added_minutes"], 270)

    def test_q64_headcount_precedes_minutes(self):
        case = timeslots(location2="机组乙")
        case["support_pool"].append(dict(id="S2", trades={"焊工": 2}, normal=[[480,1080]]))
        result = compare_joint(case)
        self.assertEqual((result["support"]["added"], result["support"]["added_minutes"]), (1,270))
        self.assertIn((2,240), [(s["added"], s["added_minutes"]) for s in result["frontier"]])

    def test_q64_minimum_occupied_hours_includes_only_explicit_standby(self):
        case = timeslots(size=2)
        for i in range(2):
            case["support_pool"].append(dict(id=f"B{i}", trades={"焊工": 2}, normal=[[480,1080]],
                standby=[dict(plant="冷轧", unit="机组甲", equipment="设备", begin=600, finish=720)]))
        # Reverse the candidate order to prove the output isn't the first legal roster.
        case["support_pool"].reverse()
        sol = compare_joint(case)["support"]
        self.assertEqual((sol["added"], sol["added_minutes"]), (2,8*60))
        self.assertEqual(set(sol["support"]), {"S1", "S2"})
        case["support_pool"] = case["support_pool"][:2]
        sol = compare_joint(case)["support"]
        self.assertEqual((sol["added"], sol["added_minutes"]), (2,12*60))
        self.assertEqual(sum(s["wait"] for s in sol["support"].values()), 240)

    def test_q64_tampered_minutes_or_missing_project_fails_replay(self):
        case = scenario()
        sol = compare_joint(case)["support"]
        for key, value in [("added_minutes", 120), ("added", 0), ("rows", sol["rows"][:1]),
                           ("timeline", {}), ("support", {})]:
            with self.subTest(field=key):
                self.assertFalse(replay_joint(case, {**sol, key: value})["ok"])

    def test_budget_is_never_a_proof(self):
        case = scenario()
        r = compare_joint(case, max_nodes=1)
        self.assertEqual(r["status"], "unknown")
        self.assertFalse(r["search_complete"])
        self.assertFalse(r["optimality_proven"])
        self.assertNotIn("support", r)
        r = compare_joint(case, max_nodes=10)
        self.assertFalse(r["search_complete"])
        self.assertTrue(r["verified"])
        self.assertFalse(r["optimality_proven"])

    def test_simulated_pool_is_disjoint_single_trade_and_planning_only(self):
        for attrs in [dict(trades={"电工": 1, "钳工": 1}), dict(id="W1"), dict(reserve=True)]:
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                case = scenario()
                case["support_pool"][0].update(attrs)
                compare_joint(case)
        with self.assertRaises(ValueError):
            compare_joint(dict(scenario(), stage="executing"))


if __name__ == "__main__":
    unittest.main()
