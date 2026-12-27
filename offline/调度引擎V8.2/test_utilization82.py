"""Contract examples, archived schedule cross-checks, and an independent minute oracle."""
import json
import random
import unittest
from copy import deepcopy

import base82
import utilization82 as u
from bench import read, dataset
from tools.full_review import hours_case


def work(a,b,**attrs):
    return dict(kind='work',worker='W',begin=a,finish=b,**attrs)


def regular(a,b,**attrs):
    return dict(id='W',normal=[[a,b]],main='钳',**attrs)


class Utilization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = u.cases()

    def test_2A(self):
        p,q = [self.evidence['2A'][k] for k in ('primary','balanced')]
        self.assertEqual((2,1),(p['used'],q['used']))
        for r in p,q:
            self.assertEqual((2,720,600,90,12.5,15.0),tuple(r[k] for k in
                        ('workers','gross','net','direct','whole_pct','net_pct')))

    def test_2B(self):
        r = self.evidence['2B']
        self.assertEqual([(30,30),(30,90),(60,120)],
                   [(r[k]['direct'],r[k]['gross']) for k in ('first','second','combined')])
        self.assertEqual(50.0,r['combined']['whole_pct'])

    def test_2C(self):
        r = self.evidence['2C']
        for s in ('before','net_input'):
            self.assertEqual(120, r[s]['gross'])
            self.assertEqual(180, sum(r[s]['deductions'].values()))
        self.assertIsNone(r['zero']['whole_pct'])

    def test_4A(self):
        r=self.evidence['4A']
        self.assertEqual(660,sum(r['totals'].values()))
        self.assertEqual([540,60,60],[r['totals'][k] for k in ('work','transfer','wait')])
        self.assertIn('A OVERLAP',str(r['conflict']))

    def test_4B(self):
        r=self.evidence['4B']
        self.assertEqual((62.5,60,'待核'),(r['whole_pct'],r['totals']['unassigned'],r['gap']['basis']))
        self.assertEqual(2,len(r['gap']['possible']))

    def test_4C(self):
        r=self.evidence['4C']
        self.assertEqual((0,0,0,90),(r['difference'],r['totals']['briefing'],
                                     r['totals']['wait'],r['totals']['unassigned']))
        self.assertNotIn('actual_idle_pct',u._no_labor())

    def test_frozen_scenarios(self):
        for c, v, expected in (
            ('T03','v8-old',(150,150,142,49770,72000,63000,69.13,79.0)),
            ('T04','v8-old',(700,651,526,132450,336000,294000,39.42,45.05)),
            ('T03','v81',(150,150,145,49770,72000,63000,69.13,79.0)),
            ('T04','v81',(700,689,622,132300,336000,294000,39.38,45.0))):
            with self.subTest((c,v)):
                d=hours_case(c)
                if v=='v8-old':
                    z=read(base82.V8/'trials/hours'/(c+'V8.json.gz'))['checks']['300']
                else:
                    z=read(base82.V81/'runs/day'/(c+'-v81.json.gz'))['observed']['300']
                before=deepcopy((d,z))
                q=u.analyze(d,z)
                self.assertEqual(before,(d,z))
                self.assertEqual(q,json.loads(json.dumps(q,allow_nan=False)))
                self.assertEqual(expected,tuple(q[k] for k in ('workers','used','peak','direct',
                                    'gross','net','whole_pct','net_pct')))
                self.assertEqual(0,q['difference'])
                self.assertEqual(q['workers'],len(q['groups']['worker']))
                self.assertTrue(min(s['begin'] for s in q['segments'])==480)
                self.assertTrue(max(s['finish'] for s in q['segments'])==960)

    def test_shared_service_eligibility_and_posting(self):
        windows=[dict(begin=0,finish=90,plan='P',plant='A',unit='U'),
                 dict(begin=60,finish=120,plan='Q',plant='B',unit='V')]
        q=u.ledger([regular(0,180)],[work(0,60,trade='焊',plant='A',unit='U')],windows)
        self.assertEqual(120,q['net'])
        self.assertEqual(180,q['groups']['unit'][u.POOL]['gross'])
        self.assertEqual(0,q['groups']['unit']['U']['gross'])
        self.assertEqual(60,q['groups']['trade']['焊']['direct'])
        self.assertEqual(180,q['groups']['trade']['钳']['gross'])
        self.assertEqual(180,sum(x['gross'] for x in q['groups']['trade'].values()))
        self.assertEqual(60,sum(x['direct'] for x in q['groups']['trade'].values()))
        self.assertIsNone(q['groups']['trade']['焊']['whole_pct'])
        aux={'workers':{'W':{'plans':['P'],'allocations':[dict(begin=0,finish=90,trade='焊')]}}}
        r=u.ledger([regular(0,180)],[work(0,60,trade='焊',plant='A',unit='U')],windows,assignment=aux)
        self.assertEqual(90,r['net'])
        self.assertEqual(90,r['groups']['trade']['焊']['gross'])

    def test_zero_work_and_unresolved_roster(self):
        workers=[regular(0,120),dict(id='X',shifts={'白':[[0,120]],'夜':[[120,240]]})]
        q=u.ledger(workers,[work(0,30)],[[0,120]])
        self.assertEqual('review',q['status'])
        self.assertIsNone(q['gross'])
        self.assertIsNone(q['net_pct'])
        self.assertEqual(25.,q['groups']['worker']['W']['whole_pct'])
        self.assertIn('X',q['unknown_calendar'])
        workers[1]['shift']='白'
        q=u.ledger(workers,[work(0,30)],[[0,120]])
        self.assertEqual(12.5,q['whole_pct'])
        self.assertEqual(2,q['workers'])
        self.assertEqual(1,q['used'])

    def test_idle_release_and_authorized_overtime(self):
        w=regular(0,180,overtime=[[180,240]])
        a={'workers':{'W':{'release':[[70,100]],'breaks':[[60,90]]}}}
        q=u.ledger([w],[work(0,60),work(160,200)],[[0,240]],night=[[160,240]],assignment=a)
        self.assertEqual(150,q['gross_original'])
        self.assertEqual(140,q['gross'])
        self.assertEqual(80,q['direct'])
        self.assertEqual(100,q['posted'])
        self.assertEqual(20,q['overtime'])
        self.assertEqual(20,q['direct_overtime'])
        self.assertEqual(40,q['night'])
        self.assertEqual(60,q['authorized_overtime'])
        self.assertEqual(160,q['invested'])
        self.assertEqual(0,q['difference'])
        self.assertEqual(10,q['deductions']['release'])

    def test_time_scope_and_ledger_attribution(self):
        cause=dict(worker='W',begin=25,finish=45,reason='设备独占',verified=True,order='O',step='S',rule='R')
        q=u.ledger([regular(0,100)],[work(0,25),work(40,60,external=True)],[[0,100]],assignment={
                  'causes':[cause,dict(cause,begin=60,finish=70,record='设备日志')],'observation':[10,80]})
        self.assertEqual((50,15),(q['gross'],q['direct']))
        gaps=[(s['begin'],s['finish'],s['basis']) for s in q['segments'] if s['kind']=='unassigned']
        self.assertEqual([(25,40,'模型推断'),(60,70,'有记录'),(70,80,'待核')],gaps)

    def test_joint_overtime_boundary(self):
        d=dataset('J100K')
        choice=read(base82.V81/'runs/v81/cold/J100K/113.json.gz')['primary']
        q=u.analyze(d,choice)
        self.assertEqual(0,q['difference'])
        self.assertEqual(choice['overtime'],q['overtime']+q['external_overtime'])
        self.assertEqual(3000,q['external_overtime'])
        self.assertEqual(q['totals']['transfer'],choice['transfer'])
        self.assertFalse(any(s.get('order','').startswith('日修') and s['kind']=='work'
                             for s in q['segments']))

    def test_reject_overlap_and_bogus_coverage(self):
        for rows in ([work(0,15),work(14,45)],
                     [work(0,15,covered_by='briefing')],
                     [dict(work(0,15),kind='prepare',covered_by='briefing')]):
            with self.assertRaises(ValueError):
                u.ledger([regular(0,50)],rows,[[0,50]])

    def test_missing_rules_and_empty_windows(self):
        self.assertIsNone(u.analyze({'rules':{}},{})['gross'])
        q=u.ledger([regular(0,60)],[work(0,30)],[[20,20]])
        self.assertEqual(50.,q['whole_pct'])
        self.assertIsNone(q['net_pct'])

    def test_plan_grant_is_a_ceiling_only(self):
        d = dict(orders=[dict(id='O',steps=[dict(id='S')])],window=120,start_minute=540,
                 workers=[dict(regular(0,60),available=[[0,120]],overtime=[[60,120]])],
                 rules=dict(max_work=360,rest=480,rolling=480,transfer=[0,0,0],night=[]),
                 overtime=[[60,90]])
        p = dict(rows=[dict(order='O',step='S',begin=0,finish=75,crew={'钳':['W']})])
        q = u.analyze(d,p)
        self.assertEqual((60,15,30,75),(q['direct'],q['overtime'],q['authorized_overtime'],q['invested']))
        self.assertEqual(0,q['difference'])

    def test_missing_actual_calendar_never_assume_normal(self):
        raw = read(base82.V8/'examples/两方案演示.json')
        q = read(base82.V8/'班表示例/两方案演示/result.json')['primary']
        result = u.analyze(raw,q,assignment={'source':'actual'})
        self.assertIsNone(result['gross'])
        self.assertEqual(90,result['posted'])
        self.assertIsNone(result['whole_pct'])

    def test_weighted_rollup_by_minutes(self):
        workers=[regular(0,60),dict(id='X',normal=[[0,240]])]
        q=u.ledger(workers,[work(0,60)],[[0,240]])
        self.assertEqual(20.,q['whole_pct'])
        self.assertEqual(1,q['peak'])

    def test_calendar_sweep_vs_minute_reference(self):
        rng=random.Random(223)
        for _ in range(20):
            spans=[(start:=rng.randrange(1400),start+rng.randrange(1,300)) for i in range(8)]
            blocked=set().union(*(set(range(x,y)) for x,y in spans))
            free=set(range(1800))-blocked
            targets=set(rng.sample(sorted(free),min(80,len(free))))
            raw=[work(t,t+1) for t in targets]
            q=u.ledger([regular(0,1800,busy=spans[:4],unavailable=spans[4:])],
                       raw,[[80,550],[430,920]],assignment={'date':'2026-01-31'})
            self.assertEqual((len(free),len(free&set(range(80,920))),len(targets&set(range(80,920)))),
                             (q['gross'],q['net'],q['net_direct']))
            self.assertEqual(sum(x['gross'] for x in q['periods']['month'].values()),len(free))


if __name__=='__main__':
    unittest.main()
