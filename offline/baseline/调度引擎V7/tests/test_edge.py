"""时间轴和联合排程的交叉边界。用独立的小计划，同时验证构造和复核。"""

import unittest

from planner.dispatch import dispatch, validate_dispatch
from planner.timeline import audit_timeline


def job(start, end, **extra):
    return {"worker": "A", "order": "X", "plant": "钢厂", "unit": "甲", "equipment": "减速机",
            "begin": start, "finish": end, "kind": "work", **extra}


def case(*events):
    return {"tick": 15, "min_segment": 30,
            "rules": {"max_work": 360, "rolling": 420, "rest": 120, "night": [[0, 360]],
                      "transfer": [15, 30, 60], "handover": 20},
            "workers": [{"id": "A", "company": "一", "normal": [[420, 900]],
                         "trades": {"钳": 1}}],
            "events": list(events), "plans": [{
                "plant": "钢厂", "unit": "乙", "plan": "本次停机", "begin": 480, "delivery": 0,
                "restart": 0, "window": 180, "orders": [
                    {"id": "Y", "equipment": "泵", "company": "一", "standard": "泵维标",
                     "priority": "P0", "steps": [
                         {"id": "1", "start": 1, "end": 2, "crew": {"钳": 1}, "minutes": 60}]}]
            }]}


class TimelineEdgeTests(unittest.TestCase):
    def test_round_trip_inside_standby_without_bookend_jobs(self):
        data = case(job(480, 660, kind="wait"), job(540, 600, order="Y", unit="乙"))
        result = audit_timeline(data)
        self.assertEqual(result["errors"], [])
        self.assertEqual([(e["begin"], e["finish"]) for e in result["events"]
                          if e["kind"] == "transfer"], [(510, 540), (630, 660)])
        self.assertEqual(result["totals"]["wait"], 60)
        self.assertEqual(result["totals"]["total"], 180)

    def test_cannot_depart_before_standby_or_miss_return(self):
        for a, b in [(509, 600), (550, 631)]:
            with self.subTest(a=a, b=b):
                data = case(job(480, 660, kind="wait"), job(a, b, order="Y", unit="乙"))
                self.assertIn("OVERLAP", str(audit_timeline(data)["errors"]))

    def test_standby_trip_not_charged_twice_with_adjacent_jobs(self):
        data = case(job(420, 480), job(480, 660, kind="wait"),
                    job(510, 630, order="Y", unit="乙"), job(660, 690))
        result = audit_timeline(data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["totals"]["transfer"], 60)
        self.assertEqual(result["totals"]["wait"], 0)
        self.assertEqual(result["workers"]["A"]["peak_round"], 270)
        data["rules"]["max_work"] = 269
        self.assertIn("MAX_WORK", str(audit_timeline(data)["errors"]))

    def test_relief_after_briefing_even_if_same_order(self):
        data = case(job(480, 510, kind="briefing", equipment="*"), job(540, 600, handover=True))
        result = audit_timeline(data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["totals"]["transfer"], 20)
        data["events"][1]["begin"] = 529
        self.assertIn("OVERLAP", str(audit_timeline(data)["errors"]))

    def test_relief_uses_one_known_route(self):
        data = case(job(480, 500, kind="briefing", equipment="*"),
                    job(530, 600, order="Y", unit="乙", handover=True))
        result = audit_timeline(data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["totals"]["transfer"], 30)
        data["events"][0] = job(480, 530)
        data["events"][1]["unit"] = "甲"
        self.assertEqual(audit_timeline(data)["totals"]["transfer"], 0)

    def test_fully_occupied_standby_does_not_reset_rest(self):
        data = case(job(420, 480), job(480, 660, kind="wait"), job(660, 750))
        data["rules"]["max_work"] = 320
        result = audit_timeline(data)
        self.assertEqual(result["workers"]["A"]["peak_round"], 330)
        self.assertIn("MAX_WORK", str(result["errors"]))
        data["events"].pop(1)
        self.assertEqual(audit_timeline(data)["workers"]["A"]["peak_round"], 90)

    def test_wait_location_warning_and_duplicate_standby(self):
        wait = job(480, 660, kind="wait")
        wait.pop("equipment")
        data = case(wait, job(540, 600, order="Y", unit="乙"))
        self.assertIn("LOCATION", str(audit_timeline(data)["warnings"]))
        data["events"].append(job(540, 560, kind="wait"))
        self.assertIn("OVERLAP", str(audit_timeline(data)["errors"]))


class DispatchEdgeTests(unittest.TestCase):
    def test_dispatch_reserves_both_directions(self):
        data = case(job(480, 660, kind="wait"))
        result = dispatch(data)
        self.assertTrue(result["verified"])
        self.assertEqual(result["rows"][0]["begin"], 510)
        self.assertEqual(result["timeline"]["totals"]["transfer"], 60)
        self.assertEqual(result["timeline"]["totals"]["wait"], 60)
        row = dict(result["rows"][0], begin=585, finish=645)
        self.assertFalse(validate_dispatch(data, [row], [])["ok"])

    def test_malformed_crew_not_counted_as_qualified(self):
        data = case()
        rows = dispatch(data)["rows"]
        for malformed in ({"钳": "A"}, {"钳": [None]}, None, []):
            with self.subTest(crew=malformed):
                rows[0]["crew"] = malformed
                self.assertFalse(validate_dispatch(data, rows, [])["ok"])

    def test_unit_scope_cannot_fall_back_to_company(self):
        data = case()
        rows = dispatch(data)["rows"]
        data["workers"][0]["company"] = "二"
        self.assertFalse(validate_dispatch(data, rows, [], scope="unit")["ok"])
        with self.assertRaises(ValueError):
            validate_dispatch(data, rows, [], scope="unexpected")

    def test_briefing_malformed_roster(self):
        data = case()
        data["plans"][0]["orders"][0].update(briefing=15, team="一班")
        result = dispatch(data)
        self.assertTrue(result["verified"])
        briefings = result["briefings"]
        for malformed in ("A", None, [None], ["A", "A"]):
            with self.subTest(workers=malformed):
                briefings[0]["workers"] = malformed
                self.assertFalse(validate_dispatch(data, result["rows"], briefings)["ok"])
