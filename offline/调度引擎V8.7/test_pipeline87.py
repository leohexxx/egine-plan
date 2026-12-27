"""贯通验收。用同一批四机组的窗口、派工、实绩贯穿各阶段。"""
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from plan87 import execute,example,live87,memory87,v,HOME,windows87,engine86
from samples86 import case,worker,order,step


class Joined(unittest.TestCase):
    def test_lifecycle(self):
        pack=v.read(HOME/'evidence/移窗/输入.json')
        source=v.read(HOME/'evidence/移窗/联合排程.json')
        self.assertEqual(source['source'],v.stamp(pack['case']))
        for trial in source['options']:
            file=v.read(HOME/'evidence/移窗'/(trial['id']+'.json'))
            self.assertEqual(file['case'],windows87.changed(pack['case'],trial['changes']))
            chart=execute('curves',file)
            self.assertEqual(chart['m'],trial['m'])
            self.assertEqual(chart['tradePeak'],{'焊工':1,'钳工':3})
            self.assertEqual(chart['peaks']['occupied'],4)
            self.assertEqual(chart['totals']['wait'],150)
        with tempfile.TemporaryDirectory() as td,patch.object(memory87,'ROOT',Path(td)):
            data=example('memory')
            d=data['case']
            cold=execute('memory',data)
            warm=execute('memory',data)
            self.assertEqual(cold['status'],'feasible')
            self.assertEqual(warm['memory']['reused'],16)
            x=warm['options'][0]
            self.assertEqual(cold['options'][0]['rows'],x['rows'])
            d.update(stage='executing',now=540,published_rows=x['rows'],published_briefings=x['briefings'],
                     actual_rows=live87.prefix(x['rows'],540))
            self.assertEqual(execute('memory',data)['status'],'review')
            with self.assertRaises(ValueError):execute('windows',data)
            frozen=v.stamp(d)
            result=execute('live',dict(case=d,request=dict(snapshot_confirmed=True)))
            self.assertEqual(result['status'],'proposal')
            self.assertEqual(frozen,v.stamp(d))
            self.assertEqual(result['finish_delta'],dict.fromkeys(['J1','J2','J3','J4'],0))
            self.assertEqual(live87.stamp(d['actual_rows']),live87.stamp(live87.prefix(result['rows'],540)))

    def test_priority_dependency(self):
        # A P2 prerequisite cannot be deferred to avoid a move.
        a,b=order('A',[step('a',60)]),order('B',[step('b',60)])
        b['priority']='P2'
        a['requires']=[dict(order='B',node=2,at=1)]
        d=case([a,b],[worker('W1',[[420,1320]])],window=60,max_extend=120)
        d['plans'][0].update(max_extend=120,offset_range=[0,0])
        r=windows87.run(d)
        self.assertEqual(r['required'],['A','B'])
        self.assertEqual(r['options'][0]['m']['postponed'],[])
        self.assertEqual(r['options'][0]['extended'],90)
        self.assertEqual(b['priority'],'P2')

    def test_bridge(self):
        for engine in ('solve','exact','curves','live'):
            r=execute(engine,example(engine))
            self.assertIn(r.get('status','profile'),('feasible','optimal_on_grid','proposal','profile'))
