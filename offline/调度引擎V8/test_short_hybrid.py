"""Focused V8 short-shift regression checks, using only detached input records."""
from copy import deepcopy
import json
from time import perf_counter
from unittest import TestCase, main

import bench
import short_exact
import short_hybrid as h
from planner.memory_ga import clean, validate
from planner.scoring import metrics, rank
from planner.timeline import audit_rows


def sample():
    return clean(bench.dataset("T01H"))


def snapshot(d):
    space = h.Space(d, 113)
    rows = space.net.decode(space.start(0))
    assert not validate(d, rows)
    return dict(input=bench.digest(d), case_data=deepcopy(d), rows=rows, briefings=[])


def small(count=1):
    plans = []
    for i in range(count):
        step = dict(id="x", start=1, end=2, minutes=30, crew={"T": 1})
        plans.append(dict(id=f"O{i}", priority="P1", standard=f"S{i}", steps=[step]))
    workers = [dict(id=f"W{i}", main="T", trades={"T": 1}, available=[[0, 30]])
               for i in range(3)]
    return dict(plan="p", window=30, delivery=0, restart=0, tick=30,
                workers=workers, orders=plans, mutex=[])


class ShortHybrid(TestCase):
    def checked(self, d, record=None, budget=.24, objective="time"):
        source = clean(d)
        before = deepcopy((source, record))
        out = []
        end = perf_counter() + budget

        def emit(rows, briefings, meta):
            self.assertLess(perf_counter(), end)
            self.assertTrue(meta["phase"])
            self.assertEqual(briefings, [])
            out.append((rows, meta))

        stats = h.run(source, 113, end, emit, record, objective)
        self.assertEqual(before, (source, record))
        self.assertEqual(len(out), stats["emitted"])
        json.dumps(stats, ensure_ascii=False, allow_nan=False)
        for rows, meta in out:
            self.assertEqual([], validate(source, rows))
            m = metrics(source, rows)
            if objective == "overtime":
                m["overtime"] = audit_rows(source, rows)["totals"]["overtime"]
            value = m["resume"] if objective == "time" else m[objective]
            self.assertEqual(meta["rank"], [-m["p1"], -m["p2"], value, m["cost"]])
            self.assertEqual(meta["business_verified"], bool(source.get("rules")))
        if out:
            self.assertEqual(stats["final_rank"], min(meta["rank"] for _, meta in out))
        return stats, out

    def test_shared_budget_and_exact_small_case(self):
        st, out = self.checked(sample(), budget=.8)
        self.assertTrue(out)
        self.assertEqual([-2, -3, 240, 2], st["final_rank"])
        for field in ("crossovers", "repairs", "exact_calls"):
            self.assertGreater(st[field], 0)
        self.assertTrue(st["optimality_proven"])
        self.assertEqual(set(st["phase_seconds"]), {"prepare", "history", "initial", "ga_alns", "exact"})
        self.assertLessEqual(sum(st["phase_seconds"].values()), st["elapsed"])

    def test_memory_rename_permutation_and_scope(self):
        old = sample()
        old["type"] = "16h"
        rec = snapshot(old)
        new = deepcopy(old)
        new["plan"] = "NEXT"
        new["orders"].reverse()
        new["workers"].reverse()
        for o in new["orders"]:
            o["id"] = "new-" + o["id"]
            o["steps"].reverse()
            for dep in o.get("requires", []):
                dep["order"] = "new-" + dep["order"]
        new["mutex"] = [["new-" + b, "new-" + a] for a, b in new["mutex"]]
        st, out = self.checked(new, rec)
        self.assertEqual(st["memory_reused"], 6)
        self.assertEqual(st["memory_final"], 6)
        self.assertEqual(out[0][1]["phase"], "memory_seed")
        self.assertTrue(all(r["order"].startswith("new-") for r in out[0][0]))
        for field in ("plant", "unit", "type", "equipment"):
            self.assertFalse(h._restore(dict(new, **{field: "OTHER"}), rec, {}))

    def test_affected_prerequisite_releases_dependents(self):
        old = sample()
        rec = snapshot(old)
        new = deepcopy(old)
        next(o for o in new["orders"] if o["id"] == "D")["version"] = "changed"
        safe = h._restore(new, rec, {})
        self.assertEqual({r["order"] for r in safe}, {"B", "E", "F"})
        st, out = self.checked(new, rec)
        self.assertEqual((st["memory_matched"], st["memory_reused"], st["memory_released"]), (5, 3, 3))
        self.assertIn("A", {r["order"] for r in out[0][0]})

    def test_qualification_busy_absence_and_reserve_rechecked(self):
        old = sample()
        rec = snapshot(old)
        site = {k: old[k] for k in ("plant", "unit", "equipment")}
        for change in (dict(validity={"钳工": [[120, 360]]}), dict(unavailable=[[0, 120]]),
                       dict(busy=[[0, 120]], busy_locations=[dict(begin=0, finish=120, **site)]),
                       dict(reserve=True), dict(trades={"电工": 2})):
            with self.subTest(change=change):
                new = deepcopy(old)
                next(w for w in new["workers"] if w["id"] == "W03").update(change)
                st, out = self.checked(new, rec, budget=.18)
                self.assertEqual(st["memory_reused"], 3)
                self.assertTrue(out)
                for rows, _ in out:
                    self.assertFalse(any("W03" in r["crew"].get("钳工", []) and r["begin"] < 120
                                         for r in rows))

    def test_prior_duty_conflicts_with_hours_without_direct_overlap(self):
        old = sample()
        rec = snapshot(old)
        new = deepcopy(old)
        site = {k: old[k] for k in ("plant", "unit", "equipment")}
        next(w for w in new["workers"] if w["id"] == "W03").update(
            busy=[[-570, 0]], busy_locations=[dict(begin=-570, finish=0, **site)])
        self.assertTrue(any("MAX_WORK" in x for x in validate(new, rec["rows"])))
        self.assertEqual({r["order"] for r in h._restore(clean(new), rec, {})}, {"B", "E", "F"})

    def test_invalid_or_temporary_history_cannot_be_pinned(self):
        d = sample()
        rec = snapshot(d)
        self.assertFalse(h._restore(d, dict(rec, input="bad"), {}))
        self.assertFalse(h._restore(d, dict(rec, rows=rec["rows"][:-1]), {}))
        self.assertFalse(h._restore(d, dict(rec, briefings=[{}]), {}))
        self.assertFalse(h._restore(dict(d, temporary=True), rec, {}))
        st, out = self.checked(d, dict(rec, input="bad"))
        self.assertTrue(out)
        self.assertEqual(st["memory_reused"], 0)

    def test_night_projection_releases_obsolete_times(self):
        d = sample()
        st, out = self.checked(dict(d, start_minute=300), snapshot(d))
        self.assertTrue(out)
        self.assertLess(st["memory_reused"], 6)
        self.assertTrue(all(r["begin"] >= 60 for rows, _ in out for r in rows if r["crew"]))

    def test_overtime_and_headcount_distinct_from_time(self):
        d = sample()
        next(w for w in d["workers"] if w["id"] == "W05").update(
            normal=[[180, 360]], overtime=[[0, 180]])
        st, out = self.checked(d, objective="overtime")
        self.assertEqual(st["final_rank"][2], 0)
        self.assertIn(60, {m["rank"][2] for _, m in out})
        self.assertFalse(st["optimality_proven"])
        st, out = self.checked(d, objective="people")
        self.assertTrue(out)
        self.assertFalse(st["optimality_proven"])
        self.assertEqual(st["final_rank"][2], min(m["people"] for _, m in out))

    def test_model_only_cannot_infer_overtime(self):
        st, out = self.checked(small())
        self.assertTrue(out)
        self.assertFalse(st["business_verified"])
        with self.assertRaises(ValueError):
            self.checked(small(), objective="overtime")

    def test_degree_and_level_neutral_keep_hard_masks(self):
        d = small()
        d["workers"][1]["trades"]["T"] = 3
        d["workers"][2].update(trades={"T": 5}, validity={"T": [[60, 120]]})
        for forced in (False, True):
            if forced:
                d["orders"][0]["steps"][0]["grades"] = {"T": [3, 1]}
            net = h.Space(clean(d), 113).net
            other = h._level_neutral(net)
            genes = [0.] * net.length
            self.assertEqual(net.decode(genes)[0]["crew"]["T"], ["W1"])
            self.assertEqual(other.decode(genes)[0]["crew"]["T"], ["W1" if forced else "W0"])
            self.assertIs(net.roles["O0", "x"][0][2], other.roles["O0", "x"][0][2])

    def test_weighted_history_not_coalesced_as_boolean(self):
        d = small()
        d["experience_weights"] = {"personal_visits": 100}
        for person, n in zip(d["workers"], (1, 9, 99)):
            person["history"] = {"S0": n}
        d["workers"][2]["reserve"] = True
        d = clean(d)
        for method in ("CP", "MIP"):
            found = []
            result = short_exact.run(d, method, 113, perf_counter() + 2,
                                     lambda rows, *args: found.append(rows))
            self.assertTrue(result["optimality_proven"], result)
            self.assertEqual(found[-1][0]["crew"]["T"], ["W1"])
            self.assertEqual(rank(metrics(d, found[-1])), (-1, 0, 30, 10))

    def test_disjoint_mutex_bound_and_large_seed(self):
        d = small(3)
        d["mutex"] = [["O0", "O1"], ["O0", "O2"]]
        st, _ = self.checked(d)
        self.assertEqual(st["p1_upper_bound"], 2)
        self.assertTrue(st["p1_upper_met"])
        large = clean(bench.dataset("S150"))
        space = h.Space(large, 113)
        genes, bound = h._paired(space)
        neutral = h._level_neutral(space.net).decode(genes)
        self.assertEqual(validate(large, neutral), [])
        self.assertEqual((bound, metrics(large, neutral)["p1"]), (46, 46))

    def test_integer_neighborhoods_do_not_imply_global_proof(self):
        st, out = self.checked(small(41), budget=.95)
        self.assertTrue(out)
        self.assertEqual({e["method"] for e in st["exact_log"]}, {"CP", "MIP"})
        self.assertEqual({e["scope"] for e in st["exact_log"]}, {"neighborhood"})
        self.assertFalse(st["optimality_proven"])

    def test_expired_deadline_and_missing_mandatory_skill(self):
        d = sample()
        st = h.run(d, 113, perf_counter() - 1, lambda *args: self.fail("迟到的候选"))
        self.assertEqual((st["attempts"], st["exact_calls"], st["status"]), (0, 0, "unknown"))
        d["workers"] = []
        st, out = self.checked(d)
        self.assertFalse(out)
        self.assertNotIn(st["status"], ("optimal", "feasible"))

    def test_unsupported_constraints_rejected_before_search(self):
        for patch in (dict(external={}), dict(stage="issued"), dict(pre_completed=True),
                      dict(temporary_transfers=[{}]), dict(briefing=30), dict(required_certificates=["X"])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                h.run(dict(sample(), **patch), 113, perf_counter() + 1, lambda *args: self.fail())
        d = sample()
        d["orders"][0]["equipment"] = "other"
        with self.assertRaises(ValueError):
            h.run(d, 113, perf_counter() + 1, lambda *args: self.fail())


if __name__ == "__main__":
    main()
