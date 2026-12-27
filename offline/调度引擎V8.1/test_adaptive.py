"""Black-box and negative tests. No test looks up a stored answer for V8.1."""
from copy import deepcopy
from collections import Counter
from pathlib import Path
from contextlib import redirect_stdout,redirect_stderr
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest,io,random
import v81base
from v81base import V8
from bench import dataset,read,V7,digest
from race import file,data_for
from hybrid import context,score,read_memory
from adaptive import solve
from policy81 import decide
import loadplan,plan81,hybrid


class Adaptive(unittest.TestCase):
    def plan(self,c,goal="time",scope="company",seconds=180,parent=None):
        d=context(data_for(c))
        r,state=read_memory(file("memory",parent,113) if parent else None,d,scope)
        return decide(d,goal,scope,seconds,r,state)

    def verify(self,d,**opts):
        original=digest(d)
        r=solve(d,**opts)
        self.assertNotIn("solver_error",r)
        self.assertEqual(digest(d),original)
        self.assertTrue(r["verified"],r.get('reason'))
        for k in ('primary','balanced'):
            q=r[k]
            z=score(context(d),q["rows"],q["briefings"],r["objective"],r['scope'])
            self.assertEqual(z["rank"],q["rank"])
            self.assertLessEqual(q["at"],r["budget"])
        self.assertFalse(r["automatic_release"])
        return r

    def test_routes(self):
        for c,want in [('T01H','short'),('S150','pack'),('S1000','pack'),
                       ('J30','compact'),('J100','joint'),('J100K','focus'),
                       ('F500','joint'),('J500','wide')]:
            with self.subTest(c=c):self.assertEqual(self.plan(c)['route'],want)

    def test_bypass_high_risk_and_other_goals(self):
        for s,g in [('unit','time'),('company','overtime'),('company','people')]:
            self.assertEqual(self.plan('J30',scope=s,goal=g)['route'],'joint')
        d=context(data_for("J30"))
        d['stage']='issued'
        self.assertEqual(decide(d,'time','company',20,None,"cold")['route'],'joint')
        d.pop("stage")
        d['resource_mode']='check'
        self.assertEqual(decide(d,'time','company',20,None,"cold")['route'],'joint')
        self.assertEqual(self.plan("S500",seconds=.5)['route'],'short')

    def test_small_changes_different_consequences(self):
        a=self.plan("J500D",parent="J500")
        b=self.plan("J1000D",parent="J1000")
        self.assertEqual((a["direct"],b["direct"]),(1,1))
        self.assertEqual(a["memory"],"probe")
        self.assertGreater(b['affected'],a['affected'])
        self.assertEqual(b['memory'],"cold")

    def test_staff_mutation_and_changed_rules(self):
        self.assertEqual(self.plan("S150F",parent="S150")['memory'],"cold")
        d=context(dataset("S150"))
        r,state=read_memory(file("memory","S150",113),d,"company")
        d["rules"]["max_work"]-=30
        z=decide(d,"time","company",20,r,"changed")
        self.assertEqual(z['memory'],"cold")
        self.assertIn("工时",z['memory_reason'])

    def test_no_double_reserve(self):
        import adaptive
        d=data_for('J30')
        m=read(file('memory','J30',113))['payload']
        def stop():
            return score(adaptive.context(d),m['rows'],m['briefings'])['finish']
        base=stop()
        p=d['plans'][0]
        self.assertEqual(p['restart'],30)
        p['restart_in_standard']=True
        self.assertEqual(stop(),base-30)
        self.assertEqual(p['restart'],30)
        p.update(delivery_in_standard=True,delivery=60)
        self.assertEqual(adaptive.context(d)['plans'][0]['delivery'],0)
        p['restart_in_standard']='false'
        self.assertEqual(solve(d,seconds=2)['status'],'review')

    def test_joint_envelope_and_mutex(self):
        d=context(data_for("J30"))
        r,_=read_memory(file("memory","J30",113),d,"company")
        for key,value in [('allow_night',True),('window',450),('restart',120),('begin',510)]:
            q=deepcopy(d)
            q['plans'][0][key]=value
            x=decide(q,"time","company",4,r,'changed')
            self.assertEqual(x['memory'],'cold')
            self.assertIn("停机",x['memory_reason'])
        d['plans'][0]['mutex']=[]
        x=decide(d,'time','company',4,r,'changed')
        self.assertGreaterEqual(x['affected'],6)
        self.assertEqual(x['memory'],'cold')

    def test_replay_then_edit(self):
        d=dataset("T01H")
        r=self.verify(d,seconds=1.2)
        with patch("adaptive._search",side_effect=AssertionError("should replay")):
            v=self.verify(d,history=r['memory'],seconds=1.2)
        self.assertEqual(v["decision"]["route"],"replay")
        self.assertEqual(r["primary"]["rows"],v["primary"]["rows"])
        d["workers"][0]["history"]=[]
        q=self.verify(d,history=r["memory"],seconds=1.2)
        self.assertNotEqual(q["decision"]["route"],"replay")

    def test_wrong_scope_and_bad_history(self):
        d=dataset('T01H')
        bad=read(file('memory','T01H',113))
        bad["payload"]["rows"]=[]
        q=self.verify(d,seconds=1.2,history=bad)
        self.assertEqual(q["history"],"damaged")
        q=self.verify(d,seconds=1.2,history=file("memory","S150",113))
        self.assertNotEqual(q["decision"]["route"],"replay")

    def test_cannot_use_expired_archive(self):
        d=dataset("T01H")
        old=read(file('memory','T01H',113))
        old['payload']['rows'].clear()
        old['checksum']=hybrid.fingerprint(old['payload'])
        r=self.verify(d,history=old,seconds=1.2)
        self.assertEqual(r['history'],'rejected')
        self.assertNotEqual(r['decision']['memory'],'exact')

    def test_schedule_under_relabel_and_input_permutation(self):
        d=dataset("S150")
        d["plan"]="validation-run"
        names={o["id"]:f"ticket-{i}" for i,o in enumerate(d["orders"])}
        for o in d["orders"]:
            o['id']=names[o['id']]
            for e in o.get("requires",[]):e['order']=names[e['order']]
        d['mutex']=[[names[x],names[y]] for x,y in d['mutex']]
        random.Random(21).shuffle(d["orders"])
        d["workers"].reverse()
        z=self.verify(d,seed=991,seconds=2.25)
        self.assertEqual(z['decision']['route'],'pack')
        self.assertTrue(z['business_verified'])
        self.assertTrue(set(z['primary']['selected'])<=set(names.values()))

    def test_rejected_capacity_plan_and_time_limit(self):
        d=dataset("S150")
        with patch.object(loadplan,'solve_intervals',return_value=None):
            r=self.verify(d,seconds=2.25)
        self.assertTrue(r['stats']['backward_attempts'])
        self.assertFalse(solve(d,seconds=1e-9)['verified'])

    def test_no_grade_relaxation(self):
        d=dataset("S150")
        o=next(x for x in d["orders"] if x["priority"]=="P0")
        step=next(s for s in o["steps"] if s.get("grades"))
        key=next(iter(step["grades"]))
        step["grades"][key]=[10,1]
        r=solve(d,seconds=2.1)
        self.assertFalse(r['business_verified'])
        self.assertFalse(r.get('primary'))

    def test_special_status_stays_special(self):
        d=dataset('J30')
        d.update(stage="executing",now=480)
        self.assertEqual(solve(d,seconds=.8)['status'],'review')
        d=dataset('T02')
        self.assertFalse(self.verify(d,seconds=2)["business_verified"])
        self.assertFalse(solve(d,objective="overtime",seconds=1)["verified"])

    def test_dual_and_sidecar(self):
        d=read(V8/'examples/两方案演示.json')
        r=self.verify(d,seconds=1.1)
        self.assertLess(r["primary"]["finish"],r["balanced"]["finish"])
        self.assertGreater(r["primary"]["cost"],r["balanced"]["cost"])
        z=self.verify(d,seconds=1.1,objective="people")
        self.assertEqual(z['primary']['people'],1)
        with TemporaryDirectory() as w,redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            path=Path(w)/'demo'
            cmd=[str(V8/'examples/两方案演示.json'),'--seconds','1','--out',str(path),'--strict']
            self.assertEqual(plan81.main(cmd),0)
            r=read(path/'result.json')
            self.assertEqual(r["version"],"8.1")
            self.assertEqual(len(list(path.glob('*.csv'))),6)
            with self.assertRaises(SystemExit):plan81.main(cmd)
            cmd[-2]=str(V8/'forbidden-test-target')
            with self.assertRaises(SystemExit):plan81.main(cmd)


if __name__=="__main__":unittest.main()
