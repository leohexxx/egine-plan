"""Cross-entry acceptance for the second delivery. All data synthetic."""
import unittest
from copy import deepcopy
from planner.dispatch import dispatch,validate_dispatch
from planner.multistart import solve,replay
from planner.replan import solve_repair
from test_joint_policy import scenario,task,step,worker,machine


class RoundTwoJoint(unittest.TestCase):
    def test_q14_q15b_keep_unfinished_steps_and_original_input(self):
        prep=step(120,id="prep",start=0,end=1,pre_completed=True)
        work=task("D",steps=[prep,step(30)])
        data=scenario(plans=[machine(orders=[task("C",pre_completed=True),work])])
        original=deepcopy(data)
        result=solve(data,attempts=1)
        self.assertTrue(replay(data,result)["ok"])
        self.assertEqual(["D"],result["required"])
        self.assertEqual([("D","1",480,510)],[(r["order"],r["step"],r["begin"],r["finish"]) for r in result["rows"]])
        self.assertEqual(2,len(result["completed"]))
        self.assertEqual(data,original)
        self.assertNotIn("joint_record",solve_repair(data))

    def test_q15b_explicit_brief_after_completed_preparation(self):
        seq=[step(120,id="prep",start=-1,end=0,pre_completed=True),
             dict(id="B",kind="briefing",start=0,end=1),step(30)]
        case=scenario(plans=[machine(orders=[task(steps=seq)])])
        r=dispatch(case)
        self.assertTrue(r["verified"])
        self.assertEqual(1,len(r["briefings"]))
        self.assertEqual([510],[row["begin"] for row in r["rows"]])
        seq[1]["pre_completed"]=True
        with self.assertRaises(ValueError):
            dispatch(case)

    def test_q23b_exchange_long_p1_recheck_and_opt_out(self):
        jobs=[task("A",steps=[step(30),step(30,id="2",start=2,end=3)]),
              task("B","P1",steps=[step(90)]),task("C","P1",steps=[step(30)]),
              task("D","P1"),task("E","P2",steps=[step(30)])]
        case=scenario(plans=[machine(window=150,orders=jobs)])
        old=solve(dict(case,exchange_attempts=0),attempts=1)
        self.assertEqual(["A","B"],old["selected"])
        r=solve(case,attempts=1)
        self.assertEqual(["A","C","D"],r["selected"])
        self.assertEqual("best_verified",r["scope_optimality"])
        self.assertTrue(r["trial_log"][0]["exchanges"][0]["accepted"])
        self.assertTrue(replay(case,r)["ok"])
        for n in (False,-1,101):
            with self.assertRaises(ValueError):
                solve(dict(case,exchange_attempts=n))

    def test_q55_members_attend_once_before_their_first_job(self):
        jobs=[task(str(i),has_briefing=True,steps=[step(60,crew={str(i):1})]) for i in range(2)]
        staff=[worker(str(i),normal=[[t,t+90]],trades={str(i):1}) for i,t in enumerate((480,600))]
        p=machine(window=210,orders=jobs,allow_split_briefing=True)
        data=scenario(workers=staff,plans=[p])
        r=dispatch(data)
        self.assertTrue(r["verified"])
        talks=r["briefings"]
        self.assertEqual([480,600],sorted(t["begin"] for t in talks))
        def audit(rows):
            return validate_dispatch(data,r["rows"],rows,"company")["ok"]
        self.assertTrue(audit(talks))
        self.assertFalse(audit(talks[:1]))
        self.assertFalse(audit(talks+talks[:1]))
        self.assertFalse(audit([talks[0],dict(talks[1],begin=630,finish=660)]))
        p["allow_split_briefing"]=False
        self.assertFalse(audit(talks))
        p["allow_split_briefing"]=True
        staff[1]["normal"]=[[480,690]]
        self.assertEqual(1,len(dispatch(data)["briefings"]))

    def test_q98_concurrent_equipment_chains_and_unavailable_worker(self):
        plans=[machine(name,orders=[task(name+suffix,steps=[step(30)]) for suffix in "12"])
               for name in ("U","V")]
        data=scenario(plans=plans,workers=[worker("A"),worker("B")])
        r=dispatch(data)
        self.assertEqual("equipment_crews",r["construction"])
        self.assertTrue(r["verified"])
        self.assertEqual(4,len(r["selected"]))
        self.assertTrue(validate_dispatch(data,r["rows"],[])["ok"])
        data["workers"][0]["unavailable"]=[[480,510]]
        self.assertFalse(validate_dispatch(data,r["rows"],[])["ok"])
        self.assertFalse(dispatch(data)["verified"])

    def test_q99_repair_history_mapping_changed_version_and_recheck(self):
        data=scenario(plans=[machine(window=180,orders=[task("A",version=1),task("B")])])
        record=solve_repair(data)["joint_record"]
        case=deepcopy(data)
        a,b=case["plans"][0]["orders"]
        a.update(id="A2")
        b.update(version=2)
        case["plans"][0]["orders"].append(task("C"))
        r=solve_repair(case,record,compare=True)
        self.assertTrue(r["verified"])
        self.assertEqual(["A2"],r["retained"])
        self.assertEqual(["B","C"],r["replanned"])
        self.assertEqual(["local","cold"],[t["path"] for t in r["trials"]])
        self.assertEqual(min(t["rank"] for t in r["trials"]),r["rank"])
        self.assertTrue(validate_dispatch(case,r["rows"],r["briefings"],"company")["ok"])
        record["rows"][0]["crew"]["焊工"]=["X"]
        cold=solve_repair(case,record)
        self.assertFalse(cold["hit"])
        self.assertEqual("cold",cold["chosen_path"])

    def test_q99_crew_absent_and_temporary_history(self):
        case=scenario()
        record=solve_repair(case)["joint_record"]
        case["workers"]=[worker("B")]
        r=solve_repair(case,record)
        self.assertTrue(r["hit"])
        self.assertFalse(r["used"])
        self.assertEqual(["B"],r["rows"][0]["crew"]["焊工"])
        case["temporary_exceptions"]=True
        self.assertNotIn("joint_record",solve_repair(case,record))

    def test_q99_reopen_joint_briefing_and_mutex(self):
        case=scenario(plans=[machine(window=240,orders=[task("A",briefing=30),task("B",briefing=30),
                                                      task("C")],mutex=[["B","C"]])])
        record=solve_repair(case)["joint_record"]
        case["plans"][0]["orders"][0]["steps"][0]["minutes"]=30
        r=solve_repair(case,record)
        self.assertTrue(r["verified"])
        self.assertEqual([],r["retained"])
        self.assertEqual(1,len(r["briefings"]))
