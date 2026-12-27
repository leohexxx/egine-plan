"""日修、抢修、改期与下发保护。全部使用小型内存数据。"""
from copy import deepcopy
from unittest import TestCase

from planner.alternatives import reconsider
from planner.coordination import compare_units
from planner.dispatch import dispatch
from planner.forecast import forecast
from planner.protection import _locked_steps, _policy_errors, partial_locks
from planner.rescue import recommend_rescue
from test_joint_policy import daily, emergency, event, machine, scenario, step, task, worker


class DailyAndDisruptionTests(TestCase):
    def test_q67_adjust_pending_without_permission_to_change_locked_work(self):
        job = daily()
        del job["movable"]
        data = scenario(events=[job])
        self.assertEqual("协调日修", compare_units(data)["recommendation"])
        for flags in (dict(lock_workers=True), dict(lock_time=True), dict(lock_order=True),
                      dict(movable=False), dict(actual_begin=480), dict(priority="P1")):
            case = dict(data, events=[dict(job, **flags)])
            self.assertIsNone(compare_units(case)["adjust_daily"], flags)

    def test_q67_protect_daily_chain(self):
        data = scenario(events=[daily(order="D"), daily(order="E", begin=540, finish=600,
                            requires=[{"order": "D"}]), daily(order="F", priority="P0",
                            begin=600, finish=660, requires=[{"order": "E"}])])
        report = compare_units(data)
        self.assertEqual(["D", "E", "F"], [e["order"] for e in report["protected_daily"]])
        self.assertIsNone(report["adjust_daily"])

    def test_q67_daily_replacement_needs_certificate_for_remaining_minutes(self):
        job = daily(started=True, split=False, finish=600, remaining=60,
                    certificates={"焊工": ["登高证"]})
        data = scenario(events=[job, event(worker="B", order="前一任务")], now=540,
                        plans=[machine(begin=540, orders=[task(steps=[step(grades={"焊工": [3, 1]})])])],
                        workers=[worker("A", trades={"焊工": 3}, certificates={"登高证": [[480, 600]]}),
                                 worker("B", certificates={"登高证": [[540, 599]]})])
        self.assertIsNone(compare_units(data)["adjust_daily"])
        data["workers"][1]["certificates"]["登高证"] = [[540, 570], [570, 600]]
        before = deepcopy(data)
        result = compare_units(data)
        daily_result = result["adjust_daily"]
        self.assertEqual("B", daily_result["daily_changes"][0]["after"]["worker"])
        self.assertEqual([480, 540], daily_result["daily_changes"][0]["preserved"])
        self.assertTrue(daily_result["management_required"])
        self.assertIn("管理组", result["recommendation_reason"])
        self.assertEqual(before, data)
        job["change"] = False
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q68_unknown_time_only_discloses_limits_and_commitments(self):
        data = emergency()
        del data["request"]["minutes"]
        data["workers"].append(worker("B", normal=[[480, 690]]))
        before = deepcopy(data)
        result = recommend_rescue(data)
        impact = result["impact"]
        self.assertEqual("duration_unknown", impact["status"])
        self.assertEqual("OU", impact["protected_commitments"][0]["order"])
        self.assertEqual(690, impact["worker_limits"][0]["available_until"])
        self.assertIsNone(impact["shortage_minutes"])
        self.assertFalse(impact["delay_measured"])
        self.assertTrue(impact["management_required"])
        self.assertNotIn("plans", impact)
        self.assertEqual(before, data)

    def test_q68_active_and_locked_do_not_report_zero_delay(self):
        data = emergency()
        data["events"][0]["started"] = True
        impact = recommend_rescue(data)["impact"]
        self.assertEqual("review", impact["status"])
        self.assertFalse(impact["delay_measured"])
        self.assertEqual(30, impact["protected_overlaps"][0]["minutes"])
        self.assertNotIn("plans", impact)
        del data["events"][0]["started"]
        data["impact_case"]["plans"][0]["locked"] = True
        impact = recommend_rescue(data)["impact"]
        self.assertEqual("unknown", impact["status"])
        self.assertTrue(impact["management_required"])
        self.assertFalse(impact["delay_measured"])


