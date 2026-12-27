"""实名调度、整组候选及超时回归。只用小规模本地输入。"""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from planner.dispatch import dispatch, validate_dispatch, SearchDeadline
from planner.multistart import solve, replay
from test_joint_policy import machine, scenario, step, task, worker


class DispatchRegressions(TestCase):
    def test_shared_pool_compares_continuity_and_balance_on_original_objective(self):
        c = scenario(plans=[machine("U"),machine("V")],
                     workers=[worker("A",trades={"钳":2,"焊工":2}),worker("B")])
        result = solve(c,attempts=4)
        self.assertEqual([t["crew_preference"] for t in result["trial_log"]],
                         ["order_balance","same_trade"]*2)
        self.assertEqual(result["rank"],min(t["rank"] for t in result["trial_log"] if t["accepted"]))
        self.assertTrue(replay(c,result)["ok"])
        single = solve(c,attempts=1)
        self.assertEqual(single["rows"],dispatch(c)["rows"])

    def test_shortfall_and_manual_replacement(self):
        from planner.coordination import compare_units
        from planner.alternatives import reconsider
        o = task(company="甲",steps=[step(crew={"焊工":2})])
        c = scenario(plans=[machine(orders=[o])],workers=[worker("W1"),worker("W2")])
        r = compare_units(c)
        self.assertEqual(r["unit"]["status"],"unknown")
        period = r["staffing"]["periods"][0]
        self.assertEqual((480,540,2,0),tuple(period[k] for k in
                         ("begin","finish","local_shortfall_min","unfilled")))
        self.assertEqual(["乙","乙"],[w["source"] for w in period["support"]])
        many = scenario(plans=[machine(window=420,orders=[task(str(i),"P2") for i in range(10)])])
        before = deepcopy(many)
        for drop in (["7","8","9"],["6","8","9"]):
            result = reconsider(many,drop)
            self.assertEqual(result["completion"]["P2"],dict(total=10,excluded=3,selected=7,remaining=[]))
            self.assertEqual(result["result"]["resume"]["U"],900)
            self.assertEqual(len(result["staffing"]["periods"]),7)
            self.assertTrue(all(p["unfilled"]==0 for p in result["staffing"]["periods"]))
        self.assertEqual(many,before)

    def test_certificates_must_cover_whole_step_and_order(self):
        o = task(certificates={"焊工":["进场"]}, steps=[step(certificates={"焊工":["专项"]})])
        c = scenario(plans=[machine(orders=[o])])
        staff = c["workers"][0]
        staff["certificates"] = {"专项":[[480,540]]}
        self.assertEqual(dispatch(c)["status"],"unknown")
        staff["certificates"]["进场"] = [[510,540],[460,510]]
        before = deepcopy(c)
        result = dispatch(c)
        self.assertTrue(result["verified"])
        self.assertEqual(c,before)
        staff["certificates"]["进场"][1][1] = 509
        self.assertFalse(validate_dispatch(c,result["rows"],[])["ok"])
        self.assertEqual(dispatch(c)["status"],"unknown")

    def test_invalid_briefing_and_completed_input(self):
        for bad in (dict(has_briefing=True,briefing=0),dict(has_briefing=False,briefing=30),
                    dict(has_briefing="false"),dict(pre_completed="true"),
                    dict(steps=[step(pre_completed=1)])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                dispatch(scenario(plans=[machine(orders=[task(**bad)])]))

    def test_completed_work_is_archived_instead_of_redispatched(self):
        for finished in (task(pre_completed=True),task(steps=[step(pre_completed=True)])):
            c = scenario(plans=[machine(orders=[finished])])
            r = dispatch(c)
            self.assertEqual(r["rows"],[])
            self.assertEqual(r["required"],[])
            self.assertEqual(r["completed"][0]["order"],"O")
            self.assertFalse(validate_dispatch(c,dispatch(scenario(plans=[machine(orders=[task()])]))["rows"],[])["ok"])

    def test_briefing_node_is_not_work_completion(self):
        safe = dict(id="S",kind="briefing",start=0,end=1,minutes=30)
        a = task("A",steps=[safe,step()])
        b = task("B",requires=[dict(at=1, order="A", node=1)])
        c = scenario(plans=[machine(window=90,orders=[b,a])],workers=[worker("A"),worker("B")])
        r = dispatch(c)
        self.assertTrue(r["verified"])
        self.assertEqual([510,510], [row["begin"] for row in r["rows"]])
        self.assertEqual(r["demand"]["焊工"]["peak"], 2)
        bad = deepcopy(r["rows"])
        bad[-1].update(begin=480,finish=540)
        self.assertFalse(validate_dispatch(c,bad,r["briefings"])["ok"])

    def test_simulated_worker_not_in_ordinary_schedule_even_if_qualified(self):
        c = scenario()
        good = dispatch(c)
        c["workers"][0]["simulated"] = True
        self.assertEqual(dispatch(c)["status"],"unknown")
        self.assertFalse(validate_dispatch(c,good["rows"],[])["ok"])

    def test_rollback_only_removes_new_assignments_and_briefing_participants(self):
        a = task("A",briefing=30)
        b = task("B","P1",briefing=30,steps=[step(),step(id="2",start=2,end=3,minutes=150)])
        d = task("D","P2",briefing=30,steps=[step(crew={"钳":1})])
        c = scenario(plans=[machine(window=90,orders=[a,b,d])],
                     workers=[worker("A"),worker("B"),worker("C",trades={"钳":1})])
        r = dispatch(c)
        self.assertTrue(r["verified"])
        self.assertEqual(r["selected"],["A","D"])
        self.assertEqual(r["briefings"][0]["workers"],["A","C"])
        self.assertEqual(r["people"],2)

    def test_rare_skill_reservation_and_shorter_optional_orders(self):
        c = scenario(plans=[machine("U",orders=[task("X",steps=[step(crew={"钳":1})])]),machine("V")],
                     workers=[worker("A",trades={"钳":2,"焊工":2}),worker("B",trades={"钳":1})])
        r = dispatch(c)
        self.assertEqual(r["rows"][0]["crew"],{"钳":["B"]})
        items = [task("P",steps=[step(30)])]+[task(str(m),"P1",steps=[step(m)]) for m in [90,30,60]]
        self.assertEqual(dispatch(scenario(plans=[machine(orders=items,window=120)]))["selected"],
                         ["30","60","P"])

    def test_team_pattern_and_rejection_of_bad_candidate(self):
        c = scenario(workers=[worker("A",team="T",home_unit="U",available=[[480,540]])])
        self.assertEqual(dispatch(c)["construction"],"home_teams")
        bad = dispatch(c)["rows"]
        bad[0]["crew"]["焊工"] = ["伪造"]
        with patch("planner.team_candidate.team_rows",return_value=bad):
            safe = dispatch(c)
            self.assertEqual(safe["construction"],"general")
            self.assertEqual(safe["rows"][0]["crew"]["焊工"],["A"])

    def test_expired_budget_does_not_invent_infeasibility(self):
        c = scenario()
        out = solve(c,seconds=1e-12)
        self.assertEqual(out["status"],"unknown")
        self.assertTrue(out["budget_exhausted"])
        self.assertNotIn("rows",out)
        with patch("planner.multistart.dispatch",side_effect=[dispatch(c),SearchDeadline()]):
            out = solve(c,attempts=2,seconds=10)
        self.assertTrue(out["budget_exhausted"])
        self.assertTrue(replay(c,out)["ok"])
        out["eligible_deferrals"] = ["OU"]
        self.assertFalse(replay(c,out)["ok"])

    def test_early_group_retries_late_but_respects_explicit_strategy(self):
        workers = [worker("A",normal=[[480,780]]),worker("B",trades={"钳":1},normal=[[570,780]])]
        x = task("X",briefing=30,steps=[step(earliest=630)])
        y = task("Y",briefing=30,steps=[step(earliest=630,crew={"钳":1})])
        c = scenario(workers=workers,plans=[machine(window=240,orders=[x,y])])
        self.assertEqual(dispatch(dict(c,briefing_strategy="early"))["status"],"unknown")
        r = dispatch(c)
        self.assertEqual(r["construction"],"release_retry")
        self.assertEqual(r["briefings"][0]["workers"],["A","B"])
        self.assertTrue(validate_dispatch(c,r["rows"],r["briefings"])["ok"])
