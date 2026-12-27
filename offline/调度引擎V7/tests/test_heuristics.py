from copy import deepcopy
import unittest

from planner.heuristics import heuristic
from planner.scoring import metrics, rank
from planner.verify import check_schedule


def worker(wid, **trades):
    return dict(id=wid, trades=trades, available=[[0, 240]])


def step(sid, start, end, duration=30, **trades):
    return dict(id=sid, start=start, end=end, minutes=duration,
                kind="work" if trades else "wait", crew=trades)


def order(oid, *steps, priority="P0", dependencies=()):
    return dict(id=oid, standard="S" + oid, priority=priority, steps=list(steps),
                requires=[dict(at=a, order=o, node=n) for a, o, n in dependencies])


def case(*orders):
    return dict(tick=30, window=240, delivery=30, restart=30, orders=list(orders),
                workers=[worker("X", fitter=2, welder=2), worker("Y", fitter=1)])


class HeuristicTests(unittest.TestCase):
    def both(self, data):
        original = deepcopy(data)
        rules = heuristic(data)
        ga = heuristic(data, genetic=True, seed=5, evaluations=24)
        self.assertEqual(ga, heuristic(data, genetic=True, seed=5, evaluations=24))
        self.assertEqual(original, data)
        for rows in (rules, ga):
            self.assertIsNotNone(rows)
            self.assertEqual([], check_schedule(data, rows))
        self.assertLessEqual(rank(metrics(data, ga)), rank(metrics(data, rules)))
        return rules, ga

    def test_join_and_p0_ancestor_never_deferred(self):
        a = order("A", step("a", 1, 2, fitter=1, welder=1),
                  step("b", 1, 2, 60), step("c", 2, 3, fitter=1), priority="P2")
        b = order("B", step("a", 1, 2, welder=1), dependencies=[(1, "A", 2), (1, "C", 2)])
        c = order("C", step("a", 1, 2, 90), priority="P2")
        for rows in self.both(case(a, b, c)):
            self.assertEqual(5, len(rows))
            self.assertGreaterEqual(next(r["begin"] for r in rows if r["order"] == "B"), 120)

    def test_cross_order_interleaving_and_mutex(self):
        a = order("A", step("a", 1, 2, fitter=1), step("b", 2, 3, fitter=1),
                  dependencies=[(2, "B", 2)])
        b = order("B", step("a", 1, 2, welder=1), dependencies=[(1, "A", 2)])
        data = case(a, b, order("C", step("c", 1, 2, 60)))
        data["mutex"] = [["C", "A"]]
        self.both(data)

    def test_grade_reserve_and_unavailable(self):
        high = dict(step("a", 1, 2, fitter=1), grades={"fitter": [2, 1]})
        data = case(order("A", high))
        data["workers"][0]["available"] = [[150, 180]]
        for rows in self.both(data):
            self.assertEqual(150, rows[0]["begin"])
        data["workers"][0]["reserve"] = True
        for genetic in (False, True):
            self.assertIsNone(heuristic(data, genetic=genetic))

    def test_rollback_failed_p1_keeps_other_work(self):
        data = case(order("A", step("a", 1, 2, 120, welder=1),
                          step("b", 2, 3, 90, welder=1), priority="P1"),
                    order("B", step("a", 1, 2, 180, welder=1), priority="P1"),
                    order("C", step("a", 1, 2, 30, welder=1), priority="P2"))
        for rows in self.both(data):
            self.assertEqual(["B"], metrics(data, rows)["selected"])

    def test_ga_improves_ready_order(self):
        data = case(order("A", step("a", 1, 2, 60, welder=1)),
                    order("B", step("b", 1, 2, 30, welder=1), step("c", 2, 3, 90)))
        rules, ga = self.both(data)
        self.assertEqual(240, metrics(data, rules)["resume"])
        self.assertEqual(180, metrics(data, ga)["resume"])
