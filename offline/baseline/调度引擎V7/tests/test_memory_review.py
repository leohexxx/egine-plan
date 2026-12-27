"""Small independent boundary probes for GA restart, constraints and comparison clocks."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from planner.memory_ga import clean, digest, solve
from planner.rapid import MaskNetwork
from planner.verify import check_schedule


def short_plan():
    return dict(plan="P1", plant="A", unit="U", equipment="E", type="短班",
                window=60, tick=30, delivery=0, restart=0,
                orders=[dict(id="O1", standard="S1", version="v1", priority="P0",
                             steps=[dict(id="s", minutes=30, start=1, end=2, crew={"焊": 1})])],
                workers=[dict(id="W", trades={"焊": 1})],
                rules=dict(max_work=60, rolling=60, rest=480, night=[], transfer=[5, 10, 15]))


class MemoryBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.plan = short_plan()
        self.record = solve(self.plan, evaluations=1)["record"]

    def test_refuse_multi_plan_even_when_equipment_codes_match(self):
        d = self.plan
        d["plans"] = [short_plan(), dict(short_plan(), plan="P2")]
        with self.assertRaises(ValueError):
            clean(d)
        del d["plans"]
        for key in ("plant", "unit", "plan"):
            with self.subTest(field=key), self.assertRaises(ValueError):
                other = dict(d["orders"][0], id="O2", standard="S2", **{key: "OTHER"})
                clean(dict(d, orders=d["orders"] + [other]))

    def test_no_foreign_assignment_under_same_root(self):
        for key in ("plant", "unit", "plan"):
            with self.subTest(field=key), self.assertRaises(ValueError):
                data = short_plan()
                data["orders"][0][key] = "OTHER"
                solve(data, record=self.record, evaluations=1)

    def test_reject_issued_active_and_completed_work(self):
        for fields in (dict(stage="issued"), dict(started=True), dict(completed=True),
                       dict(now=0), dict(actual_begin=0),
                       dict(actual_rows=self.record["rows"]),
                       dict(published_briefings=[dict(plan="P1", begin=0, finish=30)])):
            with self.subTest(keys=list(fields)), self.assertRaises(ValueError):
                clean(dict(self.plan, **fields))
        for child in ("order", "step"):
            for key, value in (("executed", True), ("actual_begin", 0)):
                with self.subTest(child=child, key=key), self.assertRaises(ValueError):
                    d = short_plan()
                    item = d["orders"][0]
                    if child == "step":
                        item = item["steps"][0]
                    item[key] = value
                    clean(d)

    def test_refuse_additional_certificates_outside_trade_qualification(self):
        # A trade alone is not proof of another explicitly requested certificate.
        for child in ("order", "step"):
            with self.subTest(child=child), self.assertRaises(ValueError):
                d = short_plan()
                item = d["orders"][0]
                if child == "step":
                    item = item["steps"][0]
                item["certificates"] = {"焊": ["特殊资质"]}
                solve(d, evaluations=1)

    def test_no_false_empty_success_for_pending_required_work(self):
        self.plan["orders"][0]["priority"] = "P2"
        self.plan.update(required_remaining=["O1"], workers=[])
        with self.assertRaises(ValueError):
            clean(self.plan)
        with self.assertRaises(ValueError):
            clean(dict(short_plan(), orders=[]))

    def test_temporary_scope_neither_inherits_nor_produces_memory(self):
        for source in ("plan", "order"):
            d = short_plan()
            if source == "plan":
                d["temporary_exceptions"] = [{"order": "O1"}]
            else:
                d["orders"][0]["approved_exception"] = True
            with self.subTest(source=source):
                result = solve(d, record=self.record, evaluations=3)
                self.assertTrue(result["verified"])
                self.assertFalse(result["memory"]["used_for_search"])
                self.assertFalse(result.get("record"))

    def test_inherited_equipment_change_prevents_transfer(self):
        changed = dict(self.plan, equipment="另一台设备")
        result = solve(changed, record=self.record, evaluations=2, replay_only=True)
        self.assertTrue(result["verified"])
        self.assertEqual(0, result["memory"]["matched"])
        self.assertEqual(0, result["memory"]["pinned"])
        self.assertFalse(result["memory"]["used_for_search"])

    def test_replay_missing_score_recomputes(self):
        record = deepcopy(self.record)
        del record["score"], record["checksum"]
        record["checksum"] = digest(record)
        out = solve(self.plan, record=record, evaluations=2, replay_only=True)
        self.assertFalse(out["memory"]["exact_reuse"])
        self.assertEqual(2, out["attempts"])
        self.assertTrue(out["verified"])

    def test_legacy_record_without_equipment_requires_identical_input(self):
        legacy = deepcopy(self.record)
        del legacy["checksum"], legacy["equipment"]
        legacy["checksum"] = digest(legacy)
        same = solve(self.plan, record=legacy, evaluations=2, replay_only=True)
        self.assertTrue(same["memory"]["exact_reuse"])
        for change in (dict(equipment="设备二"), dict(plan="第二次停机")):
            with self.subTest(change=change):
                d = dict(self.plan, **change)
                result = solve(d, record=legacy, evaluations=2, replay_only=True)
                self.assertEqual(2, result["attempts"])
                self.assertFalse(result["memory"]["used_for_search"])
                self.assertFalse(result["memory"]["exact_reuse"])

    def test_replay_must_fit_wall_budget(self):
        # A simulated clock puts setup beyond the limit, without sleeping or load sensitivity.
        with patch("planner.memory_ga.perf_counter", side_effect=iter(range(100))):
            result = solve(self.plan, record=self.record, evaluations=1, seconds=0.5, replay_only=True)
        self.assertEqual("unknown", result["status"])
        self.assertFalse(result["memory"]["exact_reuse"])
        self.assertFalse(result["verified"])
        self.assertNotIn("rows", result)
        self.assertFalse(result.get("record"))

    def test_late_improvement_cannot_replace_prior_verified_result(self):
        # W1 and W2 both qualify. The first decode uses W1 with no history.
        # A better W2 assignment arrives outside the budget. Keep only W1.
        d = short_plan()
        d["workers"] = [dict(id="W1", trades={"焊": 1}),
                        dict(id="W2", trades={"焊": 1}, history=["S1"])]
        first = [dict(order="O1", step="s", begin=0, finish=30, crew={"焊": ["W1"]})]
        second = [dict(first[0], crew={"焊": ["W2"]})]
        clock = [0]

        def decode(*args):
            clock[0] += 1
            return first if clock[0] == 1 else second

        with patch("planner.memory_ga.perf_counter", side_effect=lambda: clock[0]), \
                patch.object(MaskNetwork, "decode", side_effect=decode):
            result = solve(d, evaluations=2, seconds=1.5)
        self.assertEqual(2, result["attempts"])
        self.assertEqual(first, result["rows"])
        self.assertEqual(first, result["record"]["rows"])
        self.assertEqual(1, len(result["improvements"]))
        self.assertEqual(1, result["first_seconds"])

    def test_paired_budget_seed_and_common_random_tail(self):
        # This checks the decoder calls, not just the labels in the exported summary.
        d = dict(self.plan, plan="P2")
        snapshot = deepcopy(d)
        state = deepcopy(self.record)
        original = MaskNetwork.decode

        def observe(record):
            trace = []

            def decode(net, genes, pinned):
                trace.append((tuple(genes), len(pinned)))
                return original(net, genes, pinned)

            with patch.object(MaskNetwork, "decode", new=decode):
                result = solve(d, record=record, seed=19, evaluations=10, population=8)
            self.assertEqual(10, len(trace))
            self.assertEqual(10, result["attempts"])
            self.assertEqual(2, result["crossovers"])
            self.assertEqual([], check_schedule(d, result["rows"]))
            self.assertTrue(result["verified"])
            return result, trace

        cold, left = observe(None)
        warm, right = observe(self.record)
        self.assertEqual(cold["origin"], warm["origin"])
        self.assertEqual(0, left[0][1])
        self.assertEqual(1, right[0][1])
        self.assertEqual(left[3:8], right[3:8])
        self.assertEqual(d, snapshot)
        self.assertEqual(self.record, state)

    def test_changed_worker_cap_and_changed_longest_prerequisite(self):
        d = short_plan()
        first = d["orders"][0]
        first["priority"] = "P2"
        d["orders"].append(dict(first, id="O2", standard="S2", priority="P0",
                                requires=[dict(order="O1", node=2, at=1)],
                                steps=deepcopy(first["steps"])))
        old = solve(d, evaluations=1)
        self.assertEqual(["O1", "O2"], old["score"]["selected"])
        d["rules"]["max_work"] = 30
        reduced = solve(d, record=old["record"], replay_only=True, evaluations=3)
        self.assertEqual("unknown", reduced["status"])
        self.assertFalse(reduced["verified"])
        self.assertFalse(reduced.get("record"))
        d["rules"]["max_work"] = 60
        first["steps"][0]["minutes"] = 60
        longer = solve(d, record=old["record"], replay_only=True, evaluations=3)
        self.assertFalse(longer["verified"])
        self.assertEqual(0, longer["memory"]["pinned"])
        self.assertFalse(longer.get("record"))
