"""策略边界必须在候选生成之后、比较推荐和历史复用之前再检查一次。"""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from planner.alternatives import alternatives, reconsider
from planner.coordination import cache_record, compare_units, replay
from planner.dispatch import dispatch, validate_dispatch


def scenario():
    path = Path(__file__).resolve().parents[1] / "examples" / "dispatch.json"
    return dict(json.loads(path.read_text(encoding="utf8")), proposals=[], extensions=[], attempts=2)


def one_person():
    data = scenario()
    data["plans"] = data["plans"][1:]
    p = data["plans"][0]
    p["orders"] = [dict(p["orders"][1], priority="P0")]
    p["window"] = 90
    data["workers"] = [data["workers"][2]]
    return data


def with_day_job():
    data = one_person()
    p = data["plans"][0]
    data["events"] = [dict(worker="W3", order="day", category="日修", kind="work",
                           trade="焊工", begin=480, finish=540, latest_finish=660, movable=True,
                           plant=p["plant"], unit=p["unit"], equipment=p["orders"][0]["equipment"])]
    return data


class PublishedPolicyTests(unittest.TestCase):
    def test_execution_is_read_only_everywhere(self):
        data = scenario()
        rec = cache_record(data, dispatch(data))
        for level in ("case", "plan"):
            trial = deepcopy(data)
            values = trial if level == "case" else trial["plans"][0]
            values["stage"] = "executing"
            self.assertIsNone(compare_units(trial)["recommendation"])
            self.assertEqual("review", alternatives(trial)["status"])
            self.assertEqual("review", reconsider(trial, ["E"])["status"])
            self.assertFalse(replay(trial, rec)["used"])
            with self.assertRaises(ValueError):
                cache_record(trial, dispatch(trial))

    def test_locked_order_without_baseline_requires_review(self):
        data = scenario()
        data["plans"][1]["orders"][1]["locked"] = True
        result = compare_units(data)
        self.assertIsNone(result["recommendation"])
        self.assertFalse(result["company"]["verified"])
        self.assertIn("缺少锁定", str(result["company"]["errors"]))
        self.assertNotIn("primary", alternatives(data))
        with self.assertRaises(ValueError):
            reconsider(data, ["E"])

    def test_same_locked_assignment_allowed_but_changed_times_not_allowed(self):
        data = dict(scenario(), stage="issued")
        data["published_rows"] = dispatch(data)["rows"]
        row = next(x for x in data["published_rows"] if x["order"] == "E")
        row["locked"] = True
        self.assertIsNotNone(compare_units(data)["recommendation"])
        row["begin"] += 30
        row["finish"] += 30
        self.assertIsNone(compare_units(data)["recommendation"])
        self.assertNotIn("primary", alternatives(data))
        with self.assertRaises(ValueError):
            reconsider(data, ["E"])

    def test_locked_crew_and_briefing_must_be_preserved(self):
        data = dict(scenario(), stage="issued")
        old = dispatch(data)
        data["published_rows"] = old["rows"]
        row = data["published_rows"][0]
        row.update(started=True, crew={"钳工": ["旧人"]})
        self.assertIsNone(compare_units(data)["recommendation"])
        data["published_rows"] = []
        data["published_briefings"] = old["briefings"]
        data["published_briefings"][0].update(locked=True, workers=["其他人"])
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_unlocked_published_remains_soft(self):
        data = dict(scenario(), stage="issued")
        data["published_rows"] = dispatch(data)["rows"]
        row = data["published_rows"][0]
        row["begin"] -= 30
        report = compare_units(data)
        self.assertIsNotNone(report["recommendation"])
        self.assertEqual(1, report["company"]["costs"]["changes"])
        data["now"] = row["begin"] + 1
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_dependency_protected_from_manual_deferral(self):
        data = scenario()
        d, e = data["plans"][1]["orders"]
        d["priority"] = "P2"
        e["requires"] = [{"order": d["id"], "node": 2, "at": 1}]
        for flag in ("locked", "started", "completed", "scanned"):
            e["steps"][0][flag] = True
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                reconsider(data, [d["id"]])
            e["steps"][0][flag] = False
        e["priority"] = "P1"
        with self.assertRaises(ValueError):
            reconsider(data, [d["id"]])


