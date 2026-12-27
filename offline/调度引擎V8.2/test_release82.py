"""Counterexamples, input immutability, full named rosters and independent lower bounds."""
from copy import deepcopy
from contextlib import redirect_stdout,redirect_stderr
from tempfile import TemporaryDirectory
from pathlib import Path
import io,json,unittest
import base82
from base82 import V8,V81
import bench,adaptive,efficiency82,plan82,release82,stress82,utilization82
from hybrid import fingerprint


class Release(unittest.TestCase):
    def setUp(self):
        self.demo=V8/'examples/两方案演示.json'
        self.d=bench.read(self.demo)
        self.original=bench.read(V8/'班表示例/两方案演示/result.json')

    def test_no_later_deadline(self):
        a,b=(self.original[k] for k in ('primary','balanced'))
        self.assertGreater(b['resume'],a['resume'])
        with self.assertRaisesRegex(ValueError,'延迟'):
            release82.checked(adaptive.context(self.d),a,b['rows'])
        for x in (a,b):
            z=release82.analyze(self.d,x,seconds=2)
            self.assertEqual(z['retimed']['retained'],x['people'])
            self.assertTrue(z['fixed']['reduced_verified'])

    def test_same_quantity_not_same_ids(self):
        d,z=stress82.evaluation('v81','T04')
        _,orig=stress82.evaluation('v8','T04')
        q,p=z['primary'],orig['primary']
        self.assertEqual(len(set(q['selected'])-set(p['selected'])),8)
        self.assertEqual(q['count'],p['count'])
        with self.assertRaisesRegex(ValueError,'清单'):
            release82.checked(adaptive.context(d),p,q['rows'])

    def test_t03_t04_lower_and_witness(self):
        for c,n,work,peak,min_people in [('T03',136,49770,145,124),('T04',359,132300,622,318)]:
            with self.subTest(c=c):
                d,r=stress82.evaluation('v81',c)
                prev=fingerprint([d,r])
                out=release82.analyze(d,r['primary'],seconds=60)
                self.assertEqual(prev,fingerprint([d,r]))
                self.assertEqual(out['orders'],n)
                active={w['id'] for w in d['workers']}
                times=lambda q:sorted((x['order'],x['step'],x['begin'],x['finish']) for x in q['rows'])
                self.assertEqual(times(out['fixed']['result']),times(r['primary']))
                for k,m in [('fixed',peak),('retimed',min_people)]:
                    z=out[k]
                    self.assertTrue(z['proven'] and z['reduced_verified'])
                    self.assertEqual(z['retained'],m)
                    self.assertEqual(z['release'],len(active)-m)
                    self.assertEqual(z['net_new'],z['removed']-z['added'])
                    self.assertEqual(set(z['retained_ids']),active-set(z['release_ids']))
                    red=dict(d,workers=[w for w in d['workers'] if w['id'] in z['retained_ids']])
                    checked=adaptive.score(adaptive.context(red),z['result']['rows'],[])
                    self.assertEqual(set(checked['selected']),set(r['primary']['selected']))
                    self.assertEqual((checked['overtime'],checked['resume']),(0,480))
                    u=utilization82.analyze(red,checked)
                    self.assertEqual((u['difference'],u['posted']),(0,work))
                # Independent arithmetic, any 123-person or 317-person roster fails.
                jobs=[o for o in d['orders'] if o['id'] in out['ids']]
                for o in jobs:
                    self.assertEqual(o['steps'][0]['crew'],{'钳工':1})
                    self.assertEqual(o['steps'][-1]['crew'],{'钳工':1})
                    self.assertEqual([(s['start'],s['end']) for s in o['steps']],[(1,2),(2,3),(2,3),(3,4),(4,5)])
                if c=='T03':
                    eligible=sum('钳工' in w['trades'] for w in d['workers'])
                    self.assertEqual(eligible,90)
                    self.assertLess((2*eligible+12*123)*30,work)
                else:
                    ready={o['id'] for o in jobs if not any(dep['at']==1 for dep in o.get('requires',[]))}
                    edges=[pair for pair in d['mutex'] if set(pair)<=ready]
                    self.assertEqual(len({i for pair in edges for i in pair}),2*len(edges))
                    self.assertEqual(len(ready)-len(edges),280)
                    self.assertLess((280+13*317)*30,work)

    def test_guard_input_and_summary(self):
        r=deepcopy(self.original)
        r['primary']['rank'][0]-=1
        self.assertEqual(efficiency82.analyze(self.d,r)['status'],'review')
        self.d['restart']=60
        self.assertEqual(efficiency82.analyze(self.d,self.original)['choices'],{})

    def test_preserve_priority_and_predecessors(self):
        d,r=stress82.evaluation('v81','T03')
        x=deepcopy(r['primary'])
        old=next(o for o in d['orders'] if o.get('requires') and o['id'] in x['selected'])
        key=old['requires'][0]['order']
        x['rows']=[a for a in x['rows'] if a['order']!=key]
        with self.assertRaises(ValueError):release82.analyze(d,x,seconds=1)

    def test_scope_and_permissions(self):
        with self.assertRaises(ValueError):
            release82.analyze(self.d,self.original['primary'],seconds=1,allocated=['W02'])
        d=dict(self.d,resource_mode='joint')
        with self.assertRaises(ValueError):release82.analyze(d,self.original['primary'])
        with self.assertRaises(ValueError):release82.analyze(dict(self.d,stage='issued'),self.original['primary'])
        d=deepcopy(self.d)
        d['workers'].append(dict(d['workers'][1],id='R1',reserve=True))
        output=release82.analyze(d,self.original['primary'])
        self.assertNotIn('R1',output['fixed']['release_ids'])

    def test_missing_hours_has_no_result(self):
        d=bench.dataset('T02')
        r=bench.read(V81/'runs/v81/cold/T02/113.json.gz')
        x=efficiency82.analyze(d,r,release_seconds=1)
        self.assertEqual(x['status'],'review')
        self.assertEqual(x['choices'],{})

    def test_replay_identical_and_off(self):
        with TemporaryDirectory() as td,redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            a,b,c,d=[Path(td)/s for s in 'abcd']
            def invoke(folder,*args):
                return plan82.main([str(self.demo),'--out',str(folder),'--strict',*args])
            self.assertEqual(invoke(a,'--seconds','1'),0)
            self.assertFalse((a/'人效').exists())
            archive=a/'history.json.gz'
            before=archive.read_bytes()
            self.assertEqual(invoke(b,'--history',str(archive),'--analyze','--seconds','1'),0)
            self.assertEqual(archive.read_bytes(),before)
            self.assertEqual(invoke(c,'--saved',str(b/'result.json'),'--release-seconds','2'),0)
            self.assertTrue((c/'人效/人效诊断.html').is_file())
            self.assertFalse((c/'history.json.gz').exists())
            self.assertEqual(invoke(d,'--analyze','--seconds','1','--fixed'),0)
            x=bench.read(b/'人效/诊断.json.gz')
            self.assertEqual(x['history'],'replayed')
            for k,g in x['choices'].items():
                z=g['utilization']
                self.assertEqual((z['whole_pct'],z['net_pct']),(12.50,15.00))
                self.assertEqual(bench.read(a/'result.json')[k]['rows'],bench.read(b/'result.json')[k]['rows'])
            with self.assertRaises(SystemExit):invoke(a)

    def test_actual_no_hypothetical_release(self):
        g=efficiency82.analyze(self.d,self.original,release_seconds=2,assignment={'source':'actual'})
        self.assertEqual(g['status'],'review')
        self.assertIsNone(g['choices']['primary']['release'])

    def test_partial_is_not_full(self):
        d,r=stress82.evaluation('v81','T04')
        q=efficiency82.analyze(d,r)['choices']['primary']
        self.assertFalse(q['complete'])
        self.assertIsNone(q['bounds']['full']['alerts']['labor']['ratio'])
        self.assertEqual(q['bounds']['full']['max_orders'],359)
        self.assertEqual(q['utilization']['whole_pct'],39.38)
