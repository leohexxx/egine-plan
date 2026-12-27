"""Small exact checks and counterexamples to spurious savings."""
from copy import deepcopy
import unittest
import upper88 as up
from bridge88 import v,e
from samples86 import case,worker,order,step

def sample(start=570):
    a=order('A',[step(duration=60)])
    b=order('B',[step(duration=60)])
    d=case([a,b],[worker('甲',[[480,720]]),worker('乙',[[480,720]])],window=240)
    rows=[dict(order=o,step='主作业',begin=t,finish=t+60,crew={'钳工':[w]})
          for o,t,w in [('A',480,'甲'),('B',start,'乙')]]
    return d,dict(rows=rows,briefings=[],cap=0)


class Upper(unittest.TestCase):
    def test_small_optimum(self):
        d,r=sample()
        before=deepcopy((d,r))
        result=up.run(d,dict(source=r,refine=True))
        self.assertEqual(before,(d,r))
        for x in result['options']:
            m,_,_=e.audit(d,x['rows'],x['briefings'],x['cap'])
            self.assertEqual((m['people'],m['travel'],m['work'],m['resume']),(1,15,120,{'P1':630}))
            self.assertEqual(m,x['m'])
            self.assertEqual(len(x['removed'])-len(x['added']),1)

    def test_displacement_time(self):
        d,r=sample(540)
        x=up.run(d,dict(source=r))
        # Back-to-back duties on different equipment need travel. No premature restart.
        self.assertTrue(all(a['m']['people']==2 for a in x['options']))
        d['plans'][0]['orders'][1]['equipment']='设备-A'
        self.assertEqual(up.run(d,dict(source=r))['options'][0]['m']['people'],1)

    def test_qualification_and_calendar(self):
        d,r=sample()
        d['workers'][0]['validity']={'钳工':[[480,540]]}
        d['workers'][1]['unavailable']=[[480,540]]
        self.assertTrue(all(x['m']['people']==2 for x in up.run(d,dict(source=r))['options']))
        d,r=sample()
        d['rules']['max_work']=120
        self.assertTrue(all(x['m']['people']==2 for x in up.run(d,dict(source=r))['options']))

    def test_borrow(self):
        d,r=sample()
        d['plans'][0]['orders'][1]['company']='二部'
        d['workers'][1]['company']='二部'
        self.assertEqual(up.run(d,dict(source=r))['options'][0]['m']['people'],2)
        v1=up.run(d,dict(source=r,cap=None))['options'][0]['m']
        self.assertEqual((v1['people'],v1['loans']),(1,1))

    def test_meeting(self):
        d,r=sample(600)
        for o in d['plans'][0]['orders']:o['briefing']=30
        r['rows'][0].update(begin=510,finish=570)
        r['briefings']=[dict(plan='P1',team='一部甲班',begin=480,finish=510,workers=['甲','乙'])]
        res=up.run(d,dict(source=r))
        for x in res['options']:
            self.assertEqual(x['m']['brief'],30)
            self.assertEqual(len(x['briefings'][0]['workers']),1)
        r['briefings'][0]['workers']=['甲']
        with self.assertRaises(ValueError):up.run(d,dict(source=r))

    def test_balance(self):
        d,r=sample()
        x=up.run(d,dict(source=r,balanced=True))['options'][0]
        self.assertEqual((x['m']['people'],x['m']['travel'],x['m']['overtime']),(2,0,0))
        d['plans'][0]['orders'][1]['equipment']='设备-A'
        y=up.run(d,dict(source=r,balanced=True))['options'][0]
        self.assertEqual((y['m']['people'],y['m']['travel'],y['m']['overtime']),(1,0,0))

    def test_no_forgery(self):
        d,r=sample()
        for bad in [dict(cap=-1),dict(cap=False),dict(flex=1),dict(balanced=True,flex=True)]:
            with self.assertRaises(ValueError):up.run(d,dict(source=r,**bad))
        r['m']=dict(people=1)
        with self.assertRaises(ValueError):up.run(d,dict(source=r))

    def test_flexible(self):
        d,r=sample(480)
        # Third duty sets the true deadline; moving one of two simultaneous jobs now helps.
        d['workers'].append(worker('丙',[[480,720]],trade='电工'))
        d['plans'][0]['orders'].append(order('C',[step(duration=60,crew={'电工':1})]))
        r['rows'].append(dict(order='C',step='主作业',begin=630,finish=690,crew={'电工':['丙']}))
        v=up.run(d,dict(source=r))
        self.assertEqual(v['options'][0]['m']['people'],3)
        self.assertEqual(v['options'][1]['m']['people'],2)
        self.assertEqual(v['options'][1]['shifted'],1)
        d['plans'][0]['orders'][0]['steps'][0]['latest_finish']=540
        d['plans'][0]['orders'][1]['steps'][0]['latest_finish']=540
        self.assertTrue(all(x['m']['people']==3 for x in up.run(d,dict(source=r))['options']))
