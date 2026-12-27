"""Q49 equipment model. All data here is synthetic."""
from copy import deepcopy
from pathlib import Path
import json
import unittest

from planner.resources import ResourceLedger, audit_resources
from planner.dispatch import dispatch, validate_dispatch


def case():
    return json.loads((Path(__file__).resolve().parents[1] / "examples/shared_resources.json").read_bytes())


def row(oid, a, b):
    return dict(order=oid, step="1", begin=a, finish=b)


class SharedResources(unittest.TestCase):
    def setUp(self):
        self.case = case()
        self.asset = self.case["resources"][0]
        self.case["resource_bookings"] = []
        self.a, self.b = [p["orders"][0]["steps"][0] for p in self.case["plans"]]

    def audit(self, *rows):
        return audit_resources(self.case, list(rows))

    def test_q49_off_is_personnel_only(self):
        self.case.pop("resource_mode")
        result = self.audit(row("A", 480, 540))
        self.assertEqual("off", result["status"])
        self.assertFalse(result["verified"])
        self.assertEqual([], result["allocations"])

    def test_q49_incomplete_data_does_not_pass(self):
        rows = [row("A", 480, 540)]
        for field in ("pool", "available", "units", "transfer"):
            saved = self.asset.pop(field)
            report = self.audit(*rows)
            self.assertEqual("review", report["status"])
            self.assertFalse(report["ok"])
            self.assertTrue(report["missing"])
            self.asset[field] = saved
        for need in ({"pool":"缺登记"}, {"resource":"未知"}, {"pool":"行车","count":True},
                     {"resource":"CR1","count":2}, {"pool":"行车","release_on_pause":1}):
            self.a["resource_needs"] = [need]
            self.assertEqual("review", self.audit(*rows)["status"])

    def test_q49_real_overlap_and_endpoints(self):
        self.asset["transfer"] = 0
        self.assertTrue(self.audit(row("A", 480, 540), row("B", 540, 600))["ok"])
        report = self.audit(row("A", 480, 540), row("B", 539, 599))
        self.assertEqual("conflict", report["status"])
        diff = report["conflicts"][0]
        self.assertEqual((539, 540, 1), (diff["begin"], diff["finish"], diff["shortage"]))
        self.assertEqual(["A", "B"], diff["orders"])

    def test_q49_blank_plan_partial_declaration_and_completed_work(self):
        self.b.pop("resource_needs")
        self.assertTrue(self.audit(row("A",480,540),row("B",480,540))["verified"])
        self.a.pop("resource_needs")
        unknown = dispatch(self.case)
        self.assertEqual("review", unknown["status"])
        self.assertFalse(unknown["verified"])
        self.assertTrue(unknown["rows"])
        self.assertIn("resource_needs", str(unknown["resource_review"]["missing"]))
        self.a.update(pre_completed=True, resource_needs=[{"resource":"旧设备"}])
        self.assertEqual([], self.audit(row("B",480,540))["allocations"])
        self.assertTrue(self.audit(row("B",480,540))["verified"])
        self.b["resource_needs"] = [{"pool":"行车"}]
        self.assertEqual(["B"], [r["order"] for r in self.audit(row("B",480,540))["allocations"]])

    def test_q49_partial_booking_collision_is_not_a_whole_booking(self):
        self.case["resource_bookings"] = [
            dict(resource="CR1", unit="U1", begin=a, finish=b)
            for a, b in ((450,510),(490,540),(505,525))]
        report = self.audit(row("A",550,610))
        self.assertEqual("conflict", report["status"])
        self.assertEqual([(490,505,1),(505,510,2),(510,525,1)],
                         [(z["begin"],z["finish"],z["shortage"]) for z in report["conflicts"]])

    def test_q49_same_asset_cannot_fill_both_specific_and_generic_demand(self):
        self.a["resource_needs"] = [{"pool":"行车"},{"resource":"CR1"}]
        result = self.audit(row("A",480,540))
        self.assertEqual([], result["allocations"])
        self.assertEqual(1, result["conflicts"][0]["shortage"])
        # CR2 is available now but still cannot leave its last appointment in time.
        self.case["resources"].append(dict(self.asset, id="CR2"))
        self.case["resource_bookings"] = [dict(resource="CR2", unit="U2", begin=450, finish=475)]
        result = self.audit(row("A",480,540))
        self.assertEqual([], result["allocations"])
        self.assertEqual(1, result["conflicts"][0]["shortage"])
        self.assertIn("转场",result["conflicts"][0]["reason"])
        self.assertTrue(self.audit(row("A",490,550))["ok"])

    def test_q49_check_only_retains_personnel_and_joint_reports_shortage(self):
        self.case.update(resource_mode="check")
        for plan in self.case["plans"]:
            plan.update(window=60)
        checked = dispatch(self.case)
        self.assertTrue(checked["verified"])
        self.assertFalse(checked["constraints_verified"])
        self.assertEqual("conflict", checked["resource_review"]["status"])
        self.case["resource_mode"] = "joint"
        joint = dispatch(self.case)
        self.assertEqual("unknown", joint["status"])
        self.assertTrue(joint["personnel_verified"])
        self.assertFalse(joint["verified"])
        self.assertEqual(1,joint["resource_review"]["conflicts"][0]["shortage"])

    def test_q49_original_three_lifts_and_distinct_shortages(self):
        order = self.case["plans"][1]["orders"][0]
        self.case["plans"][1]["orders"].append(dict(deepcopy(order), id="C"))
        report = self.audit(row("A",480,600), row("B",480,540), row("C",480,660))
        gaps = [(r["begin"],r["finish"],r["shortage"]) for r in report["conflicts"]]
        self.assertEqual([(480,540,2),(540,600,1)], gaps)

    def test_q49_calendar_scope_and_transfer_both_directions(self):
        self.assertFalse(self.audit(row("A", 760, 781))["ok"])
        self.assertTrue(self.audit(row("A", 760, 780))["ok"])
        self.asset["units"] = ["U1"]
        scope = self.audit(row("B", 600, 630))
        self.assertEqual("conflict", scope["status"])
        self.assertIn("服务机组", scope["conflicts"][0]["reason"])
        self.asset["units"] = ["*"]
        for rows in ([row("A", 480, 540), row("B", 554, 614)],
                     [row("B", 554, 614), row("A", 480, 540)]):
            report = self.audit(*rows)
            self.assertFalse(report["ok"])
            self.assertIn("转场", report["conflicts"][0]["reason"])
        self.assertTrue(self.audit(row("A",480,540),row("B",555,615))["ok"])
        self.asset["unavailable"] = [[546,547]]
        self.assertFalse(self.audit(row("A",480,540),row("B",555,615))["ok"])

    def test_q49_existing_booking_and_future_transfer(self):
        self.case["resource_bookings"] = [dict(resource="CR1", unit="U2", begin=570, finish=600)]
        self.assertTrue(self.audit(row("A", 495, 555))["ok"])
        self.assertFalse(self.audit(row("A", 496, 556))["ok"])
        self.assertFalse(self.audit(row("A", 600, 660))["ok"])
        self.assertTrue(self.audit(row("A", 615, 675))["ok"])
        self.case["resource_bookings"] *= 2
        self.assertFalse(self.audit(row("A", 615, 675))["ok"])

    def test_q49_split_and_explicit_release(self):
        rows = [row("A",480,510), row("A",600,630), row("B",525,585)]
        result = self.audit(*rows)
        self.assertFalse(result["ok"])
        self.assertEqual(630, result["allocations"][0]["finish"])
        self.a["resource_needs"][0]["release_on_pause"] = True
        result = self.audit(*rows)
        self.assertTrue(result["verified"])
        self.assertEqual(3, len(result["allocations"]))
        result = self.audit(row("A",480,510), row("A",510,540))
        self.assertEqual(1, len(result["allocations"]))

    def test_q49_group_capacity_and_atomic_rollback(self):
        self.case["resources"].append(dict(self.asset, id="CR2"))
        self.a["resource_needs"] = [{"pool":"行车"}, {"resource":"CR1"}]
        ledger = ResourceLedger(self.case)
        mark = ledger.mark()
        work = [row("A",480,540)]
        self.assertTrue(ledger.reserve(("A","1"), work, commit=False))
        self.assertEqual(mark, ledger.mark())
        self.assertTrue(ledger.reserve(("A","1"), work))
        self.assertEqual({"CR1","CR2"}, {r["resource"] for r in ledger.allocations()})
        self.assertFalse(ledger.reserve(("B","1"), [row("B",490,530)]))
        ledger.rollback(mark)
        self.assertEqual([], ledger.allocations())
        self.a["resource_needs"] = [{"pool":"行车","count":3}]
        result = self.audit(*work)
        self.assertEqual([], result["allocations"])
        self.assertEqual(1, result["conflicts"][0]["shortage"])

    def test_q49_joint_dispatch_staggers_two_units(self):
        data = case()
        before = deepcopy(data)
        result = dispatch(data)
        self.assertEqual(before, data)
        self.assertEqual("feasible", result["status"], result)
        self.assertTrue(result["verified"])
        self.assertEqual([(495,555),(570,630)], [(r["begin"],r["finish"]) for r in result["rows"]])
        self.assertTrue(audit_resources(data,result["rows"])["ok"])
        self.assertTrue(validate_dispatch(data,result["rows"],[])["ok"])
        data["resources"][0]["transfer"] = 16
        self.assertFalse(validate_dispatch(data,result["rows"],[])["ok"])
