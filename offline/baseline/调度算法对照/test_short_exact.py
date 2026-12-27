"""Short-model smoke, independent finite enumeration, and fixed-complement audits."""
from copy import deepcopy
import json
from time import perf_counter
import unittest
from unittest.mock import patch

import boot
import short_exact
from planner.memory_ga import clean, validate
from planner.scoring import metrics, rank
from tools.ga_oracle import OUT, case_pair, enumerate_legal, placement

METHODS = ("CP", "MIP")


def example():
    return clean(json.loads((boot.V7 / "examples/T01_hours.json").read_text(encoding="utf-8")))


def as_rows(key):
    return [dict(order=o, step=s, begin=a, finish=b, crew={k: list(v) for k, v in staff})
            for o, s, a, b, staff in key]


def grouped():
    orders = [dict(id=str(i), standard=f"S{i}", priority="P0" if i == 0 else "P1",
                   steps=[dict(id="s", start=1, end=2, minutes=30,
                               crew={"钳": 2, "焊": 1} if not i else {"钳": 1})])
              for i in range(4)]
    workers = [dict(id=f"W{i}", main="钳" if i % 2 else "焊", trades={"钳": 2, "焊": 2},
                    history=[f"S{i}"]) for i in range(6)]
    return clean(dict(plan="synthetic", tick=30, delivery=0, restart=0,
                      window=60, orders=orders, workers=workers))


