"""V7 输入隔离、节点汇合和当次补值回归。"""
from copy import deepcopy
import unittest

from planner.intake import inspect_plan


def step(sid, a, b, **extra):
    return {"id": sid, "start": a, "end": b, "minutes": 30, "crew": {"钳工": 2}, **extra}


def order(oid, *steps, priority="P2", requires=()):
    return {"id": oid, "standard": f"S{oid}", "priority": priority,
            "steps": list(steps) or [step("x", 1, 2)],
            "requires": [{"at": at, "order": dep, "node": n} for at, dep, n in requires]}


def plan(*items):
    return {"tick": 30, "orders": list(items)}


class IntakeTests(unittest.TestCase):
    def test_join_and_multiple_required_predecessors(self):
        data = plan(order("A", priority="P0", requires=[(1, "B", 4), (1, "C", 2)]),
                    order("B", step("b1", 1, 4), step("b2", 1, 4), step("b3", 4, 5),
                          requires=[(4, "D", 2)]), order("C"), order("D"), order("E"))
        result = inspect_plan(data)
        self.assertEqual([], result["errors"])
        self.assertEqual(["A", "B", "C", "D"], result["required"])
        self.assertEqual("P2", result["data"]["orders"][1]["priority"])
        self.assertEqual(3, len(result["data"]["orders"][1]["steps"]))

    def test_mutual_order_links_can_be_acyclic(self):
        data = plan(order("A", step("a", 1, 2), step("b", 2, 3),
                          priority="P0", requires=[(2, "B", 2)]),
                    order("B", requires=[(1, "A", 2)]),
                    order("C", requires=[(1, "B", 2)]), order("D"))
        self.assertEqual(["A", "B", "C", "D"], inspect_plan(data)["ready"])
        data["orders"][1]["requires"][0]["node"] = 3
        result = inspect_plan(data)
        self.assertEqual({"A", "B"}, {e["order"] for e in result["errors"]})
        self.assertEqual(["C"], result["blocked"])
        self.assertEqual(["D"], result["ready"])
        self.assertEqual(["A", "B"], result["missing_required"])

    def test_patch_does_not_change_source_or_erase_other_faults(self):
        data = plan(order("A", priority="P0", requires=[(1, "B", 2)]),
                    order("B", requires=[(1, "C", 2)]), order("C"), order("D"))
        broken = data["orders"][2]["steps"][0]
        del broken["minutes"]
        del broken["crew"]
        original = deepcopy(data)
        patches = [dict(order="C", step="x", field="minutes", value=30),
                   dict(order="C", step="x", field="crew", value={"钳工": 2})]
        result = inspect_plan(data, patches[:1])
        self.assertEqual(["D"], result["ready"])
        self.assertEqual(["A", "B"], result["blocked"])
        self.assertEqual(["A", "B", "C"], result["missing_required"])
        self.assertEqual("crew", result["errors"][0]["field"])
        self.assertEqual(["A", "B", "C", "D"], inspect_plan(data, patches)["ready"])
        self.assertEqual(original, data)
        self.assertEqual(2, len(inspect_plan(data)["errors"]))

    def test_patches_cannot_replace_or_weaken_hard_constraints(self):
        for field, value in (("start", 4), ("minutes", 30), ("crew", {"钳工": 1})):
            with self.subTest(field=field), self.assertRaises(ValueError):
                inspect_plan(plan(order("A")), [dict(order="A", step="x", field=field, value=value)])
        with self.assertRaises(ValueError):
            inspect_plan(plan(order("A", step("x", 1, 2, minutes=None))),
                         [dict(order="A", step="x", field="minutes", value=1)])

    def test_fill_one_missing_count_without_overwriting_other_trades(self):
        crew = {"钳工": 2, "焊工": None}
        data = plan(order("A", step("x", 1, 2, crew=crew)))
        patch = dict(order="A", step="x", field="crew", value={"钳工": 2, "焊工": 1})
        result = inspect_plan(data, [patch])
        self.assertEqual(["A"], result["ready"])
        self.assertEqual(crew, result["patches"][0]["original"])
        patch["value"]["钳工"] = 1
        with self.assertRaises(ValueError):
            inspect_plan(data, [patch])

    def test_missing_order_node_and_invalid_grade(self):
        data = plan(order("A", priority="P0", requires=[(1, "Z", 2)]),
                    order("B", requires=[(1, "C", 88)]),
                    order("C"), order("D", requires=[(9, "C", 2)]),
                    order("E", step("x", 1, 2, grades={"钳工": [2, 3]})))
        result = inspect_plan(data)
        self.assertEqual(["A", "Z"], result["missing_required"])
        self.assertEqual(["C"], result["ready"])
        self.assertEqual({"A", "B", "D", "E"}, {e["order"] for e in result["errors"]})

    def test_wait_needs_explicit_marker_and_crew_must_be_nonempty_for_work(self):
        data = plan(order("A", step("x", 1, 2, kind="wait", crew={})),
                    order("B", step("x", 1, 2, crew={})),
                    order("C", step("x", 1, 2, crew={"钳工": True})),
                    order("D", step("x", 1, 2, kind="wait")),
                    order("E", step("x", 1, 2, grades={"钳工": [2, 1]})))
        self.assertEqual(["A", "E"], inspect_plan(data)["ready"])

    def test_duplicate_standard_step_and_self_loop(self):
        data = plan(order("A"), order("B"),
                    order("C", step("x", 1, 2), step("x", 2, 3)),
                    order("D", step("x", 1, 1)))
        data["orders"][1]["standard"] = "SA"
        result = inspect_plan(data)
        self.assertEqual([], result["ready"])
        self.assertEqual({"standard", "id", "cycle"}, {e["field"] for e in result["errors"]})
        with self.assertRaises(ValueError):
            inspect_plan(plan(order("A"), order("A")))

    def test_150_orders_six_direct_exceptions(self):
        orders = [order(str(i)) for i in range(150)]
        for item in orders[:3]:
            item["steps"][0]["minutes"] = None
        for item in orders[3:5]:
            item["steps"][0]["crew"] = {}
        orders[5]["steps"].append(step("back", 2, 1))
        result = inspect_plan(plan(*orders))
        self.assertEqual(144, len(result["ready"]))
        self.assertEqual(6, len(result["errors"]))
        self.assertEqual([], result["blocked"])


if __name__ == "__main__":
    unittest.main()
