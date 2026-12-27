"""业务反例及相邻对照，所有样例仅在内存中运行。"""
from copy import deepcopy
import unittest

from planner.dispatch import dispatch
from planner.forecast import forecast
from planner.joint_support import compare_joint, replay_joint
from planner.rescue import recommend_rescue
from planner.support_scale import search, replay
from planner.timeline import audit_timeline


def rules():
    return dict(max_work=600, rest=480, rolling=840, transfer=[15, 30, 60],
                handover=30, night=[])


def job(order, start, end, plant="甲", kind="work", **fields):
    return dict(order=order, worker="W", begin=start, finish=end, plant=plant,
                unit="U", equipment="E", kind=kind, **fields)


class RescuePolicyTests(unittest.TestCase):
    def test_null_single_step_preserves_known_order_duration(self):
        order = dict(id="J", minutes=120, steps=[dict(id="1", minutes=None, crew={"焊": 1})])
        data = dict(rules=rules(), workers=[dict(id="W", trades={"焊": 2}, normal=[[480, 630]])],
                    orders=[order], request=dict(order="J", begin=600))
        self.assertEqual(recommend_rescue(data)["status"], "shortage")
        data["request"]["minutes"] = 30
        self.assertEqual(recommend_rescue(data)["status"], "invalid")
        order["steps"][0]["minutes"] = 30
        self.assertEqual(recommend_rescue(data)["status"], "invalid")
        order["steps"].append(dict(id="2", minutes=90, crew={"焊": 1}))
        data["request"]["step"] = "1"
        self.assertEqual(recommend_rescue(data)["status"], "recommended")

    def test_order_duration_controls_full_window(self):
        data = dict(rules=rules(), workers=[dict(id="W", trades={"焊": 2}, normal=[[480, 630]])],
                    orders=[dict(id="J", steps=[dict(id="1", minutes=120, crew={"焊": 1})])])
        for request in (dict(minutes=30), dict(finish=630), dict(minutes=121), dict(finish=720.0)):
            with self.subTest(request=request):
                result = recommend_rescue(dict(data, request=dict(order="J", begin=600, **request)))
                self.assertEqual(result["status"], "invalid")
                self.assertFalse(result["selected"])
        for request in ({}, dict(minutes=None), dict(finish=None), dict(minutes=120, finish=720)):
            result = recommend_rescue(dict(data, request=dict(order="J", begin=600, **request)))
            self.assertEqual((result["status"], result["finish"]), ("shortage", 720))
        data["workers"][0]["normal"] = [[480, 720]]
        result = recommend_rescue(dict(data, request=dict(order="J", begin=600, finish=720)))
        self.assertEqual(result["selected"][0]["minutes"], 120)

    def test_conflicting_started_and_scan_protects_predecessors(self):
        order = dict(id="J", priority="P2", scanned=False, requires=[dict(order="K")])
        event = job("J", 480, 600, started=True, split=False, change=False)
        data = dict(rules=rules(), now=510, events=[event],
                    workers=[dict(id="W", trades={"焊": 2}, normal=[[480, 900]])],
                    orders=[order, dict(id="K", priority="P2", scanned=False)],
                    request=dict(begin=540, minutes=30, plant="甲", unit="U",
                                 equipment="E", crew={"焊": 1}))
        saved = deepcopy(data)
        result = recommend_rescue(data)
        self.assertEqual(saved, data)
        self.assertEqual(set(result["protected"]), {"J", "K"})
        self.assertIn("核实", result["protected"]["J"])
        self.assertEqual(result["status"], "shortage")
        self.assertEqual(result["release"], [])
        event.pop("started")
        for field, minute in (("actual_begin", 480), ("actual_begin", 0), ("actual_finish", 510)):
            with self.subTest(field=field, minute=minute):
                event[field] = minute
                result = recommend_rescue(data)
                self.assertEqual(result["status"], "shortage")
                self.assertEqual(result["release"], [])
                self.assertEqual(set(result["protected"]), {"J", "K"})
                event.pop(field)
        event["started"] = True
        event.update(split=True, change=True)
        self.assertEqual(recommend_rescue(data)["status"], "shortage")
        order["scanned"] = True
        self.assertEqual(recommend_rescue(data)["selected"][0]["tier"], 2)