class ShortExactTests(unittest.TestCase):
    def run_case(self, d, method, *, base=None, free=None):
        old = deepcopy((d, base))
        trace = []
        deadline = perf_counter() + 3

        def check(rows, briefings, meta):
            self.assertLessEqual(perf_counter(), deadline)
            self.assertEqual([], briefings)
            self.assertFalse(validate(d, rows))
            key = rank(metrics(d, rows))
            self.assertEqual(list(key), meta["rank"])
            if trace:
                self.assertLess(key, trace[-1][0])
            elif base is not None:
                self.assertLess(key, rank(metrics(d, base)))
            trace.append((key, rows))

        report = short_exact.run(d, method, 37, deadline, check, incumbent=base, free=free)
        self.assertEqual(old, (d, base))
        json.dumps(report, allow_nan=False)
        self.assertEqual(len(trace), report["emitted"])
        return report, trace

    def test_t01_compare_backends_and_bounds(self):
        for method in METHODS:
            with self.subTest(method=method):
                report, trace = self.run_case(example(), method)
                self.assertTrue(report["optimality_proven"], report)
                self.assertEqual("exact", report["mode"])
                self.assertEqual((-2, -3, 240, 2), trace[-1][0])
                self.assertEqual(0, report["gap"])
                self.assertEqual(report["objective"], report["bound"])

    def test_all_39_enumerated_cases_match_for_both_engines(self):
        # The V7 archive was built by an independent enumeration of 50,431 legal placements.
        cases = json.loads((OUT / "summary.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual(39, len(cases))
        for case in cases:
            d = clean(case_pair(case["case"], case["seed"])[1])
            for method in METHODS:
                with self.subTest(method=method, case=case["case"], seed=case["seed"]):
                    report, trace = self.run_case(d, method)
                    if case["optimum"] is None:
                        self.assertFalse(trace)
                        self.assertEqual("infeasible", report["status"])
                        self.assertFalse(report["optimality_proven"])
                    else:
                        self.assertTrue(report["optimality_proven"], report)
                        self.assertEqual(case["optimum"], list(trace[-1][0]))

    def test_partial_repair_equals_enumeration_with_complement_fixed(self):
        raw = case_pair("增加跨单搭接与互斥", 122)[1]
        d = clean(raw)
        legal = enumerate_legal(raw)
        improvements = 0
        for free in ({"NA", "NC"}, {"NB", "ND"}, {"NA", "NB", "ND"}, {"NC", "ND"}):
            def fixed(key):
                return tuple(row for row in key if row[0] not in free)
            choices = _partition(legal, fixed)
            # Choose a fixed complement with maximal room for improvement.
            block = max(choices.values(), key=lambda entries: len({legal[k] for k in entries}))
            base = max(block, key=legal.get)
            optimum = min(legal[k] for k in block)
            improvements += int(legal[base] > optimum)
            for method in METHODS:
                with self.subTest(free=free, method=method):
                    result, trace = self.run_case(d, method, base=as_rows(base), free=free)
                    self.assertTrue(result["neighborhood_optimal"], result)
                    self.assertFalse(result["optimality_proven"])
                    actual = trace[-1][0] if trace else legal[base]
                    self.assertEqual(optimum, actual)
                    for _, rows in trace:
                        self.assertEqual(fixed(base), fixed(placement(rows)))
        self.assertGreater(improvements, 0)

    def test_unselected_fixed_order_never_enters(self):
        d = grouped()
        base = [dict(order="0", step="s", begin=0, finish=30, crew={"钳": ["W0", "W1"], "焊": ["W2"]})]
        for method in METHODS:
            r, trace = self.run_case(d, method, base=base, free={"1"})
            self.assertTrue(r["neighborhood_optimal"], r)
            self.assertEqual({"0", "1"}, {row["order"] for row in trace[-1][1]})

    def test_forced_pool_calls_real_backend_and_never_claims_cost_proof(self):
        for method, name, limit in (("CP", "CP_LIMIT", 10), ("MIP", "MIP_LIMIT", 30)):
            with self.subTest(method=method), patch.object(short_exact, name, limit):
                report, trace = self.run_case(grouped(), method)
                self.assertTrue(trace)
                self.assertEqual(report["mode"], "pooled")
                self.assertEqual(report["classes"], 1)
                self.assertFalse(report["optimality_proven"])
                self.assertTrue(report["first_three_proven"], report)
                self.assertFalse(report["cost_proven"])
                self.assertIn(report["raw_status"], ("OPTIMAL", 0))
                self.assertEqual(report["seed_source"], "SGS_current_input")
                self.assertEqual((-3, 0, 30), trace[-1][0][:3])

    def test_reject_invalid_baseline_and_expired_deadline(self):
        for method in METHODS:
            d = grouped()
            report, trace = self.run_case(d, method, base=[], free={"0"})
            self.assertEqual(report["status"], "invalid_incumbent")
            self.assertFalse(trace)
            r = short_exact.run(d, method, 1, perf_counter() - 1,
                                lambda *a: self.fail("late output"))
            self.assertFalse(r["optimality_proven"])
            self.assertEqual(r["status"], "unknown")
            self.assertIsNone(r["raw_status"])

    def test_short_cap_and_night_forbidden(self):
        raw = grouped()
        raw["orders"] = [dict(o, priority="P0") for o in raw["orders"][1:3]]
        raw.update(workers=[raw["workers"][0]], allow_night=False, start_minute=0,
                   rules=dict(max_work=60, rest=480, rolling=60, night=[], transfer=[0, 0, 0]))
        for method in METHODS:
            for condition in (dict(max_work=30), dict(rolling=30), dict(night=[[0, 60]])):
                with self.subTest(method=method, condition=condition):
                    d = clean(dict(raw, rules={**raw["rules"], **condition}))
                    report, trace = self.run_case(d, method)
                    self.assertFalse(trace)
                    self.assertEqual("infeasible", report["status"])
                    self.assertFalse(report["optimality_proven"])

    def test_shift_review_blocks_relaxed_optimum(self):
        d = grouped()
        d.update(rules=dict(max_work=60, rest=480, rolling=60, night=[], transfer=[0, 0, 0]))
        for worker in d["workers"]:
            worker.update(normal=[[0, 10]], overtime=[])
        for method in METHODS:
            report, trace = self.run_case(clean(d), method)
            self.assertFalse(trace)
            self.assertFalse(report["optimality_proven"])
            self.assertIn("SHIFT", report["last_rejection"])
            self.assertEqual(report["status"], "review")


def _partition(legal, fixed):
    blocks = {}
    for key in legal:
        blocks.setdefault(fixed(key), []).append(key)
    return blocks


if __name__ == "__main__":
    unittest.main()
