"""Independent tiny enumeration and counterexample checks for staffing certificates."""
from copy import deepcopy
import unittest
from tighter89 import run,fixed,conflict,prepare,channels,prove,e,v
from test_lower88 import pack,exhaustive


class Tighter(unittest.TestCase):
    def test_exhaustive_sanity(self):
        for n,b,w in [(2,0,60),(2,30,60),(3,30,90),(3,0,60)]:
            d=pack(n,w,b)
            exact,roster=exhaustive(d)
            source=v.stamp(d)
            r=run(d,roster,None,0)
            self.assertEqual(r['lower'],exact)
            self.assertEqual(v.stamp(d),source)
            self.assertLess(r['certificate']['prior'],r['certificate']['required'])

    def test_mobility(self):
        d=pack(2,60)
        d['workers'][1]['company']='二部'
        d['plans'][0]['orders'][1]['company']='二部'
        w=dict(rows=[dict(begin=480+30*k,finish=510+30*k,crew={'钳工':[str(k)]},order='A'+str(k),step='检修')
                     for k in [0,1]],briefings=[])
        self.assertEqual(run(d,w,None,0)['lower'],2)
        self.assertEqual(run(d,w,None,1)['lower'],1)
        w['rows'][1]['crew']={'钳工':['0']}
        with self.assertRaises(ValueError):run(d,w,None,0)
        self.assertEqual(run(d,w,None,1)['lower'],1)

    def test_sensitivity(self):
        d=pack(2,60,30)
        n,w=exhaustive(d)
        q=run(d,w,None,0)
        self.assertEqual(q,run(d,w,None,0,certificate=q['certificate']))
        for k in ('prior','required','lower','all_max','regular_max'):
            changed=deepcopy(q['certificate'])
            changed[k]+=1
            with self.assertRaises(ValueError):run(d,w,None,0,certificate=changed)

    def test_pinned_conflict(self):
        g=dict(start=[0,4],move=[[0,1],[1,0]],switch=15)
        a=(0,4,0,'甲')
        self.assertTrue(conflict(g,a,(1,7,1,'乙')))
        self.assertFalse(conflict(g,a,(1,7,0,'乙')))
        self.assertTrue(conflict(g,a,(0,5,0,'乙')))
        self.assertFalse(conflict(g,a,(0,5,0,'甲')))
        self.assertTrue(conflict(g,a,(0,4,1,'乙')))

    def test_witness(self):
        d=pack(2,60,30)
        _,w=exhaustive(d)
        a=fixed(d,w,None)
        self.assertEqual(a,fixed(d,w,None,witness=a['witness']))
        self.assertEqual(a['lower'],2)
        weights=deepcopy(a['witness'])
        weights[0][-1]+=1
        with self.assertRaises(ValueError):fixed(d,w,None,witness=weights)
        with self.assertRaises(ValueError):fixed(d,w,None,witness=a['witness']*2)

    def test_restrict(self):
        d=pack(2,60)
        _,w=exhaustive(d)
        with self.assertRaises(ValueError):run(d,w,None,-1)
        with self.assertRaises(ValueError):run(d,w,{'P1':500},0)
        d['plans'][0]['allow_split_briefing']=True
        with self.assertRaises(ValueError):fixed(d,w,None)
