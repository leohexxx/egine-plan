"""End-to-end checks against sealed schedules and the independent T04 checker."""
import gzip
import json
from copy import deepcopy
import unittest

import engine_live as engine
import validate_live as review


def arc(a, i, b, j):
    return {'from': f'O{a:04}', 'end': f's{i}', 'to': f'O{b:04}', 'start': f's{j}'}


def times(rows):
    return {(r['order'], r['step']): (r['begin'], r['finish']) for r in rows}


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.edges = review.expand(review.base_links())
        cls.cross = cls.edges + [arc(4, 3, 1, 2)]
        cls.old = json.loads(gzip.decompress(review.HISTORY.read_bytes()))['primary']['rows']
        path = engine.DATA / '诊断.json.gz'
        before = json.loads(gzip.decompress(path.read_bytes()))['choices']['primary']['release']
        cls.fixed = before['fixed']['result']['rows']
        cls.small = before['retimed']['result']['rows']

    def checked(self, rows, edges, goal='stable'):
        original = deepcopy((rows, edges))
        result = engine.solve(rows, edges, goal=goal)
        self.assertEqual(original, (rows, edges))
        self.assertEqual(result['status'], 'feasible', result['message'])
        checked = review.check(result['rows'], edges)
        self.assertEqual((checked['orders'], checked['steps'], checked['minutes']),
                         (359, 1795, 132300))
        self.assertEqual((result['people'], result['resume']),
                         (checked['people'], checked['finish']))
        return result

    def test_original_witnesses(self):
        for rows, people in [(self.old, 689), (self.fixed, 622), (self.small, 318)]:
            with self.subTest(people=people):
                result = self.checked(rows, self.edges)
                self.assertEqual(result['rows'], rows)
                self.assertEqual(result['people'], people)

    def test_repair_three_full_witnesses(self):
        for rows in (self.old, self.fixed, self.small):
            with self.subTest(first_row=rows[0]):
                t = times(rows)
                self.assertGreater(t['O0004', 's3'][1], t['O0001', 's2'][0])
                result = self.checked(rows, self.cross)
                t = times(result['rows'])
                self.assertLessEqual(t['O0004', 's3'][1], t['O0001', 's2'][0])
                self.assertEqual(result['moved'], 1)
                self.assertLess(result['crew_changes'], 10)

    def test_removed_local_arc_is_not_recreated(self):
        replacement = [x for x in self.edges if x != arc(4, 1, 4, 3)] + [arc(4, 3, 4, 1)]
        result = self.checked(self.old, replacement)
        t = times(result['rows'])
        self.assertLessEqual(t['O0004', 's3'][1], t['O0004', 's1'][0])
        self.assertEqual(self.checked(result['rows'], replacement)['moved'], 0)

    def test_removed_cross_order_arc_can_reverse(self):
        replacement = [x for x in self.edges if x != arc(286, 1, 45, 1)] + [arc(45, 1, 286, 1)]
        result = self.checked(self.old, replacement)
        t = times(result['rows'])
        self.assertLessEqual(t['O0045', 's1'][1], t['O0286', 's1'][0])

    def test_people_revalidates_historical_seed(self):
        result = self.checked(self.old, self.cross, 'people')
        self.assertLess(result['people'], 622)
        self.assertNotEqual(times(result['rows']), times(self.small))

    def test_time_remains_within_stop(self):
        result = self.checked(self.small, self.cross, 'time')
        self.assertLessEqual(result['resume'], 480)

    def test_shorter_stop_requires_actual_schedule(self):
        # Synthetic stress case only. Release the last local dependency for
        # orders with a mutex, but keep all mutex constraints themselves.
        paired = {o for pair in review.DATA['mutex'] for o in pair}
        edited = [x for x in self.edges if not (
            x['from'] == x['to'] and x['from'] in paired and x['end'] == 's4' and x['start'] == 's5')]
        result = self.checked(self.old, edited, 'time')
        self.assertLess(result['resume'], 480)
        self.assertGreater(result['moved'], 0)

    def test_failures_never_return_partial_results(self):
        cases = [
            ([arc(17, 1, 1, 1)], '未排入'),
            ([arc(1, 4, 1, 2)], '循环依赖'),
            ([arc(3, 5, 1, 1), arc(1, 5, 4, 1)], '超出检修窗口'),
        ]
        for edits, clue in cases:
            with self.subTest(edits=edits):
                result = engine.solve(self.old, self.edges + edits)
                self.assertEqual(result['status'], 'infeasible')
                self.assertIn(clue, result['message'])
                self.assertEqual(result['rows'], [])

    def test_unverified_is_not_infeasible(self):
        for result in (engine.solve(self.old, self.cross, seconds=.0001),
                       engine.solve(self.old[1:], self.edges),
                       engine.solve(self.old, self.edges, goal='unsupported')):
            self.assertEqual(result['status'], 'unknown')
            self.assertEqual(result['rows'], [])


if __name__ == '__main__':
    unittest.main()
