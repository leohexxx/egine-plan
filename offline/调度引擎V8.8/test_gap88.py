from copy import deepcopy
import unittest
from plan88 import execute,sample
from gap88 import interval,check_candidate
from test_upper88 import sample as little
from bridge88 import e,v

class Interval(unittest.TestCase):
    def test_scope(self):
        r=interval(742,536,257)
        self.assertEqual((r['minimum_saved'],r['maximum_excess'],r['remaining']),(206,485,279))
        self.assertFalse(r['proven'])
        self.assertTrue(interval(8,5,5)['proven'])
        for z in [(0,0,0),(5,3,4),(3,5,2),(4,4,False)]:
            with self.assertRaises(ValueError):interval(*z)

    def test_small_match(self):
        d,w=little()
        x=execute('gap',dict(case=d,request=dict(source=w)))
        self.assertTrue(x['intervals']['fixed']['proven'])
        self.assertTrue(x['intervals']['reschedule']['proven'])
        self.assertEqual(x['intervals']['reschedule']['minimum_saved'],1)

    def test_corruption(self):
        d,w=little()
        r=execute('upper',dict(case=d,request=dict(source=w)))
        x=r['options'][0]
        for key,value in [('added',['X']),('shifted',10),('m',{})]:
            bad=deepcopy(x)
            bad[key]=value
            with self.assertRaises(ValueError):check_candidate(d,w,r['original'],bad,0)
        with self.assertRaises(ValueError):check_candidate(d,w,r['original'],x,0,True)

    def test_live_api(self):
        raw=sample('live',500,'保限')
        stamp=v.stamp(raw)
        y=execute('live',raw)
        self.assertEqual(y['status'],'proposal')
        self.assertEqual(y['daily_summary']['labor'],660)
        self.assertFalse(y['write_back'])
        self.assertEqual(stamp,v.stamp(raw))
