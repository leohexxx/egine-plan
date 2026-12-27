"""Entry boundaries, stale history, independent scoring, objective and CLI regressions."""
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import unittest,json,tempfile,io,contextlib
import boot
from bench import dataset,read,V7,save
from hybrid import solve,score,fingerprint,choose,context,import_v7
from planner.timeline import audit_rows
import run,short_hybrid,joint_hybrid


def example(k):return read(V7/'examples'/(k+'.json'))


class Entrance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=dataset("T01H")
        cls.base=solve(cls.d,seconds=1.2)
        assert cls.base["verified"] and cls.base["memory"]

    def test_only_global_infeasibility_is_reported(self):
        plan=read(V7/'results/ga/oracle/case-11-122.json')['plan']
        z=solve(plan,seconds=1)
        self.assertEqual(z["status"],"infeasible")
        self.assertFalse(z['verified'])
        self.assertTrue(z['infeasibility_proven'])
        self.assertEqual(solve(plan,seconds=1e-9)["status"],"unknown")
        local=dict(infeasibility_proven=True,status="infeasible",
                   exact_log=[dict(scope="local",mode="exact",status="infeasible")])
        with patch.object(short_hybrid,'run',return_value=local):
            self.assertEqual(solve(plan,seconds=1)["status"],"unknown")

    def test_legacy_first_in_fresh_worker(self):
        import subprocess,sys
        program="""
from run import solve,read,V7,initialize_solver
from planner import exact
from unittest.mock import patch
with patch.object(exact,'milp',wraps=exact.milp) as called:
    r=solve(read(V7/'examples/T01_invalid.json'),seconds=2)
    assert called.call_count and r['route']=='v7_special', r['status']
initialize_solver()
from test_joint_hybrid import JointHybrid
JointHybrid().test_incumbent_reaches_both_integer_backends_for_each_objective()
"""
        p=subprocess.run([sys.executable,'-B','-X','utf8','-c',program],
                         cwd=Path(__file__).parent,capture_output=True,text=True,encoding="utf8")
        self.assertEqual(p.returncode,0,p.stderr)

    def test_record_replay_no_dispatch(self):
        with patch.object(short_hybrid,"run",side_effect=AssertionError("调用了搜索")):
            replay=solve(self.d,history=self.base["memory"])
        self.assertTrue(replay["business_verified"])
        self.assertEqual(replay['history'],'replayed')
        self.assertEqual(replay['primary']['rank'],self.base['primary']['rank'])
        self.assertEqual(replay['primary']['rows'],self.base['primary']['rows'])

    def test_damaged(self):
        rec=deepcopy(self.base["memory"])
        rec["payload"]["rows"].pop()
        self.assertEqual(solve(self.d,history=rec,seconds=.4)['history'],'damaged')
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'broken.gz'
            f.write_bytes(b'error')
            self.assertEqual(solve(self.d,history=f,seconds=.4)['history'],'damaged')

    def test_resealed_missing_row(self):
        rec=deepcopy(self.base["memory"])
        rec["payload"]["rows"]=[r for r in rec["payload"]["rows"] if r["order"]!="A"]
        rec["checksum"]=fingerprint(rec["payload"])
        v=solve(self.d,history=rec,seconds=.5)
        self.assertEqual(v["history"],"rejected")
        self.assertIn('A',v['primary']['selected'])

    def test_different_scope(self):
        case=deepcopy(self.d);case["unit"]="其他厂线"
        r=solve(case,history=self.base["memory"],seconds=.4)
        self.assertNotEqual(r["history"],'replayed')

    def test_profile_changed(self):
        d=deepcopy(self.d);d['rules']['max_work']=30
        r=solve(d,history=self.base['memory'],seconds=.35)
        self.assertFalse(r['verified'])
        self.assertIsNone(r['memory'])

    def test_time_permissions_override_cache(self):
        d=deepcopy(self.d)
        for w in d['workers']:w.update(unavailable=[[0,d['window']]])
        r=solve(d,history=self.base["memory"],seconds=.25)
        self.assertFalse(r["verified"])
        self.assertNotEqual(r.get("history"),"replayed")

    def test_input_guard(self):
        for t in (0,-1,float("inf"),float("nan"),False):
            with self.assertRaises(ValueError):solve(self.d,seconds=t)
        with self.assertRaises(ValueError):solve(self.d,tolerance=-1)
        self.assertFalse(solve(self.d,seconds=1.e-8)["verified"])

    def test_raw_recheck_fails_witness(self):
        bad=deepcopy(self.base["primary"]["rows"])
        bad[0]["crew"]={"未知工种":["伪造"]}
        def tamper(d,seed,deadline,emit,*args):
            emit(bad,[],{"phase":"invalid"})
            return {"status":"optimal"}
        with patch.object(short_hybrid,"run",tamper):
            r=solve(self.d,seconds=1)
        self.assertFalse(r["verified"])
        self.assertEqual(r['rejected'],1)
        self.assertFalse(r["optimality_proven"])

    def test_retarget_reuse(self):
        for goal in ('people','overtime'):
            v=solve(self.d,objective=goal,history=self.base["memory"],seconds=.65)
            self.assertTrue(v["verified"],v.get('reason'))
            self.assertEqual(v['history'],'retargeted')
            self.assertEqual(v['primary']['rank'][2],v['primary'][goal])
            self.assertFalse(v["optimality_proven"])
            self.assertFalse(v.get("solver_error"))

    def test_all_jobs_fixed(self):
        x=solve(self.d,fixed=True,seconds=.55)
        self.assertTrue(x['verified'])
        self.assertEqual(len(x['primary']['required']),len(self.d['orders']))
        self.assertFalse(x['primary']['deferred'])

    def test_missing_rules_not_business_ready(self):
        d=example("T01")
        q=solve(d,seconds=.45)
        self.assertEqual(q["status"],"model_only")
        self.assertFalse(q["business_verified"])
        self.assertFalse(solve(d,objective="overtime",seconds=.4)["verified"])

    def test_weighted_tolerance_does_not_trade_projects(self):
        def item(p1,p2,t,c):return dict(rank=[-p1,-p2,t,c],people=3,finish=t,cost=c)
        a,b,c,d,e=item(4,1,20,10),item(4,1,21,1),item(3,9,18,0),item(4,1,22,0),item(4,0,18,0)
        self.assertEqual(choose([a,b,c,d,e],1),(a,b))
        self.assertEqual(choose([a,b,c,d,e],0),(a,a))

    def test_progress_cannot_mutate(self):
        d=deepcopy(self.d)
        r=solve(d,seconds=.45,progress=lambda ev,rows,brief:rows.clear())
        self.assertTrue(r["primary"]["rows"])
        self.assertEqual(self.d,d)

    def test_legacy_v7(self):
        orig=dataset('S150')
        rec=read(V7/'results/ga/paired/150/parent.json')
        q=import_v7(orig,rec)
        self.assertEqual(solve(orig,history=q,seconds=1.2)["history"],"replayed")
        rec["rows"].clear()
        with self.assertRaises(ValueError):import_v7(orig,rec)

    def test_partial_input(self):
        r=solve(example("T01_invalid"),seconds=2)
        self.assertFalse(r["business_verified"])
        self.assertNotEqual(r['status'],'feasible')
        self.assertIsNone(r["memory"])

    def test_temporary_link_no_rights(self):
        d=deepcopy(self.d)
        r=solve(d,seconds=1,decisions=[dict(target="A",action="exclude_once",link=d['orders'][0]['requires'][0],
             confirmed_by="test",reason="test",standard="SA",plan=d["plan"])])
        self.assertFalse(r['verified'])
        self.assertIsNone(r['memory'])

    def test_joint_specials(self):
        for c in ('temporary_transfer','shared_resources'):
            d=example(c)
            r=solve(d,seconds=1.1)
            self.assertTrue(r["business_verified"],(c,r.get("reason")))
            self.assertTrue(r["primary"]["conditions"])
            if c=='temporary_transfer':self.assertIsNone(r["memory"])

    def test_external_previous_current(self):
        d=example("external_plan");d['external']=example('external_previous')
        r=solve(d,seconds=1.3)
        self.assertTrue(r["business_verified"],r.get('reason'))
        self.assertIsNone(r["memory"])
        newer=dict(d,external_before=d['external'],external=example("external_updated"))
        self.assertFalse(solve(newer,seconds=.75)["verified"])

    def test_executing_not_replanned(self):
        d=example("dispatch");d['stage']='executing';d['now']=480
        r=solve(d,seconds=.4)
        self.assertFalse(r["verified"])
        self.assertFalse(r.get("automatic_release"))

    def test_reject_simulated_staff(self):
        d=example("dispatch");d["workers"][0]["simulated"]=True
        self.assertFalse(solve(d,seconds=.4)["verified"])

    def test_scenario_dimensions(self):
        from race import schedule,data_for,cases,PARENTS
        self.assertEqual(len(cases()),30)
        self.assertEqual(len(set(schedule())),107)
        for case,parent in PARENTS.items():
            self.assertNotEqual(fingerprint(data_for(case)),fingerprint(data_for(parent)))

    def test_cli_artifacts(self):
        with tempfile.TemporaryDirectory() as td,contextlib.redirect_stdout(io.StringIO()):
            target=Path(td)/'schedule'
            call=[str(V7/'examples'/'T01_hours.json'),'--seconds','.8','--out',str(target)]
            self.assertEqual(run.main(call),0)
            self.assertEqual(len(list(target.glob('*.csv'))),6)
            self.assertTrue(read(target/'result.json')['verified'])
            self.assertTrue((target/'history.json.gz').exists())
            with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):run.main(call)

    def test_v7_services(self):
        for name in ["rescue","forecast","timeline"]:
            x=run.legacy_module().compute(V7/'examples'/(name+'.json'),name,seconds=.6)
            self.assertFalse(x["source"]["write_back"])


if __name__=="__main__":unittest.main()