class SupportPolicyTests(unittest.TestCase):
    def test_simulated_peer_cannot_improve_actual_team_score_or_supply_scans(self):
        people = [dict(id=wid, team=team, trades={"焊": 2}, company="甲", normal=[[480, 900]])
                  for wid, team in (("A", "一组"), ("B", "二组"), ("S", "二组"))]
        people[-1]["simulated"] = True
        order = dict(id="J", company="甲", priority="P0", standard="SJ", equipment="E",
                     steps=[dict(id="1", start=1, end=2, minutes=60, crew={"焊": 1})])
        case = dict(rules=rules(), workers=people, tick=30, min_segment=60,
                    experience_weights=dict(team_visits=64, team_days=64),
                    plans=[dict(plan="P", unit="U", plant="甲", begin=480, window=60,
                                delivery=0, restart=0, orders=[order])])
        self.assertEqual(dispatch(case)["rows"][0]["crew"], {"焊": ["A"]})
        people[-1].update(history=["SJ"] * 25, history_days={"SJ": 25})
        self.assertEqual(dispatch(case)["rows"][0]["crew"], {"焊": ["A"]})
        people[-1]["simulated"] = False
        people[-1]["trades"] = {}
        self.assertEqual(dispatch(case)["rows"][0]["crew"], {"焊": ["B"]})
        people[-1]["simulated"] = True
        with self.assertRaisesRegex(ValueError, "模拟人员"):
            forecast(dict(as_of="2026-06-01", workers=people,
                          scan_orders=[dict(id="J", plan="P", standard="SJ")],
                          scans=[dict(date="2026-06-01", worker="S", order="J", event="start")]))

    def test_simulated_history_no_effect_on_search_or_replay(self):
        task = dict(id="1", start=1, end=2, minutes=150, crew={"钳": 1})
        order = dict(id="A", company="甲", team="T", standard="SA", priority="P0",
                     equipment="E", briefing=30, steps=[task])
        plan = dict(plan="P", plant="甲", unit="U", begin=480, window=210,
                    delivery=0, restart=30, orders=[order])
        pool = [dict(id=n, trades={"钳": 3}, normal=[[480, 900]]) for n in ("S1", "S2")]
        case = dict(rules=rules(), tick=30, min_segment=60, plans=[plan],
                    workers=[], support_pool=pool)
        for weights, per_minute in (({}, 2), (dict(experience_weights=dict(
                personal_visits=7, personal_days=5, team_visits=3, team_days=1)), 16)):
            baseline = dict(case, **weights)
            altered = deepcopy(baseline)
            altered["support_pool"][1].update(history=["SA"], history_days={"SA": 2},
                                              team_history=["SA"], team_history_days={"SA": 4})
            before = deepcopy(altered)
            for solve in (compare_joint, search):
                with self.subTest(solve=solve.__name__, weights=weights):
                    plain, scored = solve(baseline), solve(altered)
                    self.assertEqual(plain["support"], scored["support"])
                    self.assertEqual(scored["support"]["match_cost"], 150 * per_minute)
                    self.assertEqual(set(scored["support"]["support"]), {"S1"})
                    ok = (replay_joint(altered, scored["support"]) if solve is compare_joint
                          else replay(altered, scored))
                    self.assertTrue(ok["ok"])
                    self.assertEqual(before, altered)


class ArrivalPolicyTests(unittest.TestCase):
    def setUp(self):
        self.person = dict(id="W", normal=[[0, 3000]])
        self.axis = dict(workers=[self.person], rules=rules(),
                         events=[job("J", 480, 600), job("K", 1920, 2040, "乙")])

    def test_first_arrival_after_full_rest_keeps_history(self):
        self.person.update(normal=[[480, 960], [1920, 2400]], rest_periods=[[1440, 1920]])
        report = audit_timeline(self.axis)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["totals"]["transfer"], 0)
        self.assertEqual(report["totals"]["work"], 240)
        self.assertEqual(report["workers"]["W"]["peak_round"], 120)
        # 历史仍参与 24 小时累计。前一班最后 120 分钟与次日工作同在窗口内。
        self.axis["events"][0].update(begin=720, finish=840)
        self.axis["rules"]["rolling"] = 239
        self.assertIn("ROLLING_24", str(audit_timeline(self.axis)["errors"]))

    def test_incomplete_rest_handover_or_same_day_still_requires_travel(self):
        cases = [
            (dict(rest_periods=[[1441, 1920]]), {}, {}),
            (dict(unavailable=[[1000, 1600]]), {}, {}),
            ({}, {}, dict(handover=True)),
            ({}, dict(begin=1300, finish=1400), dict(begin=1500, finish=1560)),
            ({}, dict(begin=1340, finish=1460), dict(begin=2040, finish=2100)),
            ({}, {}, dict(begin=1200, finish=1320)),
        ]
        for person, first, second in cases:
            with self.subTest(person=person, first=first, second=second):
                data = deepcopy(self.axis)
                data["workers"][0].update(person)
                data["events"][0].update(first)
                data["events"][1].update(second)
                self.assertEqual(audit_timeline(data)["totals"]["transfer"], 60)

    def test_standby_across_midnight_is_not_rest(self):
        self.axis["events"].append(job("待命", 1320, 1800, kind="wait"))
        report = audit_timeline(self.axis)
        self.assertEqual(report["totals"]["transfer"], 60)


class IntervalPolicyTests(unittest.TestCase):
    def test_same_day_interval_direction_and_limit(self):
        p = dict(plan="A", unit="U", category="定修", type="M", date="2026-06-22",
                 start_minute=480, window=240, limits=dict(min_interval_days=7))
        q = dict(p, plan="B", start_minute=720)
        data = dict(as_of="2026-06-01", plans=[q, p])
        plans = forecast(data)["plans"]
        self.assertEqual(plans["A"]["gaps"], dict(previous=None, following=0))
        self.assertEqual(plans["B"]["gaps"], dict(previous=0, following=None))
        self.assertFalse(any(r["usable"] for r in plans.values()))
        q["date"] = "2026-06-29"
        self.assertTrue(all(r["usable"] for r in forecast(data)["plans"].values()))
        q["date"] = p["date"]
        p["limits"]["min_interval_days"] = 0
        self.assertTrue(all(r["usable"] for r in forecast(data)["plans"].values()))
