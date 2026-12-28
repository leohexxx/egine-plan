"""Counterexamples for transactional chain moves and overtime accounting."""
from copy import deepcopy
import unittest
from bridge89 import e,v
from improve89 import Neighborhood,run,validate
from samples86 import case,worker,order,step


def row(key,job,t,crew):
    return dict(order=key,step=job,begin=t,finish=t+30,crew={'钳工':crew})


def workers(k):
    return [worker('W'+str(h),[[480,840]]) for h in range(1,k+1)]


def chain():
    x=case([order('A',[step('拆',30,{'钳工':2}),step('装',30,start=2,end=3)]),
            order('B',[step('验',30)],requires=[dict(order='A',node=3,at=1)])],
           workers(4),window=240)
    rs=[row('A','拆',480,['W1','W2']),row('A','装',510,['W2']),row('B','验',540,['W4'])]
    return x,dict(rows=rs,briefings=[])


def independent(gap=30):
    d=case([order('A',[step('拆',30)]),order('B',[step('装',30)])],workers(2),window=120)
    raw=dict(rows=[row('A','拆',480,['W1']),row('B','装',510+gap,['W2'])],briefings=[])
    return d,raw


class Improving(unittest.TestCase):
    def test_multiworker_push(self):
        d,s=chain()
        e.audit(d,s['rows'],[])
        pool=Neighborhood(d,s,0,{'P1':630})
        forward={}
        self.assertTrue(pool.push(0,540,forward,6))
        self.assertEqual(forward,{0:540,1:570,2:600})
        self.assertFalse(pool.push(0,570,{},6))
        self.assertFalse(pool.push(2,510,{},6))

    def test_limits(self):
        d,s=chain()
        result=run(d,dict(source=s,original=s))
        for z in result['options']:
            self.assertEqual(z['m']['work'],120)
            self.assertEqual(z['m']['resume'],{'P1':570})
            self.assertGreaterEqual(z['m']['people'],2)
            self.assertEqual(len(z['rows'][0]['crew']['钳工']),2)

    def test_rollback(self):
        d,s=independent(0)
        p=Neighborhood(d,s,0,{'P1':540})
        before=deepcopy((p.start,p.taken,p.occupy,p.names,p.cost,p.loan,p.kept))
        self.assertEqual(p.iterate(depth=6,attempts=5),0)
        self.assertEqual(before,(p.start,p.taken,p.occupy,p.names,p.cost,p.loan,p.kept))
        self.assertFalse(p.checkpoints)

    def test_release(self):
        d,s=independent()
        original=deepcopy((d,s))
        result=run(d,dict(source=s,original=s,seed=9))
        self.assertEqual(original,(d,s))
        for z in result['options']:
            self.assertEqual(z['m']['people'],1)
            self.assertEqual(z['m']['travel'],15)
            self.assertEqual(len(z['removed'])-len(z['added']),1)
            self.assertEqual(z['m']['loans'],0)
        self.assertEqual([x['id'] for x in result['options']],['I1','I2','I3','I4'])

    def test_validity(self):
        d,s=independent()
        d['workers'][0]['validity']={'钳工':[[480,510]]}
        d['workers'][1]['validity']={'钳工':[[540,570]]}
        self.assertTrue(all(t['m']['people']==2 for t in run(d,dict(source=s,original=s))['options']))

    def test_cap(self):
        d,s=independent()
        d['workers'][1]['company']='二部'
        d['plans'][0]['orders'][1]['company']='二部'
        self.assertTrue(all(t['m']['people']==2 for t in run(d,dict(source=s,original=s))['options']))
        with self.assertRaises(ValueError):run(d,dict(source=s,original=s,cap=1))

    def test_invalid_seed(self):
        d,s=independent()
        late=deepcopy(s)
        late['rows'][1].update(begin=570,finish=600)
        with self.assertRaises(ValueError):run(d,dict(source=late,original=s))
        with self.assertRaises(ValueError):run(d,dict(source=s,original=s,seed=False))

    def test_recheck(self):
        d,s=independent()
        x=run(d,dict(source=s,original=s))['options'][-1]
        m=e.audit(d,s['rows'],[])[0]
        validate(d,s,m,x)
        for k,val in [('added',['ghost']),('shifted',999),('cap',-1)]:
            with self.assertRaises(ValueError):validate(d,s,m,dict(x,**{k:val}))
        x['m']['people']=0
        with self.assertRaises(ValueError):validate(d,s,m,x)
