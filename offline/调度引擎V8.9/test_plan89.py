import unittest
from copy import deepcopy
from plan89 import calculate
from test_upper88 import sample
from prices89 import DEFAULT


class Entry(unittest.TestCase):
    def test_selection_is_a_roster(self):
        d,w=sample()
        before=deepcopy((d,w))
        x=calculate(d,w,[],DEFAULT,iterations=2)
        self.assertEqual(x['previous'],'S27')
        self.assertEqual(x['comparison']['recommended'],'NEW1')
        self.assertEqual(x['comparison']['results'][0]['people'],1)
        self.assertEqual((d,w),before)
        y=calculate(d,w,[('trial','回放',x['selected'])],DEFAULT)
        self.assertEqual(y['comparison']['recommended'],'trial')

    def test_no_quote(self):
        d,w=sample()
        a=calculate(d,w,[],None)
        self.assertIsNone(a['selected'])
        self.assertNotIn('results',a['comparison'])
        with self.assertRaises(ValueError):calculate(d,w,[],None,iterations=1)

    def test_reject_extra_transfer(self):
        d,w=sample()
        a=calculate(d,w,[],dict(DEFAULT,person=2000),'双限',1)
        self.assertEqual(len(a['rows']),2)
        self.assertEqual(a['comparison']['recommended'],'S27')

    def test_pricing_changes_assignment(self):
        d,w=sample()
        a=calculate(d,w,[],dict(DEFAULT,person=1),iterations=1)
        self.assertEqual(a['comparison']['recommended'],'S27')
        b=calculate(d,w,[],dict(DEFAULT,person=10),iterations=1)
        self.assertEqual(b['comparison']['recommended'],'NEW1')
