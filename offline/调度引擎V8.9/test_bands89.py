"""Exercise positive, incomplete and adversarial cases independently of the large archives."""
from copy import deepcopy
import unittest
from bridge89 import e,v
import bands89 as bands
from samples86 import case,order,worker,step


def tiny():
    d=case([order(k,[step('装配',30)]) for k in 'ABCD'],
           [worker('W1',[[480,570]],overtime=[[570,900]])]+[worker(f'W{i}',[[480,900]]) for i in range(2,5)],window=240)
    jobs=[dict(order=k,step='装配',begin=480+60*i,finish=510+60*i,crew={'钳工':[f'W{i+1}']})
          for i,k in enumerate('ABCD')]
    src=dict(rows=jobs,briefings=[])
    seed=dict(rows=[dict(z,crew={'钳工':['W1']}) for z in jobs],briefings=[])
    return d,dict(source=src,seed=seed,bands=9)


class Bands(unittest.TestCase):
    def test_equal_steps(self):
        self.assertEqual(bands.targets(2,2,4),[2])
        self.assertEqual(bands.targets(5,11,4),[5,7,9,11])
        self.assertEqual(bands.targets(5,8,9),[5,6,7,8])
        with self.assertRaises(ValueError):bands.targets(7,6,9)
        with self.assertRaises(ValueError):bands.targets(5,9,1)

    def test_coverage(self):
        d,q=tiny()
        before=deepcopy((d,q))
        out=bands.run(d,q)
        self.assertEqual(before,(d,q))
        self.assertEqual(out['status'],'feasible')
        self.assertEqual(out['targets'],[1,2,3,4])
        self.assertEqual(len(out['options']),8)
        for x in out['options']:
            m=bands.check_plan(d,q['source'],out['original'],q['seed'],x,0)
            self.assertEqual(m['resume'],out['original']['resume'])
            self.assertEqual(m['people'],x['target'])
            self.assertEqual(m['work'],120)
        self.assertEqual(out['options'][-1]['m']['overtime'],0)
        self.assertEqual(out['options'][-1]['m']['travel'],0)

    def test_incomplete(self):
        d,q=tiny()
        for w in d['workers'][1:]:w['company']='二部'
        out=bands.run(d,q)
        self.assertEqual(out['status'],'partial')
        self.assertEqual([x['target'] for x in out['options']],[1,1])

    def test_overtime_sensitivity(self):
        d,q=tiny()
        for p in d['plans']:
            for o in p['orders']:o['equipment']='同一设备'
        # All trips now cost nothing. The only strictly improving one-person swap
        # replaces the worker whose regular shift ends early.
        a=bands.run(d,q)
        b=bands.run(d,dict(q,weights=dict(overtime=0,travel=0,borrow=0,borrow_hour=0)))
        self.assertEqual(a['options'][4]['m']['overtime'],0)
        self.assertEqual(b['options'][4]['m']['overtime'],60)
        self.assertEqual(a['options'][4]['m']['people'],b['options'][4]['m']['people'])

    def test_reject_bad_parameters(self):
        d,q=tiny()
        for extra in [dict(bands=True),dict(weights={'travel':-1}),dict(weights={'borrow':float('nan')}),
                      dict(weights={'travel':True}),dict(weights={'price':1}),dict(cap=1),dict(confirm=True)]:
            with self.assertRaises(ValueError):bands.run(d,dict(q,**extra))

    def test_tamper(self):
        d,q=tiny()
        r=bands.run(d,q)
        x=r['options'][-1]
        x['m']['people']+=1
        with self.assertRaises(ValueError):bands.check_plan(d,q['source'],r['original'],q['seed'],x,0)

    def test_shifted_seed(self):
        d,q=tiny()
        q['seed']['rows'][-1].update(begin=690,finish=720)
        with self.assertRaises(ValueError):bands.run(d,q)

    def test_original_less_people(self):
        d,q=tiny()
        q['source'],q['seed']=q['seed'],q['source']
        with self.assertRaises(ValueError):bands.run(d,q)