class LockTests(TestCase):
    def setUp(self):
        self.original = dict(order="OU", step="1", begin=480, finish=540, crew={"焊工": ["B"]})
        self.data = scenario(stage="issued", plans=[machine(window=120, orders=[task("OU", "P2")])],
                             workers=[worker("A"), worker("B")], published_rows=[self.original],
                             events=[event(worker="B", order="在岗任务")])

    def test_q100_worker_or_time_lock_retains_only_the_specified_dimension(self):
        for scope, who, start in (("workers", "B", 540), ("time", "A", 480)):
            self.original["lock_scope"] = scope
            before = deepcopy(self.data)
            self.assertEqual({("OU", "1"): {scope}}, partial_locks(self.data))
            comparison = compare_units(self.data)["stability_comparison"]
            self.assertEqual("compared", comparison["status"])
            for branch in ("stable", "reoptimized"):
                result = comparison[branch]
                row = result["rows"][0]
                self.assertEqual((who, start), (row["crew"]["焊工"][0], row["begin"]))
                self.assertEqual([], _policy_errors(self.data, [row], []))
            broken = dict(self.original, begin=540, finish=600, crew={"焊工": ["A"]})
            self.assertTrue(_policy_errors(self.data, [broken], []))
            self.assertEqual([], dispatch(self.data)["eligible_deferrals"])
            with self.assertRaises(ValueError):
                reconsider(self.data, ["OU"])
            self.assertEqual(before, self.data)

    def test_q100_whole_order_lock_propagates_and_combined_lock_keeps_both(self):
        self.original["lock_order"] = True
        order = self.data["plans"][0]["orders"][0]
        order["steps"].append(step(id="2", start=2, end=3))
        self.data["published_rows"].append(dict(self.original, step="2", lock_order=False,
                                                 begin=540, finish=600))
        self.assertEqual({("OU", "1"), ("OU", "2")}, _locked_steps(self.data))
        self.assertIsNone(compare_units(self.data)["recommendation"])
        self.data["events"] = []
        self.assertEqual("公司原窗口", compare_units(self.data)["recommendation"])
        self.original.pop("lock_order")
        order["lock_workers"] = True
        self.original["lock_time"] = True
        self.assertEqual({("OU", "1")}, _locked_steps(self.data))
        self.assertEqual({("OU", "2"): {"workers"}}, partial_locks(self.data))
        self.original["locked"] = True
        self.original["lock_time"] = False
        self.assertIn(("OU", "1"), _locked_steps(self.data))

    def test_q100_stable_and_reoptimized_use_same_hard_rules(self):
        self.data["events"] = []
        before = deepcopy(self.data)
        result = compare_units(self.data)
        compare = result["stability_comparison"]
        self.assertEqual(0, compare["stable"]["changed_workers"])
        self.assertEqual(["A", "B"], compare["reoptimized"]["changes"]["workers"])
        self.assertEqual(["B"], result["company"]["rows"][0]["crew"]["焊工"])
        self.assertEqual(before, self.data)
        self.data["stage"] = "executing"
        result = compare_units(self.data)
        self.assertIsNone(result["recommendation"])
        self.assertNotIn("stability_comparison", result)
        self.assertTrue(result["execution"]["read_only"])

    def test_q100_missing_baseline_and_unknown_scopes(self):
        self.data["published_rows"] = []
        order = self.data["plans"][0]["orders"][0]
        order["lock_workers"] = True
        self.assertIsNone(compare_units(self.data)["recommendation"])
        for key, invalid in (("lock_scope", "unknown"), ("lock_time", "false")):
            order[key] = invalid
            with self.assertRaises(ValueError):
                dispatch(self.data)
            del order[key]


def retiming():
    return dict(as_of="2026-06-22",
                standards=[dict(id="SOU", unit="U", category="定修", kind="其他")],
                plans=[dict(plan="U", unit="U", category="定修", type="M", date="2026-06-25",
                            start_minute=480, window=60, orders=[dict(id="OU", standard="SOU", priority="P0")],
                            changes=[dict(effective="2026-06-20", date="2026-06-27")])],
                dispatch_case=scenario(plans=[machine(date="2026-06-25")],
                                       workers=[worker("A", normal=[[480, 540], [3360, 3420]])]))


