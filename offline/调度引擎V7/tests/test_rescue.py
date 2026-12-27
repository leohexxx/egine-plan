"""抢修试算只产生推荐，不写回排班或委托单。"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.rescue import recommend_rescue


def sample():
    source = Path(__file__).resolve().parents[1] / "examples" / "rescue.json"
    return json.loads(source.read_text(encoding="utf8"))


def worker(name, **fields):
    return {"id": name, "trades": {"焊": 2}, "normal": [[480, 1080]], **fields}


def duty(oid, start=600, end=720, **fields):
    return {"worker": "W", "begin": start, "finish": end, "kind": "work", "order": oid,
            "plant": "一厂", "unit": "U", "equipment": "E", **fields}


def case(**changes):
    return {"rules": sample()["rules"], "workers": [worker("W")], "orders": [],
            "events": [], "now": 570,
            "request": {"begin": 600, "minutes": 60, "standard": "S", "plant": "一厂",
                        "unit": "U", "equipment": "E", "crew": {"焊": 1}}, **changes}


def names(data):
    result = recommend_rescue(data)
    if result["errors"]:
        raise ValueError(result["errors"])
    return [c["worker"] for c in result["selected"]]


class RescueTests(unittest.TestCase):
    def test_tiers_and_no_write(self):
        data = sample()
        before = deepcopy(data)
        result = recommend_rescue(data)
        self.assertEqual(data, before)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual(result["status"], "recommended")
        self.assertEqual([c["tier"] for c in result["selected"]], [0, 0, 1, 2])
        self.assertEqual(result["release"], ["ACTIVE", "WAIT"])
        self.assertEqual(result["selected"][-1]["depart"], 570)
        self.assertTrue(result["selected"][-1]["needs_confirmation"])
        self.assertIn("已扫码", str(result["warnings"]))
        self.assertIn("未补单", str(result["warnings"]))
        data["request"]["crew"]["焊工"] = 3
        self.assertEqual(names(data), ["A", "B", "C"])
        data["request"]["crew"]["焊工"] = 2
        self.assertEqual(recommend_rescue(data)["release"], [])

    def test_reserve_has_same_rank(self):
        data = case(workers=[worker("W", history=["S"]), worker("R", reserve=True, history=["S", "S"])])
        self.assertEqual(names(data), ["R"])
        data["workers"][0]["history"] = ["S", "S", "S"]
        self.assertEqual(names(data), ["W"])

    def test_grade_slot_and_multitrade_matching(self):
        data = case(workers=[worker("A", trades={"钳": 4, "焊": 4}, main="钳"),
                             worker("B", trades={"钳": 1}), worker("C", trades={"钳": 3})])
        data["request"].update(crew={"钳": 2, "焊": 1}, grades={"钳": [3, 1]})
        result = recommend_rescue(data)
        self.assertEqual(result["status"], "recommended")
        self.assertEqual([(c["trade"], c["worker"]) for c in result["selected"]],
                         [("钳", "C"), ("钳", "B"), ("焊", "A")])
        data["workers"].pop()
        result = recommend_rescue(data)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(sum(result["shortage"].values()), 1)
        self.assertEqual(len({c["worker"] for c in result["selected"]}), 2)

    def test_actual_people_only_and_grade_required(self):
        data = case(workers=[worker("W", trades={"焊": 3}, simulated=True), worker("Z")])
        data["request"]["grades"] = {"焊": [3, 1]}
        result = recommend_rescue(data)
        self.assertEqual(result["status"], "shortage")
        self.assertEqual(result["shortage"], {"焊": 1})
        self.assertEqual(result["unfilled"], [{"trade": "焊", "min_grade": 3}])

    def test_certificate_covers_complete_interval(self):
        data = case()
        data["request"]["certificates"] = {"焊": ["证"]}
        self.assertEqual(names(data), [])
        data["workers"][0]["certificates"] = {"证": [[500, 630], [631, 700]]}
        self.assertEqual(names(data), [])
        data["request"].pop("minutes")
        self.assertEqual(recommend_rescue(data)["selected"][0]["available_until"], 630)
        data["workers"][0]["certificates"]["证"][1] = [630, 660]
        data["request"]["finish"] = 660
        self.assertEqual(names(data), ["W"])

    def test_trade_validity_when_no_additional_certificates(self):
        data = case(workers=[worker("W", validity={"焊": [[570, 650]]})])
        self.assertEqual(names(data), [])
        data["request"].pop("minutes")
        self.assertEqual(recommend_rescue(data)["selected"][0]["available_until"], 650)
        data["workers"][0]["validity"]["焊"] = []
        self.assertEqual(names(data), [])

    def test_order_or_direct_request(self):
        data = case(orders=[{"id": "R", "standard": "S", "steps": [
            {"id": "1", "minutes": 90, "crew": {"焊": 1}},
            {"id": "2", "minutes": 120, "crew": {"钳": 1}}]}])
        data["request"] = {"order": "R", "begin": 600}
        self.assertEqual(recommend_rescue(data)["status"], "invalid")
        data["request"]["step"] = "1"
        self.assertEqual(recommend_rescue(data)["finish"], 690)
        self.assertEqual(names(data), ["W"])
        data["request"]["step"] = "2"
        self.assertEqual(recommend_rescue(data)["shortage"], {"钳": 1})

    def test_priority_lock_unknown_and_transitive_protection(self):
        for attrs in ({"priority": "P0"}, {"priority": "P1"}, {"priority": "P2"},
                      {"priority": "P2", "scanned": False, "locked": True}):
            with self.subTest(attrs=attrs):
                data = case(orders=[dict(id="B", **attrs)], events=[duty("B")])
                self.assertEqual(names(data), [])
                self.assertIn("B", recommend_rescue(data)["protected"])
        data = case(orders=[dict(id="A", priority="P0", requires=[{"order": "B"}]),
                            dict(id="B", priority="P2", scanned=False, requires=[{"order": "C"}]),
                            dict(id="C", priority="P2", scanned=False)], events=[duty("C")])
        self.assertEqual(names(data), [])
        self.assertIn("C", recommend_rescue(data)["protected"])

    def test_started_task_must_allow_interruption_and_change(self):
        data = case(orders=[dict(id="B", priority="P2", scanned=True)],
                    events=[duty("B", 480, 720)])
        for flag in ("change", "split", "interruptible", "replaceable", "locked"):
            data["orders"][0]["steps"] = [{flag: flag == "locked"}]
            self.assertEqual(names(data), [])
        data["orders"][0]["steps"] = [{"change": True, "split": True}]
        self.assertEqual(names(data), ["W"])
        data["rules"]["max_work"] = 149
        self.assertEqual(names(data), [])  # 已有 90 分钟不能随暂停建议消失

    def test_unneeded_orders_restored_and_impact_listed(self):
        data = case(orders=[dict(id="C", priority="P2", scanned=False, requires=[{"order": "B"}]),
                            dict(id="B", priority="P2", scanned=False)],
                    events=[duty("C", 900, 960), duty("B")])
        result = recommend_rescue(data)
        self.assertEqual(result["release"], ["B"])
        self.assertEqual(result["impacted"], ["C"])
        self.assertEqual(result["selected"][0]["next_task"]["order"], "C")

    def test_unknown_duration_and_return_trip(self):
        data = case(orders=[dict(id="NEXT", priority="P0")],
                    events=[duty("NEXT", 720, 780, unit="V")])
        data["request"].pop("minutes")
        item = recommend_rescue(data)["selected"][0]
        self.assertEqual((item["available_until"], item["next_task"]["order"],
                          item["next_task"]["begin"], item["next_task"]["depart"]),
                         (690, "NEXT", 720, 690))
        data["request"]["minutes"] = 91
        self.assertEqual(names(data), [])
        data["request"]["minutes"] = 90
        self.assertEqual(names(data), ["W"])

    def test_travel_and_now(self):
        data = case(events=[duty("P", 480, 540, unit="V")])
        self.assertEqual(recommend_rescue(data)["selected"][0]["depart"], 570)
        data["now"] = 571
        self.assertEqual(names(data), [])
        data["now"] = 570
        data["workers"][0]["unavailable"] = [[570, 590]]
        self.assertEqual(names(data), [])

    def test_unknown_duration_checks_future_and_rest(self):
        data = case(workers=[worker("W", busy=[[480, 540], [840, 960]])])
        data["request"].pop("minutes")
        data["rules"]["rolling"] = 300
        item = recommend_rescue(data)["selected"][0]
        self.assertEqual(item["available_until"], 720)
        self.assertEqual(item["next_task"]["begin"], 840)
        self.assertIn("LOCATION", str(item["warnings"]))
        data["workers"][0]["unavailable"] = [[665, 710]]
        self.assertEqual(recommend_rescue(data)["selected"][0]["available_until"], 665)

    def test_night_and_overtime(self):
        data = case(workers=[worker("W", normal=[[1080, 1320]], overtime=[[1320, 1440]])])
        data["request"].update(begin=1290, allow_night=False)
        self.assertEqual(names(data), [])
        data["request"]["allow_night"] = True
        self.assertEqual(names(data), ["W"])
        data["request"]["overtime"] = []
        self.assertEqual(names(data), [])

    def test_team_history_as_supplement(self):
        data = case(workers=[worker("W", team="甲"), worker("X", team="乙"),
                             worker("Z", team="乙", trades={"钳": 3}, history={"S": 5})])
        item = recommend_rescue(data)["selected"][0]
        self.assertEqual((item["worker"], item["team_jobs"]), ("X", 5))
        data["workers"][0]["history"] = {"S": 1}
        self.assertEqual(names(data), ["W"])
        data["rescue_weights"] = {"personal": 0}
        self.assertEqual(names(data), ["X"])

    def test_wait_not_automatically_idle(self):
        data = case(events=[duty("P", kind="wait")], orders=[dict(id="P", priority="P1")])
        self.assertEqual(names(data), [])

    def test_invalid_input_never_zero_gap(self):
        data = case()
        for broken in (case(workers=[worker("W"), worker("W")]), case(rules={}), case(now=601),
                       case(request={"begin": 600, "crew": {"钳": 0}}),
                       case(request={**data["request"], "grades": {"焊": [3, 2]}}),
                       case(events=[duty("B", worker="unknown")])):
            result = recommend_rescue(broken)
            self.assertEqual(result["status"], "invalid")
            self.assertIsNone(result["shortage"])


if __name__ == "__main__":
    unittest.main()
