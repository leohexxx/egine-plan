"""Priority safety, conditional gaps and independent witnesses."""
from copy import deepcopy
import unittest
from priority88 import relax,run,assess,baseline,verify_cut,pressure,adjust,e,v,exact87
from samples86 import case,worker,order,step


def small():
    d=case([order(k,[step('T',30)]) for k in 'ABC'],[worker('W1',[[480,600]])],window=90)
    for o,tier in zip(d['plans'][0]['orders'],['P0','P1','P2']):o['priority']=tier
    rows=[dict(order=k,step='T',crew={'钳工':['W1']},begin=480+60*i,finish=510+60*i) for i,k in enumerate('AB')]
    return d,dict(rows=rows,briefings=[])


class Priority(unittest.TestCase):
    def test_really_optional(self):
        d,w=small()
        r=assess(d,w)
        self.assertEqual(r['bounds'],[1,1,1])
        self.assertEqual(r['levels'],[1,1,0])
        self.assertEqual(r['status'],'bounded')
        self.assertFalse(r['optimal_people_proven'])

    def test_conditional(self):
        d,w=small()
        w['rows'].pop()
        self.assertEqual(assess(d,w)['bounds'],[1,1,None])
        self.assertEqual(assess(d,w,seconds=0)['bounds'],[1,None,None])
        self.assertEqual(relax(d,0)['status'],'unknown')

    def test_missing_p0(self):
        d,w=small()
        w['rows'].pop(0)
        with self.assertRaises(ValueError):assess(d,w)

    def test_conflict(self):
        d=exact87.conflict()
        r=exact87.run(d)
        self.assertEqual(r['status'],'optimal_on_grid')
        certified=assess(d,r['witness'])
        self.assertEqual(certified['bounds'],[1,1,3])
        self.assertEqual(certified['status'],'counts_proven')
        self.assertEqual(len(certified['relaxation']['required']),2)

    def test_inadequate(self):
        d,_=small()
        d['workers'][0]['validity']={'钳工':[[0,420]]}
        self.assertEqual(relax(d)['status'],'capacity_conflict')

    def test_relaxation_is_not_dispatch(self):
        d,_=small()
        d['workers'][0]['unavailable']=[[480,600]]
        self.assertEqual(relax(d)['status'],'relaxed')
        self.assertNotEqual(run(d,{})['status'],'counts_proven')

    def test_proof_corruption(self):
        d,w=baseline(500)
        d,c=pressure(d,w)
        h=v.stamp(d)
        x=relax(d)
        trial=adjust(d,w,set(x['selected']))
        ans=assess(d,trial)
        self.assertEqual(v.stamp(d),h)
        self.assertEqual(ans['status'],'counts_proven')
        verify_cut(d,c,ans)
        c[0]['capacity']+=1
        with self.assertRaises(ValueError):verify_cut(d,c,ans)
        bad=deepcopy(trial)
        next(z for z in bad['rows'] if '联调验收员' in z['crew'])['crew'].pop('联调验收员')
        with self.assertRaises(ValueError):assess(d,bad)

    def test_request(self):
        d,w=small()
        with self.assertRaises(ValueError):run(d,{'roster':w,'release':True})
        with self.assertRaises(ValueError):relax(d,-1)
        self.assertEqual(run(d,{'roster':w})['status'],'bounded')
