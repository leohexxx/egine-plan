"""Q11–15 and 111. Exercise detached intake previews through engine86.solve."""
from copy import deepcopy
from pathlib import Path
import csv
import gzip
import json
import unittest
from review86 import review
from test_daily86 import base,order,task

CASES={}
CHECKS={
 'test_11':('11','临时附加节点随试算结束撤销，同起点出边同步等待，保留原维标。'),
 'test_12':('12','同一计划同标准号两单均隔离，第三单继续计算。'),
 'test_13':('13','缺单给出提示，区分保持、本次有权解除和申请修订，未授权解除被拒。'),
 'test_14':('14','已提前完成整单及单道工序均保留追溯，后续施工不重复排。'),
 'test_15':('15a 15b','30 和 90 分钟准备均不计入停机，交付施工试车共 90 分钟。'),
 'test_111':('111','按单隔离，前置异常递归阻断下游，临时补缺工时与人数后试算，拒改非空字段。'),
 'test_cycle':('9 10 11 111','识别前置环、只隔离直接异常和下游，补全后按最长前置放行多条出边。'),
 'test_no_ready':('111','无正常委托时不得冒报整批完成。'),
}


class Review(unittest.TestCase):
    def setUp(self):
        self.logs=CASES[self._testMethodName]=[]

    def check(self,d,**kwargs):
        before=deepcopy(d)
        try:
            r=review(d,seconds=3,**kwargs)
        except ValueError as e:
            self.logs.append(dict(input=before,parameters=kwargs,rejected=str(e)))
            self.assertEqual(d,before)
            raise
        self.assertEqual(d,before)
        self.logs.append(dict(input=before,parameters=kwargs,output=r))
        trial=r['trial_result']
        if r['active_orders']:
            self.assertEqual(trial['status'],'feasible',trial.get('trace'))
            self.assertEqual(trial['version'],'8.6')
            for x in trial['options']:
                self.assertEqual(sorted({a['order'] for a in x['rows']}),r['active_orders'])
        if r['isolated'] or r['missing_required']:
            self.assertFalse(r['complete'])
            self.assertEqual(r['status'],'review')
        return r

    def test_11(self):
        d=base(n=2)
        order(d)['steps'][0]['minutes']=60
        order(d,1)['steps'].append(task('检查',1,3))
        edge=dict(target='B',order='A',node=2,at=1)
        for links,expected in [([],510),([edge],570),([],510)]:
            r=self.check(d,links=links)
            self.assertTrue(r['complete'])
            starts=[s['begin'] for s in r['trial_result']['options'][0]['rows'] if s['order']=='B']
            self.assertEqual(starts,[expected,expected])
            self.assertFalse(order(d,1)['requires'])

    def test_12(self):
        d=base(n=3)
        order(d,1)['standard']=order(d)['standard']
        r=self.check(d)
        self.assertEqual(r['isolated'],['A','B'])
        self.assertEqual(r['active_orders'],['C'])
        self.assertTrue(all(i['field']=='standard' for i in r['errors']))

    def test_13(self):
        d=base(n=2)
        edge=dict(order='缺失项目',node=2,at=1)
        order(d)['requires']=[edge]
        d['link_roles']=dict(source='合成角色表',releasers=['甲'])
        choice=dict(target='A',link=edge,plan='J1',standard='维标-A',confirmed_by='甲',reason='现场复核')
        r=self.check(d)
        self.assertIn('点检员',r['errors'][0]['message'])
        for action in ['keep','request_revision','exclude_once']:
            r=self.check(d,decisions=[dict(choice,action=action)])
            self.assertEqual(r['complete'],action=='exclude_once')
            self.assertEqual(order(d)['requires'],[edge])
        with self.assertRaisesRegex(ValueError,'授权名单'):
            self.check(d,decisions=[dict(choice,action='exclude_once',confirmed_by='乙')])

    def test_14(self):
        d=base(n=2)
        order(d)['pre_completed']=True
        order(d,1)['steps']=[task('准备',1,2,30,pre_completed=True),task('更换',2,3)]
        r=self.check(d)
        self.assertTrue(r['complete'])
        self.assertEqual(r['original_orders'],['A','B'])
        self.assertEqual(r['active_orders'],['B'])
        self.assertEqual([(x['order'],x['step']) for x in r['prepared']],[('A','拆卸'),('B','准备')])
        self.assertEqual(r['trial_result']['options'][0]['m']['work'],30)

    def test_15(self):
        for mins in [30,90]:
            d=base()
            order(d)['steps']=[task('提前',1,2,mins,pre_completed=True),task('开工',2,3)]
            r=self.check(d)
            self.assertEqual(r['prepared'][0]['minutes'],mins)
            self.assertEqual(r['trial_result']['options'][0]['m']['stop'],90)

    def test_111(self):
        d=base(n=3)
        order(d)['priority']='P2'
        order(d)['steps'][0].update(minutes=None,crew={'钳工':None})
        order(d,1)['requires']=[dict(order='A',node=2,at=1)]
        r=self.check(d)
        self.assertEqual(r['active_orders'],['C'])
        self.assertEqual(r['blocked'],['B'])
        self.assertEqual(r['missing_required'],['A','B'])
        self.assertIn('不能判断整批按期',r['message'])
        patches=[dict(order='A',step='拆卸',field=f,value=x) for f,x in [('minutes',30),('crew',{'钳工':1})]]
        r=self.check(d,patches=patches)
        self.assertTrue(r['complete'])
        self.assertEqual(len(r['patches']),2)
        self.assertIsNone(order(d)['steps'][0]['minutes'])
        with self.assertRaisesRegex(ValueError,'只允许'):
            self.check(d,patches=[dict(patches[0],order='C')])
        order(d).pop('equipment')
        r=self.check(d,patches=patches)
        self.assertEqual(r['active_orders'],['C'])
        self.assertEqual(r['errors'][0]['field'],'equipment')
        self.assertEqual(r['blocked'],['B'])

    def test_cycle(self):
        d=base(n=4)
        order(d)['steps'][0]['minutes']=60
        order(d,2)['steps'].append(task('检查',1,3))
        links=[dict(target='C',order=k,node=2,at=1) for k in ('A','B')]
        cycle=[dict(target=a,order=b,node=2,at=1) for a,b in [('A','B'),('B','A')]]
        r=self.check(d,links=links+cycle)
        self.assertEqual(r['blocked'],['C'])
        self.assertEqual(r['active_orders'],['D'])
        self.assertTrue(all(x['field']=='cycle' for x in r['errors']))
        r=self.check(d,links=links)
        times=[t['begin'] for t in r['trial_result']['options'][0]['rows'] if t['order']=='C']
        self.assertTrue(len(times)==2 and min(times)>=570)

    def test_no_ready(self):
        d=base()
        order(d)['steps']=[]
        r=self.check(d)
        self.assertFalse(r['trial_result']['options'])
        self.assertFalse(r['complete'])


def main():
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Review)
    result=unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful():
        return 1
    folder=Path(__file__).resolve().parent/'evidence'/'开单'
    folder.mkdir(exist_ok=True,parents=True)
    rows=[]
    for key,attempts in sorted(CASES.items()):
        path=folder/(key+'.json.gz')
        path.write_bytes(gzip.compress(json.dumps(attempts,ensure_ascii=False,allow_nan=False).encode(),mtime=0))
        ids,desc=CHECKS[key]
        for q in ids.split():
            rows.append([q,key,desc,'通过',len(attempts),path.name])
    with (folder/'V86开单验收.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['题号','用例','核查范围','结果','试算及反例次数','证据'])
        w.writerows(sorted(rows,key=lambda row:int(row[0].rstrip('ab'))))
    print('开单试算组数',len(CASES),'调用次数',sum(map(len,CASES.values())))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