class CandidatePolicyTests(unittest.TestCase):
    def test_daily_movement_requires_verified_route(self):
        data = with_day_job()
        self.assertEqual("协调日修", compare_units(data)["recommendation"])
        data["events"][0].pop("equipment")
        result = compare_units(data)
        self.assertIsNone(result["recommendation"])
        self.assertIsNone(result["adjust_daily"])

    def test_daily_movement_requires_independent_unstarted_task(self):
        for fields in ({"completed": True}, {"scanned": True}, {"locked": True},
                       {"priority": "P0"}, {"started": True}):
            data = with_day_job()
            data["events"][0].update(fields)
            self.assertIsNone(compare_units(data)["recommendation"])
        data = with_day_job()
        data["now"] = 500
        self.assertIsNone(compare_units(data)["adjust_daily"])
        data = with_day_job()
        data["events"].append(dict(data["events"][0], begin=600, finish=660))
        self.assertIsNone(compare_units(data)["adjust_daily"])

    def test_unverified_not_recommended_or_cached(self):
        data = scenario()
        invalid = dict(dispatch(data), verified=False)
        with patch("planner.coordination.dispatch", return_value=deepcopy(invalid)):
            self.assertIsNone(compare_units(data)["recommendation"])
        with patch("planner.alternatives.dispatch", return_value=deepcopy(invalid)):
            self.assertNotIn("primary", alternatives(data))
            self.assertEqual("review", reconsider(data, ["E"])["status"])
        with self.assertRaises(ValueError):
            cache_record(data, invalid)

    def test_falsely_marked_verified_requires_independent_check(self):
        data = scenario()
        broken = dispatch(data)
        broken["rows"][0]["finish"] += 30
        with patch("planner.alternatives.dispatch", return_value=deepcopy(broken)):
            self.assertNotIn("primary", alternatives(data))
        with patch("planner.coordination.dispatch", return_value=deepcopy(broken)):
            self.assertIsNone(compare_units(data)["recommendation"])
        with self.assertRaises(ValueError):
            cache_record(data, broken)


class CachePolicyTests(unittest.TestCase):
    def test_unchanged_result_copied_not_aliased(self):
        data = scenario()
        rec = cache_record(data, dispatch(data))
        saved = deepcopy(rec)
        replayed = replay(data, rec)
        self.assertTrue(replayed["hit"] and replayed["used"])
        replayed["rows"][0]["begin"] += 30
        self.assertEqual(rec, saved)

    def test_a_still_feasible_edited_schedule_is_not_a_cache_hit(self):
        data = scenario()
        record = cache_record(data, dispatch(data))
        record["rows"].reverse()
        self.assertTrue(validate_dispatch(data, record["rows"], record["briefings"])["ok"])
        result = replay(data, record)
        self.assertFalse(result["hit"] or result["used"] or result["hint_used"])
        self.assertEqual([], result["matched"])

    def test_data_changed_requires_recalculation(self):
        data = scenario()
        record = cache_record(data, dispatch(data))
        old = deepcopy(data)
        data["plans"][0]["orders"][0]["version"] = "v2"
        result = replay(data, record)
        self.assertFalse(result["hit"] or result["used"])
        self.assertNotIn("A", result["matched"])
        self.assertTrue(result["result"]["verified"])
        self.assertNotIn("version", record["plans"][0]["orders"][0])
        self.assertTrue(replay(old, record)["hit"])

    def test_one_time_corrections_never_warm_start(self):
        data = scenario()
        r = dispatch(data)
        record = cache_record(data, r)
        for field, value in (("patches", [1]), ("temporary_exceptions", ["O"]),
                             ("decisions", [{"action": "exclude_once"}])):
            trial = {**data, field: value}
            with self.assertRaises(ValueError):
                cache_record(trial, r)
            result = replay(trial, record)
            self.assertFalse(result["used"])
            self.assertEqual(result["matched"], [])

    def test_only_order_hint_is_reused_when_cold_order_misses_short_window(self):
        data = one_person()
        plan = data["plans"][0]
        plan["window"] = 120
        welder = plan["orders"][0]
        welder["steps"][0]["minutes"] = 30
        later = dict(welder, id="NEW", standard="OTHER", steps=[
            dict(id="1", start=1, end=2, crew={"钳工": 1}, minutes=60)])
        plan["orders"].append(later)
        person = data["workers"][0]
        person["trades"]["钳工"] = 1
        person["validity"] = {"焊工": [[480, 510]]}
        record = cache_record(data, dispatch(data))
        plan["orders"].reverse()
        person["id"] = "替班人员"
        self.assertEqual("unknown", dispatch(data)["status"])
        new = replay(data, record)
        self.assertFalse(new["hit"] or new["used"])
        self.assertTrue(new["hint_used"])
        self.assertEqual(new["result"]["rows"][0]["crew"]["焊工"], ["替班人员"])

    def test_changed_unit_scope_record_cannot_borrow_by_default(self):
        data = one_person()
        data["workers"][0]["company"] = data["plans"][0]["orders"][0]["company"]
        record = cache_record(data, dispatch(data, "unit"))
        data["workers"][0]["company"] = "其他单位"
        result = replay(data, record)
        self.assertFalse(result["used"])
        self.assertEqual("unknown", result["status"])


if __name__ == "__main__":
    unittest.main()
