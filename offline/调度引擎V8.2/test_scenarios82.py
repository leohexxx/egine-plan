"""Real stripped-scope V8.1 resource probes, and whole-day capacity witnesses."""
import unittest
from copy import deepcopy
from hashlib import sha256
from unittest.mock import patch

import base82
import adaptive
import scenarios82 as s


class Sensitivity(unittest.TestCase):
    def test_5A(self):
        a=s._trial_example(1)
        self.assertEqual(a['baseline']['finish'],450)
        self.assertEqual({z['seed'] for z in a['records']},{113,227,409})
        self.assertTrue(a['unchanged'])
        for r in a['records']:
            self.assertEqual(r['saved_minutes'],210)
            self.assertTrue(r['proved'])
            self.assertEqual(r['measured']['finish'],240)
            self.assertEqual(r['measured']['selected'],['A','B'])
            self.assertTrue(r['measured']['conditions']['resource_review']['verified'])
        tight=a['hard_window']
        self.assertEqual(tight['bound']['minimum_shortfall'],30)
        self.assertIsNone(tight['saved_minutes'])
        self.assertIsNone(tight['measured'])

    def test_5B(self):
        b=s._trial_example(2)
        self.assertEqual(len(b['records']),9)
        for seed in [113,227,409]:
            subset=[r for r in b['records'] if r['seed']==seed]
            self.assertEqual({r['label']:r['saved_minutes'] for r in subset},
                             {'作业面':0,'行车':0,'组合':210})
            self.assertTrue(all(r['proved'] and r['measured']['verified'] for r in subset))
            self.assertEqual(sum(r['measured']['overtime'] for r in subset),0)

    def test_5C(self):
        archive=[base82.V81/'runs/v81/archive/J30/113.json.gz',
                 base82.V81/'runs/v81/protocol.json',base82.V81/'adaptive.py']
        before=[sha256(p.read_bytes()).hexdigest() for p in archive]
        a=s._case5c()
        self.assertEqual(a['production_writes'],0)
        self.assertEqual(a['before'],a['after'])
        self.assertEqual(a['timeout'],'unverified')
        self.assertEqual(set(a['rejected']),{'changed','missing','conflict'})
        self.assertEqual(before,[sha256(p.read_bytes()).hexdigest() for p in archive])

    def test_6A(self):
        a=s._case6a()
        self.assertEqual(a['minimum_tested'],20)
        self.assertEqual(a['fastest_days'],20)
        self.assertEqual([r['lower_days'] for r in a['tiers']],[40,20,20,20])
        self.assertEqual([r['fixed_window']['extra'] for r in a['tiers']],[10,0,0,0])
        self.assertEqual([r['marginal_days_per_person'] for r in a['tiers']],[None,2,0,0])
        for r in a['tiers']:
            self.assertEqual(r['lower_days'],r['effective']['days'])
            self.assertEqual(r['effective']['person_minutes'],192000)
            self.assertTrue(r['optimal'])
            self.assertEqual(s.verify_days(a['case'],r['workers'],r['effective']['rows']),r['effective'])

    def test_6B(self):
        a=s._case6b()
        self.assertEqual([r['effective']['days'] for r in a['qualified']['tiers']],[28,19])
        self.assertEqual([r['effective']['days'] for r in a['unqualified']['tiers']],[28,28])
        self.assertEqual(a['qualified']['minimum_tested'],3)
        self.assertIsNone(a['unqualified']['minimum_tested'])
        z=a['unqualified']['tiers'][-1]
        self.assertFalse(any('增援' in r['crew'] for r in z['effective']['rows']))
        bad=deepcopy(z['effective']['rows'])
        bad[0]['crew']=['增援']
        with self.assertRaises(ValueError):
            s.verify_days(a['unqualified']['case'],z['workers'],bad)

    def test_6C(self):
        c=s._case6c()
        last=c['same_conditions']['tiers'][-1]
        self.assertTrue(last['search_fluctuation'])
        self.assertEqual(last['measured']['days'],3)
        self.assertEqual(last['effective']['days'],2)
        self.assertEqual(c['changed_conditions']['fastest_days'],3)
        self.assertNotIn('price',str(c))

    def test_disabled_and_no_permission(self):
        d=s._fixture()
        self.assertEqual(s.analyze(d,None)['status'],'disabled')
        self.assertEqual(s.analyze(d,None,options={'seconds':3})['status'],'not_comparable')
        with patch('adaptive.solve',side_effect=AssertionError('override forbidden')):
            for name in ['rules','locks','mutex','orders','available','resources','approved']:
                z=s.analyze(d,None,options={name:[], 'synthetic':True})
                self.assertEqual(z['status'],'not_comparable')
                self.assertIsNone(z['saved_minutes'])

    def test_same_count_changed_ids(self):
        d=s._fixture()
        p=d['plans'][0]
        for order in p['orders']:
            order['priority']='P2'
        p['orders'].append(dict(deepcopy(p['orders'][1]),id='C',standard='SC'))
        q=dict(selected=['A','B'],briefings=[],rows=[
            dict(order='A',step='1',begin=480,finish=720,crew={'钳工':['WA']}),
            dict(order='B',step='1',begin=720,finish=930,crew={'焊工':['WB']})])
        s._measure(d,q,'company',q['selected'])
        q['rows'][1]['order']='C'
        with self.assertRaisesRegex(ValueError,'不可比'):
            s._measure(d,q,'company',['A','B'])
        q['rows'][1]['order']='B'
        opt=dict(resource_cases={'加作业面':[dict(d['resources'][0],id='F2')]},synthetic=True,seed=113,seconds=2)
        r=s.analyze(d,q,options=opt)
        self.assertEqual(r['resources'][0]['effective']['selected'],['A','B'])
        self.assertEqual(r['priority'],{'A':'P2','B':'P2'})

    def test_live_grade_and_marginal(self):
        d=s._fixture()
        d.pop('resource_mode')
        d.pop('resources')
        d['workers'].pop()
        for o in d['plans'][0]['orders']:
            st=o['steps'][0]
            st.pop('resource_needs')
            st.update(crew={'钳工':1},grades={'钳工':[2,1]})
            o['equipment']='E'
        q=adaptive.solve(d,seconds=2)['primary']
        x=dict(d['workers'][0],id='L1',trades={'钳工':1})
        y=dict(d['workers'][0],id='L2')
        opt=dict(synthetic=True,seed=113,seconds=2,target_minutes=240,
                 staff_tiers={'低等级':[x],'符合要求':[y]})
        r=s.analyze(d,q,options=opt)
        self.assertEqual(r['status'],'verified')
        low,high=r['staff']
        self.assertEqual(low['target_status'],'impossible')
        self.assertEqual(low['staffing_bound']['roles'][1]['minimum_additional'],1)
        self.assertEqual(high['target_status'],'achieved')
        self.assertEqual(high['effective']['finish'],240)
        self.assertEqual(high['marginal_minutes_per_person'],210)
        self.assertEqual(len(d['workers']),1)
        self.assertEqual(r['recommendations'][0]['minimum_tested']['available'],3)

    def test_calendar_and_shortage(self):
        d=s._daily(4,'钳工',1,2)
        w=s._workers(2)
        w[0]['off_days']=[1]
        w[1]['through_day']=2
        z=s.day_curve(d,[w],1)
        r=z['tiers'][0]
        self.assertEqual(r['lower_days'],3)
        self.assertEqual(r['fixed_window']['status'],'face_limit')
        self.assertIsNone(r['fixed_window']['extra'])
        with self.assertRaisesRegex(ValueError,'条件改变'):
            s.day_curve(d,[w,s._workers(3)],2)
        self.assertEqual(s.day_curve(d,[s._workers(2,'焊工')],2)['tiers'][0]['status'],'horizon_exceeded')

    def test_guard_duplicate_reserve_unknown(self):
        d=s._fixture()
        d.update(resource_mode='off')
        o=dict(seed=113,synthetic=True,staff_tiers={'保驾':[dict(d['workers'][0],id='S',reserve=True)]})
        z=s.analyze(d,{},options=o)
        self.assertEqual(z['status'],'not_comparable')
        for extra in [d['workers'][0],o['staff_tiers']['保驾'][0],dict(d['workers'][0],id='S',busy=[[20,70]])]:
            with self.assertRaises(ValueError):
                s._extras(d,[extra],'workers')


if __name__=='__main__':
    unittest.main()
