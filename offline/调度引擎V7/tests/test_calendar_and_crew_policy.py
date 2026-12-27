"""Synthetic examples for explicit calendar, workload and crew policies."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.alternatives import alternatives
from planner.calendar_policy import apply_calendars
from planner.dispatch import dispatch, validate_dispatch
from planner.inputs import normalize
from planner.multistart import solve, replay
from planner.rescue import recommend_rescue
from planner.source import prepare_source
from planner.timeline import audit_timeline, audit_rows
from planner.workload import load_groups, load_report


def sample(name):
    return json.loads((Path(__file__).resolve().parents[1] / "examples" / (name + ".json")).read_text("utf8"))


def rules():
    return dict(max_work=600, rest=480, rolling=840, transfer=[10, 20, 30], night=[[0, 360], [1320, 1440]])


def joint():
    base = sample("dispatch")
    plan = base["plans"][0]
    plan["orders"] = plan["orders"][:1]
    plan["orders"][0]["briefing"] = 0
    plan["orders"][0]["steps"][0].update(minutes=60, change=False)
    workers = base["workers"][:2]
    for w in workers:
        w.pop("normal")
    return dict(base, plans=[plan], workers=workers, company_calendars={"甲": dict(normal=[[480, 900]])})


class CalendarTests(unittest.TestCase):
    def test_q24_separate_lunch_and_personal_override(self):
        tpl = {"甲": dict(normal=[[480, 720], [840, 1080]]),
               "乙": dict(normal=[[540, 780], [900, 1140]])}
        people = [dict(id="A", company="甲"), dict(id="B", company="乙"),
                  dict(id="C", company="甲", normal=[[600, 800]])]
        data = dict(rules=rules(), company_calendars=tpl, workers=people,
                    events=[dict(worker=w["id"], begin=720, finish=780) for w in people])
        before = deepcopy(data)
        checked = audit_timeline(data)
        self.assertEqual(before, data)
        self.assertEqual(1, len(checked["errors"]))
        self.assertIn("A SHIFT", checked["errors"][0])
        for wid, origin in zip(("A", "B", "C"), ("company", "company", "worker")):
            person = checked["workers"][wid]
            self.assertEqual(origin, person["calendar_origin"])
            self.assertEqual(0, person["shift_offset"])
            self.assertEqual(60 if wid == "A" else 0, person["totals"]["overtime"])
        expanded = apply_calendars(data)
        self.assertEqual(expanded, apply_calendars(expanded))
        self.assertFalse(audit_timeline(dict(data, workers=[dict(id="A", company="丙")]))["ok"])

    def test_q24_q34_licensed_shift_preserves_length_and_break(self):
        normal = [[480, 720], [840, 1080]]
        template = dict(shifts={"白": normal, "夜": [[1320, 1800]]})
        worker = dict(id="A", company="甲")
        data = dict(workers=[worker], rules=rules(), company_calendars={"甲": template},
                    events=[dict(worker="A", begin=390, finish=630), dict(worker="A", begin=750, finish=990)])
        self.assertFalse(audit_timeline(data)["ok"])
        template["shift_flex"] = dict(earlier=120, later=120, step=30)
        actual = audit_timeline(data)
        self.assertTrue(actual["ok"], str(actual))
        info = actual["workers"]["A"]
        self.assertEqual(("白", -90), (info["shift"], info["shift_offset"]))
        self.assertEqual(normal, info["reference_normal"])
        self.assertEqual([[390, 630], [750, 990]], info["actual_normal"])
        self.assertEqual(0, actual["totals"]["overtime"])
        worker["shift"] = "白"
        self.assertFalse(audit_timeline(data)["ok"])
        worker["shift_flex"] = template["shift_flex"]
        self.assertTrue(audit_timeline(data)["ok"])
        data["events"][0]["begin"] = 359
        self.assertFalse(audit_timeline(data)["ok"])
        data["events"][0]["begin"] = 389
        self.assertFalse(audit_timeline(data)["ok"])  # 步长不允许取 -91

    def test_q34_night_normal_and_day_relief(self):
        d = joint()
        d["company_calendars"]["甲"] = dict(shifts={"白": [[480, 510]], "后": [[510, 540]]})
        d["workers"][0]["shift"] = "白"
        d["workers"][1]["shift"] = "后"
        d["rules"].update(handover=10)
        d["company_calendars"]["甲"]["shifts"]["后"] = [[500, 540]]
        d["plans"][0]["orders"][0]["steps"][0].update(change=True)
        d["min_segment"] = 30
        got = dispatch(d)
        self.assertEqual("feasible", got["status"], str(got))
        self.assertEqual(["白", "后"], [got["timeline"]["workers"][k]["shift"] for k in ("W1", "W2")])
        self.assertEqual(0, got["timeline"]["totals"]["overtime"])
        self.assertEqual(10, got["timeline"]["totals"]["transfer"])
        night = dict(rules=rules(), company_calendars={"乙": dict(shifts={"夜": [[1320, 1800]]},
                                                                overtime=[[1800, 1860]])},
                     workers=[dict(id="夜班", company="乙")],
                     events=[dict(worker="夜班", begin=1320, finish=1860, overtime=[[1800, 1860]])])
        report = audit_timeline(night)
        self.assertTrue(report["ok"])
        self.assertEqual((480, 60), (report["totals"]["night"], report["totals"]["overtime"]))

    def test_q29_no_implicit_grants_or_limit_relaxation(self):
        d = joint()
        template = d["company_calendars"]["甲"]
        template["normal"] = [[480, 510]]
        plan = d["plans"][0]
        self.assertNotEqual("feasible", dispatch(d)["status"])
        plan.update(overtime=[[510, 540]])
        self.assertNotEqual("feasible", dispatch(d)["status"])
        template.update(overtime=[[510, 570]])
        accepted = dispatch(d)
        self.assertEqual("feasible", accepted["status"], str(accepted))
        self.assertEqual(30, accepted["timeline"]["totals"]["overtime"])
        for grant in ([], [[510, 539]]):
            plan["overtime"] = grant
            self.assertFalse(validate_dispatch(d, accepted["rows"], [])["ok"])
            self.assertNotEqual("feasible", dispatch(d)["status"])
        plan.pop("overtime")
        self.assertFalse(validate_dispatch(d, accepted["rows"], [])["ok"])
        plan.update(overtime=[[510, 540]])
        for field in ("max_work", "rolling"):
            limited = dict(d, rules={**d["rules"], field: 59})
            self.assertFalse(validate_dispatch(limited, accepted["rows"], [])["ok"])
        for invalid in (dict(d, rules={}), dict(d, strict_overtime=False), dict(d, strict_overtime=1)):
            with self.assertRaises(ValueError):
                apply_calendars(invalid)

    def test_q29_relative_calendar_prunes_and_rechecks(self):
        d = joint()
        plan = dict(d["plans"][0], rules=rules(), start_minute=480, tick=30,
                    company_calendars={"甲": dict(normal=[[0, 30]], overtime=[[30, 60]])},
                    workers=[dict(d["workers"][0], available=[[0, 300]], overtime=[[30, 90]])])
        rows = [dict(order="A", step="1", crew={"钳工": ["W1"]}, begin=0, finish=60)]
        self.assertEqual([[0, 30]], normalize(plan)["workers"][0]["available"])
        self.assertFalse(audit_rows(plan, rows)["ok"])
        plan.update(overtime=[[30, 90]])
        self.assertEqual([[0, 60]], normalize(plan)["workers"][0]["available"])
        audit = audit_rows(plan, rows)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual((480, 30), (audit["events"][0]["begin"], audit["totals"]["overtime"]))
        rows[0]["finish"] = 61
        self.assertFalse(audit_rows(plan, rows)["ok"])
        rows[0]["finish"] = 60
        plan["orders"][0]["steps"][0]["overtime"] = [[30, 59]]
        self.assertFalse(audit_rows(plan, rows)["ok"])

    def test_q29_rescue_cross_checks_both_permissions(self):
        d = dict(rules=rules(), workers=[dict(id="W", trades={"焊": 3}, normal=[[480, 1080]],
                                             overtime=[[1080, 1260]])],
                 strict_overtime=True, request=dict(begin=1080, minutes=120, crew={"焊": 1}))
        self.assertEqual("shortage", recommend_rescue(d)["status"])
        d["request"]["overtime"] = [[1080, 1200]]
        self.assertEqual("recommended", recommend_rescue(d)["status"])
        d["request"]["minutes"] = 180
        self.assertEqual("shortage", recommend_rescue(d)["status"])
        d.update(orders=[dict(id="O", overtime=[[1080, 1260]], crew={"焊": 1})])
        d["request"]["order"] = "O"
        self.assertEqual("shortage", recommend_rescue(d)["status"])

    def test_q24_q29_independent_emergency_uses_its_own_permission(self):
        d = sample("source")
        d["company_calendars"] = {"A": dict(normal=[[0, 120]], overtime=[[120, 180]])}
        for w in d["plan"]["workers"]:
            w["company"] = "A"
        before = deepcopy(d)
        denied = prepare_source(d)
        self.assertEqual(before, d)
        self.assertEqual([[0, 120]], denied["net"]["W1"]["available"])
        self.assertEqual("shortage", denied["rescue"]["status"])
        # 独立抢修请求已用绝对分钟，模型日历、单据与外部占用仍按相对分钟提供。
        d["rescue"]["request"]["overtime"] = [[600, 660]]
        self.assertEqual("recommended", prepare_source(d)["rescue"]["status"])
        for wid in ("W1", "W3"):
            d["occupancies"].append(dict(worker=wid, kind="培训", begin=179, finish=180,
                                         counts_as_work=False))
        self.assertEqual("shortage", prepare_source(d)["rescue"]["status"])

    def test_q29_joint_step_cannot_extend_plan_grant(self):
        d = joint()
        d["company_calendars"]["甲"].update(normal=[[480, 510]], overtime=[[510, 540]])
        plan = d["plans"][0]
        plan.update(overtime=[[510, 540]])
        valid = dispatch(d)
        self.assertEqual("feasible", valid["status"])
        order = plan["orders"][0]
        step = order["steps"][0]
        order["overtime"] = [[510, 539]]
        step["overtime"] = [[510, 570]]
        self.assertFalse(validate_dispatch(d, valid["rows"], [])["ok"])
        self.assertNotEqual("feasible", dispatch(d)["status"])
        order["overtime"] = [[510, 570]]
        step["overtime"] = []
        self.assertFalse(validate_dispatch(d, valid["rows"], [])["ok"])
        self.assertNotEqual("feasible", dispatch(d)["status"])


class TeamTests(unittest.TestCase):
    def test_q18_reassignment_tracks_first_visit_and_daily_affiliation(self):
        data = sample("source")
        # 同一个人同一委托单跨两天，第一次参与仍属于甲组，第二天转乙。
        data["plan"]["workers"][1].update(team="乙", team_periods=[
            {"from": "2026-05-09", "until": "2026-05-10", "team": "甲"},
            {"from": "2026-05-10", "until": "2026-07-01", "team": "乙"}])
        data["scans"].extend([deepcopy(data["scans"][0]),
                              dict(order="O1", date="2026-06-08", event="start", worker="W3")])
        before = deepcopy(data)
        snap = prepare_source(data)
        self.assertEqual(before, data)
        self.assertTrue(snap["plan"]["orders"][0]["scanned"])
        self.assertEqual(dict(visits=1, days=1), snap["experience"]["teams"]["甲"]["S1"])
        self.assertEqual(dict(visits=1, days=2), snap["experience"]["teams"]["乙"]["S1"])
        self.assertEqual({}, snap["plan"]["workers"][2]["history"])
        self.assertEqual({"W1": 1, "W3": 0},
                         {c["worker"]: c["team_jobs"] for c in snap["rescue"]["candidates"]})
        data["plan"]["experience_weights"] = dict(team_days=6)
        again = prepare_source(data)
        self.assertEqual({"S1": 1}, again["plan"]["workers"][2]["team_history_days"])
        self.assertEqual({}, again["plan"]["workers"][2]["team_history"])

    def test_q18_ambiguous_dates_fail_closed(self):
        for begin, end in (("2026-05-09", "2026-06-01"), ("2026-05-11", "2026-06-01"),
                           ("2026-05-10", "2026-05-10"), ("20260510", "2026-06-01")):
            d = sample("source")
            d["plan"]["workers"][1]["team_periods"] = [
                {"from": "2026-05-01", "until": "2026-05-10", "team": "甲"},
                {"from": begin, "until": end, "team": "乙"}]
            with self.assertRaises(ValueError):
                prepare_source(d)

    def test_q48_same_cohort_keeps_zero_load_and_excludes_disparate_staff(self):
        d = joint()
        d["company_calendars"]["乙"] = deepcopy(d["company_calendars"]["甲"])
        d["workers"][1]["busy"] = []
        base = d["workers"][0]
        d["workers"] += [dict(base, id=str(i), **changes) for i, changes in enumerate([
            dict(company="乙"), dict(main="焊工"), dict(trades={"钳工": 2}), dict(available=[[500, 700]]),
            dict(reserve=True), dict(simulated=True), dict(unavailable=[[500, 510]]),
            dict(validity={"钳工": [[480, 510]]}), dict(certificates={"焊工": [[0, 510]]})])]
        d["balance_version"] = 2
        groups = load_groups(d)
        self.assertEqual([["W1", "W2"]], groups["cohorts"])
        for loads, cost in (({"W1": 480}, 480), ({"W1": 420, "W2": 60}, 360),
                            ({"W1": 240, "W2": 240}, 0)):
            self.assertEqual(cost, load_report(groups, loads, [])["spread"])
        report = load_report(groups, {"W1": 60}, [dict(begin=0, finish=30, workers=["W1"])])
        self.assertEqual({"W1": 90, "W2": 0}, report["groups"][0]["minutes"])

    def test_q48_versioned_scoring_and_independent_replay(self):
        d = joint()
        old = alternatives(dict(d, attempts=1))["balanced"]
        self.assertEqual(0, old["costs"]["balance"])
        self.assertNotIn("load_balance", old)
        d["balance_version"] = 2
        new = alternatives(dict(d, attempts=1))["balanced"]
        self.assertEqual(60, new["costs"]["balance"])
        self.assertEqual(old["value"], new["value"])
        self.assertEqual(60, new["soft_score"] - old["soft_score"])
        result = solve(d, attempts=1)
        self.assertTrue(replay(d, result)["ok"])
        self.assertFalse(replay(dict(d, balance_version=1), result)["ok"])
        result["load_balance"]["groups"][0]["minutes"]["W2"] += 1
        self.assertFalse(replay(d, result)["ok"])
        with self.assertRaises(ValueError):
            load_groups(dict(d, balance_version=True))

    def test_q48_dispatch_uses_lower_load_unless_minimizing_people(self):
        d = joint()
        d["balance_version"] = 2
        p = d["plans"][0]
        p["orders"].append(dict(deepcopy(p["orders"][0]), id="B", standard="SB",
                                requires=[dict(order="A", node=2, at=1)]))
        result = solve(d, attempts=1)
        self.assertEqual({"W1": 60, "W2": 60}, result["load_balance"]["groups"][0]["minutes"])
        fewer = solve(dict(d, objective="people"), attempts=1)
        self.assertEqual(1, fewer["people"])
        self.assertEqual(result["resume"], fewer["resume"])

    def test_q77_cooperation_never_relaxes_hard_checks_or_releases_p2(self):
        d = dict(workers=[dict(id="A", trades={"焊": 3}, team="甲", normal=[[0, 180]]),
                          dict(id="B", trades={"钳": 4}, team="乙", normal=[[0, 180]]),
                          dict(id="C", trades={"钳": 3}, team="甲", normal=[[0, 180]])],
                 request=dict(begin=60, minutes=60, crew={"焊": 1, "钳": 1}), rules=rules())

        def selected():
            return [row["worker"] for row in recommend_rescue(d)["selected"]]
        self.assertEqual(["A", "B"], selected())
        d["rescue_weights"] = {"crew_cohesion": 4}
        self.assertEqual(["A", "B"], selected())
        d["rescue_weights"]["crew_cohesion"] = 6
        self.assertEqual(["A", "C"], selected())
        self.assertEqual(1, recommend_rescue(d)["cooperation"]["same_team_pairs"])
        d["request"]["grades"] = {"钳": [4, 1]}
        self.assertEqual(["A", "B"], selected())
        d["request"].pop("grades")
        d.update(orders=[dict(id="P", priority="P2", scanned=False)],
                 events=[dict(worker="C", order="P", begin=60, finish=120)])
        self.assertEqual(["A", "B"], selected())
        self.assertEqual([], recommend_rescue(d)["release"])

    def test_q77_lock_modes_protect_orders_steps_and_events(self):
        d = dict(workers=[dict(id="A", trades={"焊": 3}, normal=[[0, 180]])],
                 request=dict(begin=60, minutes=60, crew={"焊": 1}), rules=rules(),
                 orders=[dict(id="O", priority="P2", scanned=False, steps=[dict(id="S")])],
                 events=[dict(worker="A", order="O", begin=60, finish=120)])
        self.assertEqual(["O"], recommend_rescue(d)["release"])
        for row in (d["orders"][0], d["orders"][0]["steps"][0], d["events"][0]):
            for name in ("lock_workers", "lock_time", "lock_order"):
                row[name] = True
                result = recommend_rescue(d)
                self.assertEqual("shortage", result["status"])
                self.assertEqual([], result["release"])
                row.pop(name)
