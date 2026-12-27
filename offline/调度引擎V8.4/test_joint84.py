"""Fresh three-path calculations and negative checks against V8.1/V7."""
from copy import deepcopy
import unittest

import joint84 as joint
from planner.dispatch import validate_dispatch


def row(r, order, step):
    return next(j for j in r['rows'] if (j['order'],j['step'])==(order,step))


class JointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = joint.sample()
        cls.worker = {w['id']:w for w in cls.data['workers']}
        cls.order = {o['id']:o for p in cls.data['plans'] for o in p['orders']}
        cls.runs = {name:joint.solve(cls.data,scope=name,seconds=6)
                    for name in ['unit','local','company']}

    def test_same_orders_windows_and_crews(self):
        self.assertEqual(self.data,joint.sample())
        self.assertEqual(len(self.data['events']),50)
        for name,r in self.runs.items():
            with self.subTest(name=name):
                self.assertEqual(r['status'],'feasible',r.get('last_stage'))
                self.assertEqual(len(r['rows']),500)
                self.assertEqual(set(self.order),set(r['selected']))
                self.assertEqual(r['deferred'],[])
                self.assertFalse(r['optimality_proven'])
                original = validate_dispatch(deepcopy(self.data),r['rows'],r['briefings'],
                                             'unit' if name=='unit' else 'company')
                self.assertTrue(original['ok'],original['errors'])
                self.assertFalse(original['timeline']['warnings'])
                totals = original['timeline']['totals']
                self.assertEqual((r['overtime'],r['transfer']),(totals['overtime'],totals['transfer']))
                borrowed,people = set(),set()
                for j in r['rows']:
                    for names in j['crew'].values():
                        people.update(names)
                        for i in names:
                            if self.worker[i]['company']!=self.order[j['order']]['company']:
                                borrowed.add(i)
                                if name=='local':
                                    self.assertEqual(j['step'],'施焊')
                                    self.assertGreaterEqual(self.worker[i]['trades']['焊工'],3)
                self.assertEqual(len(people),r['people'])
                self.assertEqual(sorted(borrowed),r['loan_ids'])
                if name=='unit':
                    self.assertFalse(borrowed)
                elif name=='local':
                    self.assertLessEqual(len(borrowed),2)
                else:
                    self.assertTrue(borrowed)
                total = 0
                for p in self.data['plans']:
                    ids = {o['id'] for o in p['orders']}
                    last = max(j['finish'] for j in r['rows'] if j['order'] in ids)
                    self.assertEqual(last+p['restart'],r['resume'][p['plan']])
                    self.assertLessEqual(last+p['restart'],p['begin']+p['window'])
                    total += last+p['restart']-p['begin']
                self.assertEqual(total,r['finish'])

    def test_rare_grade_and_shared_briefing(self):
        z = self.runs['unit']
        talk = next(b for b in z['briefings'] if b['plan']=='J1' and b['team']=='检修三部作业组')
        job = row(z,'酸轧-16','施焊')
        welder = job['crew']['焊工'][0]
        self.assertIn(welder,talk['workers'])
        self.assertEqual(self.worker[welder]['company'],'检修三部')
        self.assertGreaterEqual(self.worker[welder]['trades']['焊工'],3)
        self.assertGreaterEqual(talk['begin'],660)
        self.assertLessEqual(talk['finish'],job['begin'])

    def test_scope_cannot_be_relabeled(self):
        z = self.runs['company']
        with self.assertRaises(ValueError):
            joint.audit(joint.Schedule(self.data,'unit',[]),z['rows'],z['briefings'])
        with self.assertRaises(ValueError):
            joint.audit(joint.Schedule(self.data,'local',[]),z['rows'],z['briefings'])

    def test_history_must_be_rechecked(self):
        z = self.runs['unit']
        replay = joint.solve(self.data,scope='unit',history=z)
        self.assertEqual(replay['memory'],'replayed')
        self.assertEqual(replay['rows'],z['rows'])
        self.assertEqual(replay['briefings'],z['briefings'])
        bad = deepcopy(z)
        bad['rows'].pop()
        rejected = joint.solve(self.data,scope='unit',history=bad,seconds=.03)
        self.assertEqual(rejected['memory'],'rejected')
        self.assertNotIn('rows',rejected)

    def test_new_unavailability(self):
        z = self.runs['company']
        job = row(z,'精轧-03','拆卸')
        wid = job['crew']['钳工'][0]
        d = deepcopy(self.data)
        w = next(i for i in d['workers'] if i['id']==wid)
        w.setdefault('unavailable',[]).append([job['begin'],job['finish']])
        newer = joint.solve(d,scope='company',history=z,seconds=6)
        self.assertEqual(newer['memory'],'rejected')
        self.assertEqual(newer['status'],'feasible')
        self.assertNotEqual(newer['rows'],z['rows'])
        self.assertTrue(validate_dispatch(d,newer['rows'],newer['briefings'],'company')['ok'])

    def test_new_constraint_and_cycle(self):
        edge = {'from':'精轧-03','end':'拆卸','to':'酸轧-12','start':'试验'}
        z = joint.solve(self.data,'company',edges=[edge],seconds=6)
        self.assertEqual(z['status'],'feasible')
        self.assertLessEqual(row(z,'精轧-03','拆卸')['finish'],row(z,'酸轧-12','试验')['begin'])
        reverse = {'from':'酸轧-12','end':'试验','to':'精轧-03','start':'拆卸'}
        cycle = joint.solve(self.data,'company',edges=[edge,reverse])
        self.assertEqual(cycle['status'],'review')
        self.assertIn('循环',cycle['message'])
        self.assertNotIn('rows',cycle)

    def test_timeout_is_not_proof_of_infeasibility(self):
        z = joint.solve(self.data,'unit',seconds=.001)
        self.assertEqual(z['status'],'unknown')
        self.assertNotIn('rows',z)
        self.assertFalse(z['optimality_proven'])


if __name__ == '__main__':
    unittest.main()