class RetimeTests(TestCase):
    def test_q91_date_shift_changes_window_not_named_calendar(self):
        data = retiming()
        before = deepcopy(data)
        result = forecast(data)
        self.assertEqual("实单", result["plans"]["U"]["phase"])
        review = result["dispatch_review"]
        self.assertTrue(review["verified"], review)
        self.assertEqual(["OU"], review["result"]["selected"])
        self.assertEqual([3360, 3420], review["moved"][0]["proposed"])
        self.assertEqual(3360, review["result"]["rows"][0]["begin"])
        self.assertEqual(before, data)
        data["dispatch_case"]["workers"][0]["normal"].pop()
        self.assertFalse(forecast(data)["dispatch_review"]["verified"])
        data["dispatch_case"]["workers"][0]["normal"].append([3360, 3420])
        data["dispatch_case"]["events"] = [event(begin=3360, finish=3420)]
        self.assertFalse(forecast(data)["dispatch_review"]["verified"])

    def test_q91_mismatches_and_started_plans_require_review(self):
        for change in (dict(stage="executing"), dict(now=500), dict(origin_date="2026-06-24")):
            data = retiming()
            data["dispatch_case"].update(change)
            self.assertFalse(forecast(data)["dispatch_review"]["verified"])
        data = retiming()
        data["dispatch_case"]["plans"][0]["orders"][0]["id"] = "变更单号"
        self.assertIn("清单不一致", forecast(data)["dispatch_review"]["reason"])
        del data["dispatch_case"]
        self.assertEqual("needs_input", forecast(data)["dispatch_review"]["status"])

    def test_q91_unconfirmed_proposal_does_not_release_official_slot(self):
        data = retiming()
        plan = data["plans"][0]
        plan["proposal"] = dict(date="2026-06-27")
        del plan["changes"]
        data["dispatch_case"]["events"] = [event(begin=3360, finish=3420)]
        result = forecast(data)
        self.assertTrue(result["dispatch_review"]["verified"])
        self.assertEqual([], result["plans"]["U"]["released"])
        self.assertFalse(result["simulation_dispatch_review"]["verified"])


class ReplacementTests(TestCase):
    def setUp(self):
        self.data = retiming()
        del self.data["dispatch_case"]
        self.short = self.data["plans"][0]
        del self.short["changes"]
        self.short.update(type="16H", window=960)
        self.data["plans"].append(dict(self.short, plan="L", type="20H", window=1200, orders=[]))
        self.data["replacement_rules"] = [dict(unit="U", longer_type="20H", shorter_type="16H",
                                               criterion="overlap", confirmed_by="管理组")]
        self.data["transfers"] = [dict(from_plan="U", to_plan="L", action="move",
                                       orders=["OU"], confirmed_by="点检")]

    def test_q87_exact_containment_and_approval_required_before_transfer(self):
        for missing in (False, True):
            data = deepcopy(self.data)
            if missing:
                del data["replacement_rules"]
            else:
                data["plans"][0]["start_minute"] = 721  # 短修尾部超出长修 1 分钟
            before = deepcopy(data)
            rows = forecast(data)["plans"]
            self.assertFalse(rows["U"]["replacement"]["confirmed"])
            self.assertFalse(rows["L"]["dispatch_ready"])
            self.assertEqual([], rows["L"]["orders"])
            self.assertEqual(["OU"], [o["id"] for o in rows["U"]["retained_orders"]])
            self.assertEqual(before, data)
        self.short["start_minute"] = 720
        rows = forecast(self.data)["plans"]
        self.assertTrue(rows["U"]["replacement"]["confirmed"])
        self.assertTrue(rows["L"]["dispatch_ready"])
        self.assertEqual(1, rows["L"]["actual_count"])
        self.assertEqual(0, rows["U"]["pending_count"])

    def test_q87_per_order_move_defer_and_await_decision_preserve_history(self):
        for oid in ("D", "P"):
            self.short["orders"].append(dict(id=oid, standard=oid, priority="P2"))
            self.data["standards"].append(dict(id=oid, unit="U", category="定修", kind="周期",
                                               last_done="2026-05-25", cycle_days=30))
        self.data["transfers"].extend([
            dict(action="defer", orders=["D"], from_plan="U", confirmed_by="管理组"),
            dict(action="pending", orders=["P"], from_plan="U")])
        before = deepcopy(self.data)
        rows = forecast(self.data)["plans"]
        trace = rows["U"]["disposition"]
        self.assertEqual(["P"], trace["unresolved"])
        self.assertEqual(["move", "defer"], [x["action"] for x in trace["decisions"]])
        self.assertEqual(["OU"], [o["id"] for o in rows["L"]["orders"]])
        self.assertFalse(rows["L"]["dispatch_ready"])
        self.assertEqual(before, self.data)
        self.short["orders"][1]["priority"] = "P1"
        with self.assertRaisesRegex(ValueError, "仅允许延期"):
            forecast(self.data)
