"""Test the six bound and warning scenarios and independent roster A/B cross-checks."""
import json
import unittest
from copy import deepcopy
import bounds82 as b
from base82 import V8,V81
from bench import dataset,read
from tools.full_review import hours_case


class BoundsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_data = b.cases()

    def test_1A(self):
        x=self.test_data['1A']
        self.assertEqual((x['work'],x['labor'],x['combined'],x['actual']),(192000,20,20,20))
        self.assertEqual(x['partial']['count'],100)
        self.assertIsNone(x['partial']['actual'])
        self.assertIsNone(x['partial']['alerts']['combined']['ratio'])
        unique={(r['day'],w) for r in x['rows'] for w in r['crew']['钳工']}
        self.assertEqual(len(unique),400)
        for day in range(1,21):
            self.assertEqual(sum(r['day']==day for r in x['rows']),10)

    def test_1B(self):
        x=self.test_data['1B']
        self.assertEqual((x['labor'],x['chain'],x['trades']['焊工'],x['combined']),(20,24,28,28))
        self.assertEqual(x['work'],192000)
        self.assertIsNone(x['actual'])

    def test_1C(self):
        x=self.test_data['1C']
        self.assertEqual((x['net_window'],x['net_combined'],x['window_shortage']),(420,450,30))
        data=b._mutex_example()
        data.update(delivery_in_standard=True,restart_in_standard=True)
        y=b.analyze(data,None)['full']
        self.assertEqual(y['combined'],450)
        self.assertEqual(y['plans'][0]['net_window'],480)
        self.assertEqual(y['plans'][0]['window_shortage'],0)
        self.assertEqual(data['delivery'],30)

    def test_3A(self):
        x=self.test_data['3A']
        self.assertEqual(x['actual'],100)
        self.assertEqual((x['labor'],x['combined'],x['direct_ratio'],x['outside_direct_days']),
                         (20,20,.20,1600))
        self.assertEqual(x['alerts']['labor']['ratio'],5)
        self.assertEqual(x['alerts']['combined']['level'],'管理组审查')
        self.assertTrue(self.test_data['1A']['complete'])

    def test_3B(self):
        x=self.test_data['3B']
        self.assertEqual(x['rows'],self.test_data['3A']['rows'])
        self.assertEqual((x['labor'],x['combined'],x['faces']),(20,100,100))
        self.assertEqual(x['alerts']['labor']['ratio'],5)
        self.assertEqual(x['alerts']['combined']['ratio'],1)
        self.assertEqual(x['bottlenecks'],['作业面'])

    def test_3C(self):
        x=self.test_data['3C']
        self.assertEqual([a['level'] for a in x['boundaries']],
                        ['接近下界','提醒','提醒','重点分析','重点分析','专项复核','专项复核','管理组审查'])
        for key in ('zero','mixed','partial','error'):
            self.assertIsNone(x[key]['ratio'])
        self.assertEqual(x['four_staff']['direct_ratio'],1)
        self.assertEqual(x['four_staff']['combined'],100)

    def test_checked_day_rosters(self):
        for case,count,total,old_work,new_work,edge_count in [
            ('T03',136,150,49770,49770,14),('T04',359,400,132450,132300,41)]:
            orig=hours_case(case)
            a=read(V8/f'trials/hours/{case}V8.json.gz')
            z=read(V81/f'runs/day/{case}-v81.json.gz')
            self.assertEqual(a['input'],z['input'])
            item_sets=[]
            for choice,work in [(a['checks']['300'],old_work),(z['primary'],new_work)]:
                before=json.dumps((orig,choice),ensure_ascii=False,sort_keys=True)
                r=b.analyze(orig,choice)
                self.assertEqual(before,json.dumps((orig,choice),ensure_ascii=False,sort_keys=True))
                self.assertIsNone(r['full']['alerts']['combined']['ratio'])
                self.assertEqual((r['full']['max_orders'],r['full']['count']),(count,total))
                self.assertEqual((r['selected']['count'],r['selected']['work']),(count,work))
                self.assertEqual(len(r['full']['plans'][0]['mutex']['independent']),edge_count)
                self.assertEqual((r['selected']['actual'],r['selected']['combined']),(480,480))
                self.assertTrue(r['selected']['complete'])
                item_sets.append(set(r['selected']['ids']))
            self.assertEqual(len(item_sets[0]-item_sets[1]),0 if case=='T03' else 8)

    def test_mutex_overlaps_are_not_independent(self):
        d=b._mutex_example()
        d['orders'].append(dict(d['orders'][1],id='C'))
        d['mutex'].append(['A','C'])
        self.assertEqual(b.analyze(d,None)['full']['max_orders'],2)

    def test_absolute_joint_openings(self):
        d=dataset('J30')
        z=read(V81/'runs/v81/cold/J30/113.json.gz')
        r=b.analyze(d,z['primary'])
        self.assertEqual(r['selected']['actual'],840)
        self.assertEqual(r['selected']['span'],420)
        self.assertLessEqual(r['selected']['span_combined'],420)
        self.assertEqual(r['selected']['alerts']['combined']['level'],'提醒')

    def test_shared_capacity_and_bookings(self):
        d=b._mutex_example()
        d.update(unit='机组',mutex=[],resource_mode='joint',delivery=0,restart=0,
                 resources=[dict(id='吊车1',pool='起重',units=['机组'],available=[[0,480]])],
                 resource_bookings=[dict(resource='吊车1',begin=0,finish=30,unit='机组')])
        for o in d['orders']:
            o['steps'][0]['resource_needs']=[dict(pool='起重')]
        p=b.analyze(d,None)['full']['plans'][0]
        self.assertEqual(p['net_lower']['resources'],480)
        self.assertEqual(p['combined'],480)
        d['resources'].append(dict(d['resources'][0],id='吊车2'))
        self.assertEqual(b.analyze(d,None)['full']['combined'],240)
        d['resource_mode']='off'
        self.assertIsNone(b.analyze(d,None)['full']['plans'][0]['resources'])

    def test_one_person_two_qualifications_shared_capacity(self):
        d=b._mutex_example()
        d.update(delivery=0,restart=0,mutex=[])
        d['workers'][0].update(trades={'钳工':1,'焊工':3})
        d['workers'][1].update(trades={'电工':1})
        d['orders'][1]['steps'][0].update(crew={'焊工':1},grades={'焊工':[3,1]})
        r=b.analyze(d,None)['full']
        self.assertEqual((r['labor'],r['combined']),(225,450))
        d['workers'][0]['validity']={'焊工':[[0,100]]}
        p=b.analyze(d,None)['full']['plans'][0]
        self.assertTrue(p['insufficient'])
        self.assertIsNone(p['window_shortage'])
        self.assertIn(110,[z['shortage'] for z in p['trades']])
        d['workers'][0].pop('validity')
        d['orders'][1]['steps'][0]['certificates']={'焊工':['高处']}
        self.assertTrue(b.analyze(d,None)['full']['insufficient'])

    def test_calendar_changes_only_at_known_boundaries(self):
        d=b._mutex_example()
        d['mutex']=[]
        d['workers'][0]['available']=[[0,200],[100,480]]
        d['workers'][0]['busy']=[[0,90],[30,120]]
        d['workers'][1]['available']=[[120,480]]
        r=b.analyze(d,None)['full']['plans'][0]
        self.assertEqual(r['staff']['supply'],660)
        self.assertEqual(r['labor'],120+225+30)
        d['workers'][1]['available']=[]
        self.assertIsNone(b.analyze(d,None)['full']['labor'])

    def test_shift_union_and_calendar_shortfall(self):
        d=b._mutex_example()
        plan=dict(d,begin=480,mutex=[])
        staff=[dict(id=str(w),trades={'钳工':2},shifts={'早':[[480,600]],'晚':[[570,720]]},
                    shift_flex={'later':30},overtime=[[750,960]]) for w in range(2)]
        p=b.analyze(dict(plans=[plan],workers=staff),None)['full']['plans'][0]
        self.assertEqual(p['staff']['supply'],840)
        self.assertEqual(p['labor'],285)
        days=b.day_analysis([dict(id='a',crew={'钳工':1}),dict(id='b',crew={'焊工':1})],
                            {'1':['钳工','焊工'],'2':['电工']},[['1','2']]*2)
        self.assertEqual((days['labor'],days['combined']),(1,2))

    def test_split_crew_and_wait(self):
        d=b._mutex_example()
        d.update(mutex=[])
        d['orders'][0]['steps'][0]['crew']={'钳工':2}
        d['orders'][1]['steps'][0].update(kind='wait',crew={})
        rows=[dict(order='A',step='s',begin=a,finish=a+120,crew={'钳工':['W0','W1']})
              for a in (30,180)]
        rows.append(dict(order='B',step='s',begin=30,finish=240,crew={}))
        p=b.analyze(d,dict(rows=rows))['full']
        self.assertEqual(p['work'],480)
        self.assertEqual(p['actual'],330)
        self.assertEqual(p['combined'],300)
        self.assertEqual(b.analyze(d,dict(rows=rows[1:]))['status'],'待核')

    def test_required_closure_parallel_dependencies_and_release(self):
        d=b._mutex_example()
        d.update(mutex=[],window=960)
        d['orders'][0]['priority']='P2'
        d['orders'][0]['steps'][0]['earliest']=90
        d['orders'][1]['requires']=[dict(order='A',node=2,at=1)]
        d['orders'][1]['steps'][0]['latest_finish']=530
        r=b.analyze(d,None)['required']
        self.assertEqual((r['count'],r['combined']),(2,570))
        self.assertEqual(r['plans'][0]['window_conflicts'][0]['earliest_finish'],540)
        d['orders'][1]['requires'][0]['node']='final'
        self.assertEqual(b.analyze(d,None)['required']['combined'],570)
        d['orders'][0]['requires']=[dict(order='B',node=2,at=1)]
        self.assertEqual(b.analyze(d,None)['status'],'待核')

    def test_workload_comparison_and_ambiguity(self):
        d=b._mutex_example()
        d.update(reported_workdays=1,reported_source='确认清单',start_minute=500)
        q=b.analyze(d,None)
        self.assertEqual(q['origin'],500)
        self.assertEqual(q['reported_comparison']['difference_days'],.0625)
        self.assertEqual(q['reported_comparison']['standard'],450/480)
        d.update(standard_day_minutes=450)
        self.assertEqual(b.analyze(d,None)['reported_comparison']['difference_days'],0)
        d.update(reported_workdays=-1)
        self.assertIsNone(b.analyze(d,None)['reported_comparison'])

    def test_bad_crew_is_not_completion(self):
        d=b._mutex_example()
        d.update(mutex=[])
        rows=[dict(order=k,step='s',begin=30,finish=n,crew={'钳工':['W0']})
              for k,n in [('A',270),('B',240)]]
        for roster in (['W0'],[],['W0','W1']):
            rows[1]['crew']['钳工']=roster
            result=b.analyze(d,dict(rows=rows))
            self.assertEqual(result['status'],'待核')
            self.assertIsNone(result['full']['actual'])

    def test_reject_unwitnessed_or_bad_staff(self):
        for crew in (['X','X'],['X','Y']):
            with self.assertRaises(ValueError):
                b.day_analysis([dict(id='A',crew={'钳工':2})],{'X':['钳工'],'Y':['电工']},
                               [['X','Y']],rows=[dict(id='A',day=1,crew={'钳工':crew})])
        with self.assertRaises(ValueError):
            b.demonstration(width=10,faces=2)


if __name__=='__main__':
    unittest.main()
