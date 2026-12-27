"""联合调度回归。全部使用独立小样，检查推荐、手动重算和原始输入。"""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from planner.alternatives import reconsider
from planner.coordination import compare_units
from planner.dispatch import dispatch, validate_dispatch
from planner.forecast import forecast
from planner.multistart import solve
from test_joint_policy import machine, scenario, step, task, worker


def conflict():
    return scenario(
        workers=[worker("A", trades={"焊工": 2, "钳工": 2}), worker("B"),
                 worker("C", company="甲", trades={"钳工": 2})],
        plans=[machine("U1", orders=[task("O1", steps=[step(crew={"焊工": 1, "钳工": 1})])]),
               machine("U2", orders=[task("O2", company="甲", steps=[step(crew={"钳工": 1})])])],
        proposals=[90])


class CompanyRecommendationTests(TestCase):
    def test_q96_original_unit_solution_beats_move(self):
        data = conflict()
        for proposals in ([90], []):
            data["proposals"] = proposals
            before = deepcopy(data)
            result = compare_units(data)
            self.assertEqual("公司原窗口", result["recommendation"])
            self.assertEqual(["O1", "O2"], result["company"]["selected"])
            self.assertTrue(result["company"]["verified"])
            self.assertEqual(before, data)

    def test_q96_independently_recheck_unit_when_company_search_misses(self):
        data = conflict()
        unit = dispatch(data, "unit")
        unknown = dict(status="unknown", verified=False)

        def miss_original(case, scope="company"):
            if scope == "company" and all(p["begin"] == 480 for p in case["plans"]):
                return unknown
            return dispatch(case, scope)

        with patch("planner.coordination.dispatch", side_effect=miss_original):
            result = compare_units(data)
        self.assertEqual("公司原窗口", result["recommendation"])
        self.assertEqual(unknown, result["company_search"])
        self.assertEqual("unit_rechecked", result["company"]["candidate_source"])
        self.assertEqual("company", result["company"]["scope"])
        self.assertEqual("unit", result["unit"]["scope"])
        self.assertEqual(unit["rows"], result["company"]["rows"])

        def reject_company(case, rows, briefs, scope):
            checked = validate_dispatch(case, rows, briefs, scope)
            if scope == "company":
                checked["errors"].append("模拟公司复核失败")
            return checked

        with patch("planner.coordination.dispatch", side_effect=miss_original), \
                patch("planner.coordination.validate_dispatch", side_effect=reject_company):
            result = compare_units(data)
        self.assertIsNone(result["recommendation"])
        self.assertTrue(result["unit"]["verified"])
        self.assertFalse(result["company"]["verified"])

    def test_q81_p1_unselected_separate_from_eligible_p2(self):
        data = scenario(plans=[machine(orders=[task("A"), task("B", "P1"), task("C", "P2")])],
                        extensions=[60])
        result = compare_units(data)
        self.assertEqual("公司原窗口", result["recommendation"])
        self.assertEqual(["B", "C"], result["company"]["deferred"])
        for summary in (result["company"], result["impacts"][0]):
            self.assertEqual(["B"], summary["to_confirm"])
            self.assertEqual(["C"], summary["suggest_defer"])
        self.assertIn("P1 待协调 1 项", result["recommendation_reason"])
        self.assertIn("P2 建议暂缓 1 项", result["recommendation_reason"])
        extended = result["alternatives"][0]["impacts"][0]
        self.assertEqual([], extended["to_confirm"])
        self.assertEqual(["C"], extended["suggest_defer"])

    def test_q100_actual_work_needs_certificate_through_finish(self):
        data = scenario(stage="executing", now=540,
                        actual_rows=[dict(order="OU", step="1", begin=480, finish=540,
                                          crew={"焊工": ["A"]})])
        data["plans"][0]["orders"][0]["steps"][0]["certificates"] = {"焊工": ["焊接证"]}
        for end, valid in ((539, False), (540, True)):
            data["workers"][0]["certificates"] = {"焊接证": [[480, end]]}
            result = compare_units(data)
            self.assertIsNone(result["recommendation"])
            self.assertEqual(valid, not result["execution"]["errors"])
        order = data["plans"][0]["orders"][0]
        order["certificates"] = order["steps"][0].pop("certificates")
        data["workers"][0]["certificates"] = {}
        execution = compare_units(data)["execution"]
        self.assertIn("附加证书", str(execution["errors"]))
        self.assertEqual(60, execution["timeline"]["totals"]["work"])

    def test_q100_execution_flags_and_nested_actuals_require_review(self):
        data = scenario(plans=[machine(orders=[task("OU", "P2")])])
        plan = data["plans"][0]
        order = plan["orders"][0]
        rows = [dict(order="OU", step="1", begin=480, finish=540, crew={"焊工": ["A"]})]
        for item, key, value in ((data, "started", True), (plan, "actual_rows", rows),
                                 (order, "stage", "executing"), (order["steps"][0], "stage", "executing")):
            with self.subTest(key=key):
                item[key] = value
                before = deepcopy(data)
                result = compare_units(data)
                self.assertIsNone(result["recommendation"])
                self.assertEqual("review", result["status"])
                self.assertEqual("review", reconsider(data, ["OU"])["status"])
                if key == "actual_rows":
                    self.assertIn("分层实绩", str(result["execution"]["errors"]))
                self.assertEqual(before, data)
                del item[key]

    def test_q105_company_recommendation_warns_before_manual_defer(self):
        order = task("B", "P2", last_done="2026-05-02", cycle_days=30, next_window="2026-07-20")
        data = scenario(plans=[machine(date="2026-06-25", orders=[task("A"), order])],
                        extensions=[60])
        result = compare_units(data)
        self.assertEqual("可能超周期", result["deferral_checks"][0]["status"])
        self.assertIn("点检员", result["recommendation_reason"])
        self.assertEqual(result["deferral_warnings"], result["company"]["deferral_warnings"])
        self.assertEqual([], result["alternatives"][0]["result"]["deferral_warnings"])
        self.assertEqual([], result["alternatives"][0]["result"]["deferral_checks"])
        trial = solve(data, attempts=1)
        self.assertTrue(trial["verified"])
        self.assertNotIn("deferral_checks", trial)
        self.assertNotIn("deferral_warnings", trial)
        order["latest"] = "2026-06-30"
        result = compare_units(data)
        self.assertTrue(result["deferral_checks"][0]["hard_violation"])
        self.assertEqual([], result["company"]["suggest_defer"])
        self.assertEqual(["B"], result["company"]["protected_unselected"])
        del order["next_window"]
        self.assertIn("下次窗口未知", compare_units(data)["recommendation_reason"])

    def test_q105_trial_dates_follow_midnight_crossings(self):
        for original, begin, target, blocked in (
                ("2026-06-25", 480, 1920, True), ("2026-06-25", 480, 1800, True),
                ("2026-06-26", 1800, 480, False), ("2026-06-25", 480, 540, False)):
            with self.subTest(begin=begin, target=target):
                order = task("B", "P2", latest="2026-06-26", next_window="2026-06-26")
                data = scenario(plans=[machine(date=original, begin=begin, orders=[task("A"), order])],
                                workers=[worker("A", normal=[[target, target + 60]])],
                                proposals=[target - begin])
                before = deepcopy(data)
                result = compare_units(data)
                trial = result["alternatives"][0]["result"]
                self.assertEqual(blocked, result["deferral_checks"][0]["hard_violation"])
                self.assertEqual([] if blocked else ["B"], trial["eligible_deferrals"])
                self.assertEqual([] if blocked else ["B"], result["impacts"][0]["suggest_defer"])
                self.assertEqual(before, data)


