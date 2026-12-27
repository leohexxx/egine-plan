"""Fixed-time joint release. All probes use the original business verifier."""
from copy import deepcopy
import unittest

import base82
import adaptive
import joint_release82 as j
import scenarios82 as s
from bench import read,dataset


def example():
    d=s._fixture()
    d.pop('resources')
    d.pop('resource_mode')
    for w in d['workers']:
        w.update(trades={'钳工':2},main='钳工')
    p=d['plans'][0]
    for o in p['orders']:
        o.update(briefing=30,team='T',equipment='E')
        z=o['steps'][0]
        z.pop('resource_needs')
        z.update(minutes=60,crew={'钳工':1})
    rows=[dict(order=oid,step='1',crew={'钳工':['W'+oid]},begin=a,finish=a+60)
          for oid,a in [('A',510),('B',570)]]
    talks=[dict(plan='P1',team='T',begin=480,finish=510,workers=['WA','WB'])]
    return d,dict(rows=rows,briefings=talks)


class JointRelease(unittest.TestCase):
    def test_merge_with_briefing_and_unassigned(self):
        d,q=example()
        d['workers'].append(dict(d['workers'][0],id='W3'))
        before=deepcopy((d,q))
        result=j.analyze(d,q,seconds=2)
        fixed=result['fixed']
        self.assertEqual(fixed['original_unused'],1)
        self.assertEqual(fixed['retained'],1)
        self.assertEqual(fixed['release'],2)
        self.assertEqual(fixed['net_new'],1)
        self.assertTrue(fixed['proven'])
        self.assertEqual(fixed['result']['briefings'][0]['workers'],fixed['retained_ids'])
        self.assertEqual(result['resume'],fixed['result']['resume'])
        self.assertEqual(before,(d,q))
        reduced=j.analyze(d,q,allocated=['WA','WB'])
        self.assertEqual(reduced['fixed']['release'],1)
        with self.assertRaises(ValueError):
            j.analyze(d,q,allocated=['WA'])

    def test_ineligible_and_busy(self):
        d,q=example()
        d['workers'] += [dict(d['workers'][0],id='reserve',reserve=True),
                         dict(d['workers'][0],id='busy'),
                         dict(d['workers'][0],id='off',unavailable=[[480,960]])]
        d['events']=[dict(worker='busy',kind='busy',begin=480,finish=600)]
        d['plans'][0]['orders'][1]['equipment']='OTHER'
        x=j.analyze(d,q)
        self.assertEqual(x['fixed']['release'],0)
        self.assertEqual(x['outside_ids'],['busy','off','reserve'])
        self.assertGreater(x['fixed']['stats']['rejected'],0)

    def test_missing_hours_and_changed_baseline(self):
        for condition in ('rules','normal','hours_checked','swap','locks','invalid'):
            with self.subTest(condition=condition),self.assertRaises(ValueError):
                d,q=example()
                if condition=='rules':d.pop('rules')
                if condition=='normal':d['workers'][0].pop('normal')
                if condition=='hours_checked':q['hours_checked']=False
                if condition=='swap':q['selected']=['A','C']
                if condition=='locks':d['stage']='issued'
                if condition=='invalid':d['rules']['max_work']=45
                j.analyze(d,q)

    def test_sample_recheck(self):
        d=dataset('J30')
        q=read(base82.V81/'runs/v81/cold/J30/113.json.gz')['primary']
        r=j.analyze(d,q,seconds=1)
        fixed=r['fixed']
        new=fixed['result']
        self.assertEqual(new['resume'],q['resume'])
        self.assertEqual(new['selected'],q['selected'])
        self.assertEqual(len(j._attending(new)),fixed['retained'])
        self.assertEqual(fixed['release'],r['roster']-fixed['retained'])
        self.assertEqual(fixed['removed'],fixed['net_new'])
        self.assertEqual([(a['order'],a['step'],a['begin'],a['finish']) for a in q['rows']],
                         [(a['order'],a['step'],a['begin'],a['finish']) for a in new['rows']])
        self.assertEqual(adaptive.score(adaptive.context(d),new['rows'],new['briefings'])['rank'],
                         new['rank'])


if __name__=='__main__':unittest.main()
