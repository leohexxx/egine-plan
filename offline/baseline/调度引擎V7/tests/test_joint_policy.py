"""联合时钟与人力协调边界。分钟从首日 00:00 起算，以下数字仅用作测试。"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.coordination import compare_units, changes
from planner.dispatch import dispatch, validate_dispatch
from planner.loans import loan_capacity
from planner.rescue import recommend_rescue
from planner.timeline import audit_timeline


def worker(wid, **extra):
    return {"id": wid, "company": "乙", "normal": [[480, 1080]],
            "trades": {"焊工": 2}, **extra}


def step(minutes=60, **extra):
    return {"id": "1", "start": 1, "end": 2, "minutes": minutes, "crew": {"焊工": 1}, **extra}


def task(oid="O", priority="P0", **extra):
    return {"id": oid, "priority": priority, "company": "乙", "standard": "S" + oid,
            "equipment": "E", "team": "一班", "steps": [step()], **extra}


def machine(pid="U", **extra):
    return {"plan": pid, "plant": "厂", "unit": pid, "begin": 480, "delivery": 0,
            "restart": 0, "window": 60, "orders": [task("O" + pid)], **extra}


def scenario(**extra):
    return {"tick": 30, "min_segment": 60, "workers": [worker("A")], "plans": [machine()],
            "rules": {"max_work": 600, "rest": 480, "rolling": 840, "transfer": [15, 30, 60],
                      "handover": 30, "night": [[0, 360], [1320, 1440]]},
            "events": [], "proposals": [], "extensions": [], **extra}


def event(**extra):
    return {"order": "日修", "worker": "A", "kind": "work", "trade": "焊工",
            "begin": 480, "finish": 540, "plant": "厂", "unit": "U", "equipment": "E", **extra}


def daily(**extra):
    return event(**{"category": "日修", "movable": True, "latest_finish": 660, **extra})


def borrowing(**extra):
    return {"id": "甲需焊工", "source": "乙", "target": "甲", "trade": "焊工", "count": 5,
            "begin": 480, "finish": 540, "plant": "厂", "unit": "U", "equipment": "E", **extra}


def donor():
    staff = [worker(w) for w in "ABCDE"]
    orders = [task("A1", steps=[step(latest_finish=540)]), task("A2"), task("A3")]
    return scenario(workers=staff, plans=[machine(window=120, orders=orders)], loan_requests=[borrowing()])


def emergency():
    original = scenario(extensions=[30])
    return dict(workers=deepcopy(original["workers"]), rules=deepcopy(original["rules"]),
                events=[event(order="OU")], now=480, orders=deepcopy(original["plans"][0]["orders"]),
                request=dict(begin=480, minutes=30, plant="厂", unit="U", equipment="E",
                             crew={"焊工": 1}), impact_case=original, impact_workers={"焊工": ["A"]})


class HoursAndInsertion(unittest.TestCase):
    def test_q34_shift_translation_with_lunch(self):
        w = worker("A", shifts={"白": [[480, 720], [840, 1080]], "夜": [[1200, 1440]]},
                   shift="白", overtime=[[450, 480]], shift_flex={"earlier": 30, "step": 5})
        data = scenario(workers=[w], events=[event(begin=455)])
        result = audit_timeline(data)
        self.assertTrue(result["ok"], result)
        chosen = result["workers"]["A"]
        self.assertEqual((-25, [[455, 695], [815, 1055]]),
                         (chosen["shift_offset"], chosen["actual_normal"]))
        self.assertEqual(w["shifts"]["白"], chosen["reference_normal"])
        self.assertEqual(0, result["totals"]["overtime"])
        del w["shift_flex"]
        self.assertEqual(25, audit_timeline(data)["totals"]["overtime"])

    def test_q34_two_shifts_and_hard_boundaries(self):
        people = [worker("A", normal=[[480, 540]]),
                  worker("B", shifts={"早": [[360, 450]], "晚": [[540, 630]]},
                         shift_flex={"earlier": 30, "step": 30})]
        data = scenario(workers=people, plans=[machine(window=120, orders=[task(steps=[step(120)])])])
        result = dispatch(data)
        self.assertTrue(result["verified"], result)
        person = result["timeline"]["workers"]["B"]
        self.assertEqual(("晚", -30), (person["shift"], person["shift_offset"]))
        self.assertEqual([["A"], ["B"]], [r["crew"]["焊工"] for r in result["rows"]])
        self.assertEqual(30, result["timeline"]["totals"]["transfer"])
        for change in ({"shift": "早"}, {"shift_flex": {"earlier": 29}},
                       {"unavailable": [[510, 520]]}):
            blocked = deepcopy(data)
            blocked["workers"][1].update(change)
            self.assertFalse(dispatch(blocked)["verified"])
        people[1]["shift_flex"] = {"step": 0}
        self.assertFalse(audit_timeline(data)["ok"])

    def test_q36_wait_is_continuous_and_unmanned(self):
        # 11:00–11:30 作业，11:30–13:30 自然等待，等待中可做别的单。
        order = task("浇筑", steps=[step(30), step(120, id="2", start=2, end=3, kind="wait", crew={})])
        second = task("保温", steps=[step(30, earliest=690, latest_finish=720)])
        data = scenario(plans=[machine(begin=660, window=150, orders=[order, second])],
                        workers=[worker("A", normal=[[660, 720]])])
        result = dispatch(data)
        self.assertTrue(result["verified"], result)
        waiting = next(r for r in result["rows"] if r["step"] == "2")
        self.assertEqual((690, 810, {}), (waiting["begin"], waiting["finish"], waiting["crew"]))
        self.assertEqual(60, result["timeline"]["totals"]["work"])
        self.assertEqual(0, result["timeline"]["totals"]["wait"])
        waiting["finish"] = 750
        result["rows"].append(dict(waiting, begin=780, finish=840))
        data["plans"][0]["window"] = 180
        check = validate_dispatch(data, result["rows"], [])
        self.assertIn("无人等待或短工序被中断", str(check["errors"]))

    def test_q36_default_split_and_replace(self):
        staff = [worker("A", normal=[[480, 540]]), worker("B", normal=[[570, 660]])]
        data = scenario(workers=staff, plans=[machine(window=180, orders=[task(steps=[step(120)])])])
        result = dispatch(data)
        self.assertTrue(result["verified"], result)
        self.assertEqual((1, 1), (result["splits"], result["replacements"]))
        for flag in ("split", "change"):
            trial = deepcopy(data)
            trial["plans"][0]["orders"][0]["steps"][0][flag] = False
            self.assertFalse(dispatch(trial)["verified"])

    def test_q43_active_insertion_retains_mandatory(self):
        long_task = task("长", steps=[step(180)])
        urgent = task("急", priority="P1", steps=[step(30, earliest=600, latest_finish=630)])
        data = scenario(plans=[machine(window=210, orders=[long_task, urgent])])
        scheduled = dispatch(data)
        self.assertTrue(scheduled["verified"], scheduled)
        spans = sorted((r["begin"], r["finish"], r["order"]) for r in scheduled["rows"])
        self.assertEqual([(480, 600, "长"), (600, 630, "急"), (630, 690, "长")], spans)
        self.assertEqual(1, scheduled["splits"])
        long_task["steps"][0]["split"] = False
        self.assertEqual(["急"], dispatch(data)["deferred"])
        self.assertFalse(validate_dispatch(data, scheduled["rows"], [])["ok"])

    def test_q43_round_trip_and_hard_window(self):
        long_task = task("长", steps=[step(180)])
        urgent = task("急", priority="P1", equipment="隔壁", steps=[step(30, earliest=630, latest_finish=660)])
        data = scenario(plans=[machine(window=270, orders=[long_task, urgent])])
        r = dispatch(data)
        self.assertTrue(r["verified"], r)
        self.assertEqual(30, r["timeline"]["totals"]["transfer"])
        urgent["steps"][0]["latest_finish"] = 645
        self.assertFalse(validate_dispatch(data, r["rows"], [])["ok"])
        self.assertEqual(["急"], dispatch(data)["deferred"])


class DailyAndEmergency(unittest.TestCase):
    def test_q67_grouped_daily_no_double_assignment(self):
        data = scenario(workers=[worker("A"), worker("B")], events=[daily(), daily(worker="B")])
        before = deepcopy(data)
        report = compare_units(data)
        self.assertEqual(data, before)
        self.assertEqual("协调日修", report["recommendation"])
        proposed = [pair["after"] for pair in report["adjust_daily"]["daily_changes"]]
        self.assertEqual({"A", "B"}, {e["worker"] for e in proposed})
        self.assertEqual({(540, 600)}, {(e["begin"], e["finish"]) for e in proposed})
        data["events"][1]["locked"] = True
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q67_started_pause_only_after_confirmation(self):
        job = daily(started=True, scanned=True, finish=600, remaining=60, change=False)
        data = scenario(events=[job], now=540, plans=[machine(begin=540)])
        report = compare_units(data)
        self.assertEqual("协调日修", report["recommendation"])
        change = report["adjust_daily"]["daily_changes"][0]
        self.assertEqual([480, 540], change["preserved"])
        self.assertEqual((600, 660, "A"), tuple(change["after"][k] for k in ("begin", "finish", "worker")))
        for fields in (dict(priority="P1"), dict(locked=True), dict(remaining=None),
                       dict(split=False), dict(predecessor=True), dict(started=False)):
            trial = dict(data, events=[dict(job, **fields)])
            self.assertIsNone(compare_units(trial)["recommendation"], fields)

    def test_q67_continuous_handover_checks_location_and_skill(self):
        # B 同设备接替日修，A 独有三级资格，接定修。无接替赶路时间时不可追溯出发。
        job = daily(started=True, split=False, finish=600, remaining=60, grade=2)
        other = event(worker="B", order="此前任务")
        required = task(steps=[step(grades={"焊工": [3, 1]})])
        data = scenario(events=[job, other], now=540, plans=[machine(begin=540, orders=[required])],
                        workers=[worker("A", trades={"焊工": 3}), worker("B")])
        change = compare_units(data)["adjust_daily"]["daily_changes"][0]
        self.assertEqual((540, "B"), (change["after"]["begin"], change["after"]["worker"]))
        data["events"].pop()
        self.assertIsNone(compare_units(data)["recommendation"])
        data["events"].append(other)
        data["workers"][1]["validity"] = {"焊工": [[480, 570]]}
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q67_keep_completed_daily_history(self):
        prior = daily(step="已做", completed=True)
        pending = daily(step="待做", begin=540, finish=600)
        data = scenario(events=[prior, pending], now=540, plans=[machine(begin=540)])
        candidate = compare_units(data)["adjust_daily"]
        self.assertEqual(180, candidate["timeline"]["totals"]["work"])
        self.assertEqual(["待做"], [e["before"]["step"] for e in candidate["daily_changes"]])
        self.assertEqual(600, candidate["daily_changes"][0]["after"]["begin"])

    def test_q68_protected_delay_measured_on_copy(self):
        data = emergency()
        before = deepcopy(data)
        r = recommend_rescue(data)
        self.assertEqual(([], {"焊工": 1}), (r["selected"], r["shortage"]))
        impact = r["impact"]
        self.assertEqual("measured", impact["status"], impact)
        self.assertEqual({"焊工": 30}, impact["shortage_minutes"])
        self.assertEqual(30, impact["protected_overlaps"][0]["minutes"])
        p = impact["plans"][0]
        self.assertEqual((540, 570, 30, 30), (p["previous"], p["estimated"], p["extension"], p["required_extension"]))
        self.assertTrue(impact["management_required"])
        self.assertEqual(data, before)
        self.assertEqual(r, json.loads(json.dumps(r)))

    def test_q68_do_not_fabricate_delay(self):
        for field, expected in (("impact_workers", "review"), ("impact_case", "intervals_only")):
            data = emergency()
            del data[field]
            self.assertEqual(expected, recommend_rescue(data)["impact"]["status"])
        data = emergency()
        data["impact_case"]["plans"][0]["locked"] = True
        self.assertEqual("unknown", recommend_rescue(data)["impact"]["status"])
        data["impact_case"]["stage"] = "executing"
        self.assertEqual("review", recommend_rescue(data)["impact"]["status"])
        del data["request"]["minutes"]
        self.assertEqual("duration_unknown", recommend_rescue(data)["impact"]["status"])

    def test_q68_unqualified_assumptions_rejected(self):
        data = emergency()
        data["request"]["certificates"] = {"焊工": ["高危"]}
        self.assertEqual("review", recommend_rescue(data)["impact"]["status"])
        data["request"].pop("certificates")
        data["impact_case"]["workers"][0]["normal"] = [[480, 1080], [1140, 1200]]
        self.assertEqual("review", recommend_rescue(data)["impact"]["status"])

    def test_q68_stale_commitment_or_lock_stops_measurement(self):
        for item in (event(order="OU", locked=True), event(order="其他日修", begin=540, finish=570)):
            data = emergency()
            data["events"] = [item]
            r = recommend_rescue(data)
            self.assertEqual("review", r["impact"]["status"])
            self.assertNotIn("plans", r["impact"])

    def test_q68_available_backup_does_not_delay_restart(self):
        data = emergency()
        del data["impact_workers"]
        for obj in (data, data["impact_case"]):
            obj["workers"].append(worker("保驾", reserve=True))
        result = recommend_rescue(data)
        self.assertEqual("保驾", result["selected"][0]["worker"])
        self.assertEqual("candidates", result["impact"]["origin"])
        self.assertEqual(0, result["impact"]["plans"][0]["required_extension"])


class MachineCoordination(unittest.TestCase):
    def test_q81_original_window_then_defer_then_move(self):
        staff = [worker(k) for k in "ABCD"]
        plans = [machine(k, window=150, orders=[task(k, steps=[step(crew={"焊工": 3})])]) for k in ("U", "V")]
        data = scenario(workers=staff, plans=plans, proposals=[90])
        r = compare_units(data)
        self.assertEqual("公司原窗口", r["recommendation"])
        self.assertEqual(2, len(r["company"]["selected"]))
        for p in plans:
            p["window"] = 60
        plans[1]["orders"][0]["priority"] = "P2"
        r = compare_units(data)
        self.assertEqual("公司原窗口", r["recommendation"])
        self.assertEqual(["V"], r["company"]["deferred"])
        plans[1]["orders"][0]["priority"] = "P0"
        r = compare_units(data)
        self.assertEqual(2, len(r["alternatives"]))
        self.assertIn("平移", r["recommendation"])
        self.assertTrue(all(a["result"]["verified"] for a in r["alternatives"]))

    def test_q81_multi_window_and_budget(self):
        plans = [machine("U", locked=True), machine("V", proposals=[90]), machine("W", proposals=[180])]
        data = scenario(plans=plans)
        r = compare_units(data)
        self.assertTrue(r["search"]["exhausted"])
        self.assertEqual(3, r["search"]["evaluated"])
        best = [a for a in r["alternatives"] if a["label"] == r["recommendation"]][0]
        self.assertEqual({"V", "W"}, set(best["adjustments"]))
        self.assertTrue(best["result"]["verified"])
        self.assertEqual([[480, 540], [570, 630], [660, 720]], [x["proposed"] for x in r["impacts"]])
        limited = compare_units(dict(data, max_scenarios=2))
        self.assertFalse(limited["search"]["exhausted"])
        self.assertIsNone(limited["recommendation"])
        plans[2]["locked"] = True
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q81_shift_plus_extend_and_declared_bounds(self):
        data = scenario(plans=[machine(orders=[task(steps=[step(90)])], proposals=[30, 60],
                                       extensions=[30, 60], max_extend=30, offset_range=[0, 30],
                                       allowed_windows=[[480, 600]])],
                        workers=[worker("A", normal=[[510, 900]])])
        r = compare_units(data)
        self.assertEqual(3, r["search"]["configured"])
        self.assertEqual([510, 600], r["impacts"][0]["proposed"])
        self.assertIsNone(compare_units(dict(data, combined_adjustments=False))["recommendation"])
        data["plans"][0]["allowed_windows"] = [[480, 580]]
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q81_forbidden_original_window_never_recommended(self):
        data = scenario(plans=[machine(allowed_windows=[[570, 630]], proposals=[90])])
        self.assertFalse(dispatch(data)["verified"])
        result = compare_units(data)
        self.assertEqual([570, 630], result["impacts"][0]["proposed"])
        data["plans"][0]["locked"] = True
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q97_direct_two_adjusted_four(self):
        data = donor()
        saved = deepcopy(data)
        result = compare_units(data)["loan_capacity"]
        self.assertEqual("measured", result["status"], result)
        self.assertEqual(2, result["direct"]["covered"])
        self.assertEqual(4, result["adjusted"]["covered"])
        self.assertEqual(2, result["net_added"])
        self.assertEqual(1, result["adjusted"]["shortage"])
        self.assertEqual(set("DE"), set(result["direct"]["requests"][0]["workers"]))
        self.assertTrue(result["adjusted"]["changes"]["steps"])
        self.assertEqual(["A1", "A2", "A3"], sorted(r["order"] for r in result["adjusted"]["rows"]))
        self.assertEqual(data, saved)
        data["plans"][0]["window"] = 60
        self.assertEqual(2, loan_capacity(data)["adjusted"]["covered"])

    def test_q97_locked_people_and_predecessors_protected(self):
        data = donor()
        data["published_rows"] = dispatch(data)["rows"]
        for row in data["published_rows"]:
            row["locked"] = True
        r = loan_capacity(data)
        self.assertEqual(("published", 2, 0), (r["source"], r["adjusted"]["covered"], r["net_added"]))
        data["published_rows"][1]["finish"] += 30
        self.assertEqual("review", loan_capacity(data)["status"])
        data = donor()
        orders = data["plans"][0]["orders"]
        orders[1]["priority"] = "P2"
        orders[2]["requires"] = [{"order": "A2", "at": 1, "node": 2}]
        result = loan_capacity(data)
        self.assertIn("A2", {r["order"] for r in result["adjusted"]["rows"]})
        self.assertEqual(3, result["adjusted"]["covered"])

    def test_q97_no_double_loan_and_reusable_after_travel(self):
        data = scenario(plans=[], workers=[worker("A"), worker("B", reserve=True),
                                         worker("C", simulated=True), worker("D", validity={"焊工": []})],
                        loan_requests=[borrowing(count=1), borrowing(id="丙借人", count=1, target="丙", unit="V")])
        self.assertEqual(1, loan_capacity(data)["adjusted"]["covered"])
        data["loan_requests"][1].update(begin=540, finish=600)
        self.assertEqual(1, loan_capacity(data)["adjusted"]["covered"])
        data["loan_requests"][1].update(begin=570, finish=630)
        result = loan_capacity(data)["direct"]
        self.assertEqual((2, 1), (result["covered"], result["people"]))
        self.assertEqual(1, len(result["transfer"]))
        self.assertEqual("unit", result["transfer"][0]["tier"])

    def test_q97_travel_back_and_search_limit(self):
        data = scenario(plans=[], loan_requests=[borrowing(count=1, unit="V")],
                        events=[event(begin=550, finish=600)])
        self.assertEqual(0, loan_capacity(data)["direct"]["covered"])
        data["events"][0]["begin"] = 570
        self.assertEqual(1, loan_capacity(data)["direct"]["covered"])
        limited = loan_capacity(dict(donor(), max_loan_scenarios=1))
        self.assertEqual("limited", limited["status"])
        self.assertEqual(2, limited["direct"]["covered"])
        self.assertFalse(limited["optimality_proven"])

    def test_q97_direct_cannot_change_shift_or_use_standby(self):
        w = worker("A", normal=[[540, 660]], shift_flex={"earlier": 60, "step": 30})
        data = scenario(workers=[w], plans=[], loan_requests=[borrowing(count=1)])
        r = loan_capacity(data)
        self.assertEqual((0, 1), (r["direct"]["covered"], r["adjusted"]["covered"]))
        self.assertEqual(-60, r["adjusted"]["shift_changes"][0]["new_offset"])
        data = scenario(plans=[], loan_requests=[borrowing(count=1)], events=[event(kind="wait")])
        r = loan_capacity(data)
        self.assertEqual(0, r["direct"]["covered"])
        self.assertEqual(1, r["adjusted"]["covered"])

    def test_q97_no_hypothetical_donor_replacement(self):
        data = scenario(workers=[worker("A"), worker("B", simulated=True)],
                        loan_requests=[borrowing(count=1)])
        self.assertEqual(0, loan_capacity(data)["adjusted"]["covered"])
        data["workers"].append(worker("A", company="丙"))
        self.assertEqual("review", loan_capacity(data)["status"])

    def test_q100_prepared_issued_executing(self):
        data = scenario(plans=[machine(window=120)])
        before = dispatch(data)["rows"]
        data["plans"][0]["orders"].insert(0, task("新增", steps=[step(latest_finish=540)]))
        draft = compare_units(data)["company"]
        self.assertEqual(0, draft["costs"]["changes"])
        data.update(stage="issued", published_rows=before)
        issued = compare_units(data)["company"]
        self.assertEqual(2, issued["costs"]["changes"])
        self.assertEqual(60, issued["changes"]["shift"])
        before[0]["locked"] = True
        self.assertIsNone(compare_units(data)["recommendation"])
        data.update(stage="executing", now=510, actual_rows=[dict(before[0], finish=510)])
        result = compare_units(data)
        self.assertIsNone(result["recommendation"])
        fact = result["execution"]
        self.assertTrue(fact["read_only"])
        self.assertEqual([], fact["errors"])
        self.assertIn(["OU", "1"], fact["locked_steps"])
        self.assertEqual(30, fact["durations"][0]["recorded"])
        self.assertEqual(60, fact["durations"][0]["standard"])
        self.assertEqual(30, fact["timeline"]["totals"]["work"])

    def test_q100_execution_requires_known_facts(self):
        data = scenario(stage="executing", now=510)
        self.assertTrue(dispatch(data)["execution"]["warnings"])
        row = dict(order="OU", step="1", begin=480, finish=510, crew={"焊工": ["A"]})
        for rows in ([row, row], [dict(row, finish=530)], [dict(row, crew={"焊工": ["未知"]})]):
            trial = dict(data, actual_rows=rows)
            self.assertTrue(dispatch(trial)["execution"]["errors"])
            self.assertIsNone(compare_units(trial)["recommendation"])

    def test_q100_actuals_override_missing_stage(self):
        row = dict(order="OU", step="1", begin=480, finish=510, crew={"焊工": ["A"]})
        data = scenario(actual_rows=[row], now=510)
        data["plans"][0]["orders"][0]["steps"][0]["grades"] = {"焊工": [3, 1]}
        r = compare_units(data)
        self.assertIsNone(r["recommendation"])
        self.assertEqual("review", dispatch(data)["status"])
        self.assertIn("等级", str(r["execution"]["errors"]))

    def test_q100_actual_crew_swapping_is_a_change(self):
        x = dict(order="OU", step="1", begin=480, finish=510, crew={"焊工": ["A"]})
        y = dict(x, begin=510, finish=540, crew={"焊工": ["B"]})
        diff = changes([x, y], [dict(x, crew=y["crew"]), dict(y, crew=x["crew"])])
        self.assertEqual(["A", "B"], diff["workers"])
        self.assertEqual([["OU", "1"]], diff["steps"])

    def test_q100_keep_locked_crew_when_new_order_can_wait(self):
        data = scenario(workers=[worker("A"), worker("B")], plans=[machine(window=120)],
                        stage="issued", published_rows=[dict(order="OU", step="1", locked=True,
                        begin=480, finish=540, crew={"焊工": ["B"]})])
        data["plans"][0]["orders"].insert(0, task("新增", steps=[step(crew={"焊工": 2})]))
        result = compare_units(data)
        self.assertEqual("公司原窗口", result["recommendation"])
        self.assertEqual(["B"], result["company"]["rows"][0]["crew"]["焊工"])
        self.assertEqual(540, result["company"]["rows"][1]["begin"])
        self.assertEqual({"added": ["A"], "removed": []}, result["impacts"][0]["staff_changes"])

    def test_q109_key_unit_or_least_change(self):
        for target, expected_move in (("U", "V"), ("V", "U"), (None, "V")):
            data = scenario(plans=[machine("U", proposals=[120], key_unit=target=="U"),
                                   machine("V", proposals=[90], key_unit=target=="V")])
            r = compare_units(data)
            self.assertTrue(r["recommendation"].startswith(expected_move))
            self.assertIn("重点机组", r["recommendation_reason"])
            self.assertTrue(all(a["result"]["verified"] for a in r["alternatives"]))
            self.assertEqual(2, len(r["impacts"]))
            self.assertEqual([expected_move], [x["plan"] for x in r["impacts"] if x["proposed"] != x["original"]])

    def test_q109_two_other_moves_can_protect_key(self):
        data = scenario(plans=[machine("U", key_unit=True, proposals=[180]),
                               machine("V", proposals=[90]), machine("W", begin=570, proposals=[90])])
        r = compare_units(data)
        self.assertIn("V 平移", r["recommendation"])
        self.assertIn("W 平移", r["recommendation"])
        self.assertNotIn("U 平移", r["recommendation"])
        self.assertIn("0 台需调整", r["recommendation_reason"])


class RunnableExamples(unittest.TestCase):
    def test_examples_loans_and_impact(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        loans = json.loads((examples / "loans.json").read_text(encoding="utf8"))
        impact = json.loads((examples / "impact.json").read_text(encoding="utf8"))
        r = compare_units(loans)["loan_capacity"]
        self.assertEqual((2, 4, 2, 1), (r["direct"]["covered"], r["adjusted"]["covered"],
                                      r["net_added"], r["adjusted"]["shortage"]))
        q = recommend_rescue(impact)
        self.assertEqual(("shortage", []), (q["status"], q["selected"]))
        self.assertEqual(30, q["impact"]["plans"][0]["required_extension"])


if __name__ == "__main__":
    unittest.main()
