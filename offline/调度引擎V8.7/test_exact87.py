"""Q23b and Q50: independently enumerated cases, invalid inputs and conservative status flags."""
import unittest
from itertools import product
import exact87 as ex
import samples86 as s


class Exact87(unittest.TestCase):
    def test_priorities(self):
        d=ex.conflict()
        before=ex.v.stamp(d)
        os=d['plans'][0]['orders']
        # Exhaustively enumerate every subset. Single eligible worker on one machine, no travel,
        # so aggregate duration <= 240 and retaining first two steps suffice.
        candidates=[]
        for bits in product([0,1],repeat=len(os)):
            if bits[:2]!=(1,1):continue
            if sum(x*o['steps'][0]['minutes'] for x,o in zip(bits,os))>240:continue
            candidates.append([sum(f for o,f in zip(os,bits) if o['priority']==tier) for tier in ['P0','P1','P2']])
        r=ex.run(d)
        self.assertEqual(r['status'],'optimal_on_grid')
        self.assertEqual(r['witness']['m']['levels'],max(candidates))
        self.assertGreater(max(map(sum,candidates)),sum(max(candidates)))
        self.assertTrue(all(i['bound']==i['value'] and i['proven'] for i in r['stages']))
        self.assertEqual(before,ex.v.stamp(d))

    def test_staff(self):
        d=ex.example()
        r=ex.run(d,{'fixed':True})
        self.assertEqual(r['witness']['m']['people'],2)
        self.assertEqual(r['stages'][0]['goal'],'people')
        # Eight jobs of 60 minutes require two workers over 240 minutes.
        self.assertEqual(r['witness']['m']['work'],480)
        d['workers']=d['workers'][:1]
        self.assertEqual(ex.run(d,dict(fixed=True))['status'],'infeasible_on_grid')

    def test_unknown(self):
        self.assertIsNone(ex.run(ex.example(),dict(seconds=0))['witness'])
        self.assertEqual(ex.run(ex.example(),dict(seconds=0))['status'],'unknown')
        d=ex.example()
        d['plans'][0]['orders'][0]['briefing']=30
        with self.assertRaises(ValueError):ex.run(d)
        with self.assertRaises(ValueError):ex.run(ex.example(),dict(max_literals=2))

    def test_loan(self):
        d=ex.example(2)
        for w in d['workers']:w['company']='二部'
        self.assertEqual(ex.run(d,dict(cap=0))['status'],'infeasible_on_grid')
        r=ex.run(d,dict(cap=1))
        self.assertEqual(r['witness']['m']['loans'],1)

    def test_bound(self):
        d=ex.example()
        x=ex.run(d,dict(fixed=True))['witness']
        z=ex.run(d,dict(action='bound',roster=x))
        self.assertEqual(z['lower'],z['upper'])
        self.assertTrue(ex._verify(d,x,z))
        z['certificate']['energy_lower']+=1
        self.assertFalse(ex._verify(d,x,z))
        x['rows'].pop()
        with self.assertRaises(ValueError):ex.bound(d,x)

    def test_travel_rejected(self):
        d=ex.example(2)
        d['workers']=d['workers'][:1]
        d['plans'][0].update(window=120)
        d['plans'][0]['orders'][0]['equipment']='其他设备'
        r=ex.run(d,dict(fixed=True))
        self.assertGreater(r['excluded'],0)
        self.assertEqual(r['status'],'infeasible_on_grid')

    def test_multitrade(self):
        d=ex.example(1)
        d['workers']=d['workers'][:2]
        d['workers'][0]['trades'].update({'电工':3})
        d['plans'][0]['orders'][0]['steps']=[s.step('双岗',60,{'钳工':1,'电工':1},grades={'电工':[3,1]})]
        self.assertEqual(ex.run(d)['witness']['m']['people'],2)
        d['workers'].pop()
        self.assertEqual(ex.run(d)['status'],'infeasible_on_grid')
