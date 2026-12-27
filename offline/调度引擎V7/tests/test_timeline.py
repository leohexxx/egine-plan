"""从个人事件直接复核规则，不依赖求解器。"""

from copy import deepcopy
import json
from pathlib import Path
from random import Random
import unittest

from planner.timeline import audit_rows, audit_timeline


def row(begin, finish, **extra):
    return {"worker": "A", "kind": "work", "begin": begin, "finish": finish,
            "order": "O1", "plant": "一厂", "unit": "U", "equipment": "E", **extra}


def example(*events, worker=None, **limits):
    return {
        "rules": {"max_work": 720, "rest": 480, "rolling": 840,
                  "night": [[0, 360], [1320, 1440]], "transfer": [10, 30, 60], **limits},
        "workers": [{"id": "A", "normal": [[-1440, 4320]], **(worker or {})}],
        "events": list(events),
    }


class TimelineTests(unittest.TestCase):
    def valid(self, data):
        result = audit_timeline(data)
        self.assertEqual([], result["errors"])
        self.assertTrue(result["ok"])
        return result

    def rejected(self, data, code):
        result = audit_timeline(data)
        self.assertFalse(result["ok"])
        self.assertIn(code, " ".join(result["errors"]))
        return result

    def test_json_example(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "timeline.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        before = deepcopy(data)
        result = self.valid(data)
        self.assertEqual(data, before)
        self.assertEqual(result, json.loads(json.dumps(result)))
        self.assertEqual({"work": 810, "briefing": 30, "wait": 60, "transfer": 90,
                          "busy": 60, "total": 1050, "normal": 810, "overtime": 180,
                          "night": 300}, result["totals"])
        self.assertEqual(result["workers"]["B"]["shift"], "night")
        self.assertEqual(result["workers"]["A"]["peak_24"], 660)
        data["rules"]["max_work"] = 659
        self.rejected(data, "A MAX_WORK")

    def test_short_breaks_never_pool(self):
        data = example(row(480, 720), row(840, 1080), row(1200, 1201),
                       rest=240, max_work=480)
        report = self.rejected(data, "MAX_WORK")["workers"]["A"]
        self.assertEqual(report["peak_round"], 481)
        data["rules"]["rest"] = 120
        self.assertEqual(self.valid(data)["workers"]["A"]["peak_round"], 240)

    def test_rest_must_be_effective(self):
        data = example(row(0, 300), row(780, 1080), max_work=300,
                       worker={"unavailable": [[630, 640]]})
        self.rejected(data, "MAX_WORK")
        data["workers"][0] = {"id": "A", "normal": [[0, 1080]], "rest_periods": [[300, 779]]}
        self.rejected(data, "MAX_WORK")
        data["workers"][0]["rest_periods"] = [[300, 780]]
        self.assertEqual(self.valid(data)["workers"]["A"]["peak_24"], 600)
        data["rules"]["rolling"] = 599
        self.rejected(data, "ROLLING_24")

    def test_maximum_below_day(self):
        self.rejected(example(max_work=1440), "INPUT")
        result = self.rejected(example(row(-60, 1380), max_work=1439, rolling=1440),
                               "MAX_WORK")
        self.assertEqual(result["workers"]["A"]["peak_24"], 1440)

    def test_past_future_and_midnight(self):
        data = example(row(0, 240), worker={"busy": [[-300, -120], [-180, -60], [300, 360]]},
                       max_work=540, rolling=540)
        result = self.valid(data)
        self.assertEqual(result["totals"]["busy"], 300)
        self.assertEqual(result["workers"]["A"]["peak_round"], 540)
        data["workers"][0]["busy"][-1][1] = 361
        result = self.rejected(data, "ROLLING_24")
        self.assertEqual(result["workers"]["A"]["peak_24"], 541)
        self.assertIn("MAX_WORK", " ".join(result["errors"]))
        data["workers"][0]["busy"] = [[230, 300]]
        self.rejected(data, "OVERLAP")

    def test_window_partial_clipping(self):
        data = example(row(0, 300), row(1200, 1560), rolling=540)
        peak = self.valid(data)["workers"]["A"]["peak_24"]
        self.assertEqual(peak, 540)
        data["rules"]["rolling"] = 539
        self.rejected(data, "ROLLING_24")

    def test_rolling_against_minute_oracle(self):
        # 独立逐分钟枚举，特别覆盖跨午夜、滑窗从长段中间切入的情况。
        random = Random(17)
        for _ in range(25):
            periods, t = [], -800
            occupied = set()
            for _ in range(11):
                a = t + random.randint(0, 240)
                t = a + random.randint(10, 180)
                periods.append(row(a, t))
                occupied.update(range(a, t))
            totals = audit_timeline(example(*periods))["workers"]["A"]
            count = high = 0
            for minute in range(-800, t):
                count += (minute in occupied) - (minute - 1440 in occupied)
                high = max(high, count)
            self.assertEqual(totals["peak_24"], high)
            self.assertEqual(totals["totals"]["night"],
                             sum(not 360 <= m % 1440 < 1320 for m in occupied))

    def test_eligible_shift_with_least_overtime(self):
        data = example(row(1320, 1560), worker={
            "shifts": {"白": [[480, 1080]], "夜": [[1260, 1680]]},
            "overtime": [[1320, 1560]],
        })
        result = self.valid(data)
        self.assertEqual(result["workers"]["A"]["shift"], "夜")
        self.assertEqual(result["totals"]["overtime"], 0)
        self.assertEqual(result["totals"]["night"], 240)
        data["workers"][0]["shift"] = "白"
        self.assertEqual(self.valid(data)["totals"]["overtime"], 240)
        data["workers"][0]["overtime"] = []
        self.rejected(data, "SHIFT")

    def test_overtime_and_night_are_independent(self):
        data = example(row(1260, 1380, allow_night=False),
                       worker={"normal": [[1140, 1350]], "overtime": [[1350, 1380]]})
        self.rejected(data, "NIGHT")
        event = data["events"][0]
        event["allow_night"] = True
        totals = self.valid(data)["totals"]
        self.assertEqual((totals["normal"], totals["overtime"], totals["night"],
                          totals["total"]), (90, 30, 60, 120))
        event["overtime"] = [[1200, 1379]]
        self.rejected(data, "SHIFT")
        event["overtime"] = [[1350, 1380]]
        self.valid(data)
        self.valid(example(row(360, 1320, allow_night=False), max_work=1000, rolling=1000))
        self.rejected(example(row(-1, 1, allow_night=False)), "NIGHT")

    def test_unavailable_and_duplicate_duty(self):
        worker = {"unavailable": [[100, 200], [150, 300]], "available": [[0, 480]]}
        self.valid(example(row(0, 100), row(300, 480), worker=worker))
        self.rejected(example(row(200, 201), worker=worker), "UNAVAILABLE")
        self.rejected(example(row(480, 481), worker=worker), "UNAVAILABLE")
        self.rejected(example(row(0, 150), row(100, 120)), "OVERLAP")
        self.valid(example(row(0, 150), row(150, 180)))

    def test_three_travel_tiers_and_order_exemption(self):
        data = example(
            row(500, 520), row(520, 540, equipment="F"),  # 同单
            row(540, 560, equipment="F", order="O2"),  # 同设备
            row(570, 590, equipment="G", order="O3"),
            row(620, 640, unit="V", order="O4"),
            row(700, 720, plant="二厂", order="O5"),
        )
        data["events"].reverse()
        events = self.valid(data)["events"]
        self.assertEqual([(x["tier"], x["minutes"]) for x in events if x["kind"] == "transfer"],
                         [("equipment", 10), ("unit", 30), ("plant", 60)])
        data["rules"]["max_work"] = 219  # 施工 120 分钟，转场 100 分钟
        self.rejected(data, "MAX_WORK")
        data["rules"].update(max_work=220, rolling=219)
        self.rejected(data, "ROLLING_24")

    def test_handover_first_arrival_and_travel_feasibility(self):
        ordinary = example(row(480, 540), handover=20)
        self.assertEqual(self.valid(ordinary)["totals"]["transfer"], 0)
        ordinary["events"][0]["handover"] = True
        trip = self.valid(ordinary)["events"][0]
        self.assertEqual((trip["begin"], trip["finish"], trip["tier"]), (460, 480, "handover"))
        ordinary["workers"][0]["unavailable"] = [[460, 470]]
        self.rejected(ordinary, "UNAVAILABLE")
        data = example(row(420, 450), row(480, 540, order="O2", unit="V", handover=True),
                       handover=20)
        self.assertEqual(self.valid(data)["totals"]["transfer"], 30)
        data["events"][0]["finish"] = 451
        self.rejected(data, "OVERLAP")

    def test_unspecified_location_warns(self):
        data = example(row(30, 60), worker={"busy": [[-30, 0]]})
        result = self.valid(data)
        self.assertIn("LOCATION", str(result["warnings"]))
        self.rejected(example(row(60, 90, handover=True), transfer=[0, 30, 60]), "HANDOVER")

    def test_transfer_uses_calendar_including_night(self):
        data = example(row(360, 420, handover=True, allow_night=False), handover=30,
                       worker={"normal": [[360, 480]]})
        errors = self.rejected(data, "SHIFT")["errors"]
        self.assertIn("NIGHT", " ".join(errors))
        data["events"][0]["allow_night"] = True
        data["workers"][0]["overtime"] = [[330, 360]]
        totals = self.valid(data)["totals"]
        self.assertEqual((totals["overtime"], totals["night"], totals["transfer"]), (30, 30, 30))

    def test_wait_counts_despite_length(self):
        data = example(row(480, 720), row(720, 900, kind="wait"), row(900, 1140),
                       max_work=659, rest=120)
        result = self.rejected(data, "MAX_WORK")
        self.assertEqual(result["workers"]["A"]["peak_round"], 660)
        self.assertEqual(result["totals"]["wait"], 180)
        data["events"].pop(1)
        self.assertEqual(self.valid(data)["workers"]["A"]["peak_round"], 240)

    def test_wait_replaced_by_outbound_work_and_return(self):
        data = example(row(480, 720), row(720, 900, kind="wait"), row(900, 1140),
                       row(750, 810, order="O2", unit="V"))
        result = self.valid(data)
        totals = result["totals"]
        self.assertEqual((totals["work"], totals["wait"], totals["transfer"], totals["total"]),
                         (540, 60, 60, 660))
        data["events"][-1]["finish"] = 871
        self.rejected(data, "OVERLAP")

    def test_curves_are_not_additive(self):
        data = example(row(0, 40, kind="briefing"), row(10, 50, worker="B", kind="wait"),
                       row(30, 60, worker="C", handover=True))
        data["workers"].extend(dict(id=x, normal=[[0, 120]]) for x in ("B", "C"))
        curves = self.valid(data)["curves"]
        segment = next(r for r in curves if r["begin"] == 20)
        self.assertEqual((segment["construction"], segment["occupied"], segment["wait"]),
                         (1, 2, 1))
        self.assertEqual(curves[-1]["construction"], 1)
        self.assertEqual(curves[-1]["occupied"], 1)

    def test_rows_origin_and_missing_rules(self):
        plan = {"start_minute": 480, "allow_night": False,
                "workers": [{"id": "A", "available": [[0, 600]], "normal": [[0, 480]],
                             "busy": [[-90, -30]]}],
                "orders": [{"id": "O", "steps": [{"id": "S"}, {"id": "G", "kind": "wait"}]}]}
        rows = [{"order": "O", "step": "S", "begin": 0, "finish": 540, "crew": {"钳": ["A"]}},
                {"order": "O", "step": "G", "begin": 540, "finish": 720, "crew": {}}]
        result = audit_rows(plan, rows)
        self.assertEqual(result["status"], "missing_rules")
        self.assertFalse(result["checked"])
        self.assertFalse(result["ok"])
        plan["rules"] = example()["rules"]
        old = deepcopy((plan, rows))
        result = audit_rows(plan, rows)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["status"], "valid")
        self.assertEqual(old, (plan, rows))
        self.assertEqual([x["begin"] for x in result["events"]], [390, 480])
        self.assertEqual(result["totals"]["overtime"], 60)
        self.assertEqual(result["totals"]["wait"], 0)
        self.assertEqual(result["workers"]["A"]["peak_round"], 600)
        self.assertIn("MAX_WORK", str(audit_rows(plan, rows, example(max_work=599)["rules"])["errors"]))
        plan["start_minute"] = 1300
        self.assertIn("NIGHT", str(audit_rows(plan, rows)["errors"]))
        plan.update(allow_night=True, overtime=[])
        self.assertIn("SHIFT", str(audit_rows(plan, rows)["errors"]))

    def test_rows_flexible_shift_and_travel(self):
        plan = {"start_minute": 480, "rules": example()["rules"], "plant": "一厂", "unit": "U",
                "workers": [{"id": "A", "shifts": {"白": [[0, 480]], "夜": [[840, 1320]]}}],
                "orders": [{"id": name, "equipment": name, "steps": [{"id": "S"}]}
                           for name in ("O", "Q")]}
        rows = [{"order": "O", "step": "S", "begin": 0, "finish": 20, "crew": {"钳": ["A"]}},
                {"order": "Q", "step": "S", "begin": 30, "finish": 60, "crew": {"焊": ["A"]}}]
        result = audit_rows(plan, rows)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["totals"]["transfer"], 10)
        self.assertEqual(result["workers"]["A"]["shift"], "白")
        rows[1]["begin"] = 29
        self.assertIn("OVERLAP", str(audit_rows(plan, rows)["errors"]))

    def test_validation(self):
        for data in (example(row(1, 1)), example(row(1, 2, worker="unknown")),
                     example(row(0, 60, kind="transfer")), example(transfer=[1, 2, -1]),
                     example(rest=0), example(rolling=1441), example(night=[[1320, 60]]),
                     example(row(2, 3, allow_night="否")), example(row(2.5, 3)),
                     example(worker={"shifts": {}, "shift": "夜"})):
            with self.subTest(data=data):
                self.rejected(data, "INPUT")
        data = example()
        data["workers"].append({"id": "A", "normal": []})
        self.rejected(data, "INPUT")


if __name__ == "__main__":
    unittest.main()
