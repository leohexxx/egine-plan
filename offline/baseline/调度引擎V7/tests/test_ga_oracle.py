"""Read-only acceptance. Never generate a new archive or launch a solver."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from tools.ga_oracle import OUT, audit, enumerate_legal, placement, replay


def sample(index, seed=71):
    path = OUT / f"case-{index:02d}-{seed}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class SmallTransferOracleTests(unittest.TestCase):
    def test_archive_replay_without_optimizers(self):
        with patch("tools.ga_oracle._run", side_effect=AssertionError("solver invoked")):
            summary = replay()
        self.assertEqual(39, summary["pairs"])
        self.assertEqual(39, summary["exact_agreement"])
        self.assertEqual((33, 6), (summary["feasible"], summary["infeasible"]))
        self.assertEqual((15, 12), (summary["rejected_old_worker"], summary["rejected_old_step"]))
        self.assertEqual(0, summary["hard_violations"] + summary["better_than_enumeration"])
        self.assertEqual(summary["runs"]["best"]["verified"], summary["feasible"])

    def test_flexible_worker_counterexample(self):
        pair = sample(13)
        legal = enumerate_legal(pair["plan"])
        self.assertEqual(13, len(legal))
        self.assertEqual((-1, -1, 90, 10), min(legal.values()))
        self.assertEqual((0, -1, 90, 0), legal[placement(pair["selected"]["rows"])])
        self.assertEqual(min(legal.values()), legal[placement(pair["exact"]["primary"])])
        # Assigning the only dual-skilled worker to welding keeps P1.
        by_order = {r["order"]: r["crew"] for r in pair["truth"]["witness"]}
        self.assertEqual({"钳": ["Y"]}, by_order["NA"])
        self.assertEqual({"焊": ["X"]}, by_order["NB"])
        self.assertEqual({"钳": ["Z"]}, by_order["NC"])
        audit(pair, reenumerate=True)

    def test_reject_old_worker_after_personnel_or_qualification_change(self):
        for i in range(1, 6):
            pair = sample(i)
            with self.subTest(scenario=pair["scenario"]):
                rows = pair["comparison"]["runs"]["warm"]["rows"]
                row = next(r for r in rows if r["order"] == "NA")
                row["crew"]["钳"] = ["X"]
                with self.assertRaisesRegex(AssertionError, "legal enumerated"):
                    audit(pair)

    def test_invalidate_changed_step_and_dependent(self):
        for i in (6, 7, 9, 10):
            pair = sample(i)
            with self.subTest(scenario=pair["scenario"]):
                self.assertFalse({"NA", "NB"} & {r["order"] for r in pair["pinned"]})
                old = next(r for r in pair["history"]["rows"] if r["order"] == "A")
                pair["pinned"].append(dict(old, order="NA"))
                memory = pair["comparison"]["runs"]["warm"]["memory"]
                memory["pinned"] += 1
                memory["restored_steps"] += 1
                with self.assertRaisesRegex(AssertionError, "legal enumerated"):
                    audit(pair)

    def test_reject_fake_priority_and_headcount(self):
        for key in ("p1", "p2", "resume", "cost", "people", "peak", "person_minutes"):
            with self.subTest(key=key):
                pair = sample(1)
                pair["comparison"]["runs"]["cold"]["score"][key] += 1
                with self.assertRaisesRegex(AssertionError, "inconsistent"):
                    audit(pair)

    def test_reject_selected_winner_mislabel_and_invalid_census(self):
        pair = sample(13)
        self.assertTrue(pair["comparison"]["tie"])
        pair["comparison"]["winner"] = "warm"
        with self.assertRaisesRegex(AssertionError, "selection policy"):
            audit(pair)
        pair = sample(13)
        pair["truth"]["count"] += 1
        with self.assertRaisesRegex(AssertionError, "enumeration disagrees"):
            audit(pair, reenumerate=True)

    def test_infeasible_reference_does_not_upgrade_unknown(self):
        for i in (11, 12):
            pair = sample(i)
            with self.subTest(scenario=pair["scenario"]):
                self.assertEqual({}, enumerate_legal(pair["plan"]))
                self.assertEqual("infeasible", pair["exact"]["status"])
                self.assertEqual("unknown", pair["selected"]["status"])
                audit(pair)
                for branch in ("cold", "warm"):
                    self.assertEqual("unknown", pair["comparison"]["runs"][branch]["status"])
                pair["comparison"]["runs"]["warm"]["status"] = "infeasible"
                with self.assertRaisesRegex(AssertionError, "claims infeasibility"):
                    audit(pair)

    def test_ranked_subset_and_worker_duplicate_do_not_pass(self):
        pair = sample(9)
        rows = pair["truth"]["witness"]
        crew = next(r["crew"] for r in rows if r["order"] == "NA")
        self.assertEqual(3, len(set(crew["钳"] + crew["焊"])))
        collision = deepcopy(rows)
        crew = next(r["crew"] for r in collision if r["order"] == "NA")
        crew["焊"] = [crew["钳"][0]]
        self.assertEqual({}, enumerate_legal(pair["plan"], collision))
        self.assertEqual({}, enumerate_legal(pair["plan"], [r for r in rows if r["order"] != "NA"]))

    def test_mandatory_predecessor_and_wait_duration(self):
        edge = sample(8, 122)
        witness = edge["truth"]["witness"]
        self.assertIn("NC", {r["order"] for r in witness})
        without_c = [r for r in witness if r["order"] != "NC"]
        self.assertEqual({}, enumerate_legal(edge["plan"], without_c))
        waiting = sample(10)
        waits = waiting["truth"]["witness"]
        delay = next(r for r in waits if r["step"] == "a-wait")
        self.assertEqual({}, delay["crew"])
        delay["finish"] -= 30
        self.assertEqual({}, enumerate_legal(waiting["plan"], waits))