class DeferralTests(TestCase):
    def setUp(self):
        self.orders = [task("A", "P2"), task("B", "P2", requires=[dict(order="A", at=1, node=2)]),
                       task("C", "P2", requires=[dict(order="B", at=1, node=2)]), task("D", "P2")]
        self.data = scenario(plans=[machine(window=240, orders=self.orders, date="2026-06-25")])

    def test_q70_locks_cover_prerequisites_across_entry_points(self):
        self.data["published_rows"] = dispatch(self.data)["rows"]
        next(r for r in self.data["published_rows"] if r["order"] == "C")["locked"] = True
        before = deepcopy(self.data)
        for result in (dispatch(self.data), solve(self.data, attempts=1)):
            self.assertTrue(result["verified"])
            self.assertEqual(["D"], result["eligible_deferrals"])
        for oid in "ABC":
            with self.assertRaises(ValueError):
                reconsider(self.data, [oid])
        self.assertEqual(before, self.data)

    def test_q70_p1_and_elapsed_rows_protect_their_prerequisites(self):
        self.orders[2]["priority"] = "P1"
        self.assertEqual(["D"], dispatch(self.data)["eligible_deferrals"])
        self.orders[2]["priority"] = "P2"
        self.data.update(published_rows=dispatch(self.data)["rows"], now=481)
        self.assertNotIn("A", dispatch(self.data)["eligible_deferrals"])
        with self.assertRaises(ValueError):
            reconsider(self.data, ["A"])

    def test_q70_locked_briefing_protects_necessary_orders_only(self):
        for shared in (False, True):
            orders = [task("J", "P2", briefing=30)]
            if shared:
                orders.append(task("K", "P2", briefing=30))
            data = scenario(plans=[machine(window=150, orders=orders)])
            original = dispatch(data)
            data["published_rows"] = original["rows"]
            data["published_briefings"] = [dict(original["briefings"][0], locked=True)]
            expected = ["J", "K"] if shared else []
            self.assertEqual(expected, dispatch(data)["eligible_deferrals"])
            self.assertEqual(expected, solve(data, attempts=1)["eligible_deferrals"])
            if shared:
                self.assertEqual("simulation", reconsider(data, ["J"])["status"])
                self.assertEqual("review", reconsider(data, ["J", "K"])["status"])
            else:
                with self.assertRaisesRegex(ValueError, "锁定"):
                    reconsider(data, ["J"])

    def test_q105_defer_checks_all_dependent_orders_and_unknown_windows(self):
        self.orders[1].update(last_done="2026-05-02", cycle_days=30, next_window="2026-07-20")
        self.orders[2].update(latest="2026-06-30", next_window="2026-06-30")
        before = deepcopy(self.data)
        result = reconsider(self.data, ["A"])
        self.assertEqual("simulation", result["status"])
        self.assertEqual(["A", "B", "C"], result["excluded"])
        self.assertEqual(["下次窗口未知", "可能超周期", "未超最晚期限"],
                         [x["status"] for x in result["deferral_checks"]])
        self.assertEqual(2, len(result["warnings"]))
        self.assertTrue(all("点检员" in note for note in result["warnings"]))
        self.assertEqual(before, self.data)

    def test_q105_read_forecast_result_and_reject_explicit_limit(self):
        standard = dict(id="SC", category="定修", unit="U", kind="周期",
                        cycle_days=30, last_done="2026-05-02")
        snapshot = forecast(dict(as_of="2026-06-09", standards=[standard], plans=[
            dict(plan="U", unit="U", category="定修", type="M", date="2026-06-25", window=240,
                 orders=[dict(id="C", standard="SC", priority="P2", next_window="2026-07-20")])]))
        self.data["plans"][0]["deferral_checks"] = snapshot["plans"]["U"]["deferral_checks"]
        check = reconsider(self.data, ["C"])["deferral_checks"][0]
        self.assertEqual("可能超周期", check["status"])
        self.data["standards"] = [dict(standard, latest="2026-06-30")]
        self.assertEqual(["D"], dispatch(self.data)["eligible_deferrals"])
        with self.assertRaisesRegex(ValueError, "明示实施日期限制"):
            reconsider(self.data, ["A"])
        self.orders[2]["next_window"] = "2026-06-24"
        check = reconsider(self.data, ["C"])["deferral_checks"][0]
        self.assertEqual("下次窗口未知", check["status"])
