"""V8.2 deliverable-level tests. These exercise the same paths opened by the user."""
import unittest, csv
from pathlib import Path
from tempfile import TemporaryDirectory
import base82,bench,export82,adaptive,efficiency82,scenarios82
from base82 import HOME,V8


class Export(unittest.TestCase):
    def test_movement_columns(self):
        d=bench.read(V8/'examples/两方案演示.json')
        r=bench.read(V8/'班表示例/两方案演示/result.json')
        doc=efficiency82.analyze(d,r,choices=['primary'])
        u=doc['choices']['primary']['utilization']
        u['totals'].update(work=300,briefing=30,prepare=14,transfer=60,wait=10,unassigned=66)
        html=export82.render(d,doc)
        self.assertIn(''.join('<th>'+v+'</th>' for v in '直接施工 交底 准备 转场 明确待命 未分配'.split()),html)
        self.assertIn(''.join('<td>'+str(v)+'</td>' for v in (300,30,14,60,10,66)),html)
        self.assertTrue(export82.safe('=cmd').startswith("'"))

    def test_simulation_columns(self):
        data=scenarios82._fixture(2)
        old=adaptive.solve(data,fixed=True,seconds=3,seed=113,keep_memory=False)
        options={'synthetic':True,'seconds':2,'resource_cases':{
            '组合':[dict(w,id=w['pool']+'-2') for w in data['resources']]}}
        doc=efficiency82.analyze(data,old,simulation=options,choices=['primary'])
        self.assertEqual(doc['status'],'ok',str(doc.get('reason')))
        with TemporaryDirectory() as root:
            path=Path(root)/'示例'
            export82.export(path,data,doc)
            with (path/'主方案/约束对照与人员曲线.csv').open(encoding='utf-8-sig') as f:
                rows=list(csv.DictReader(f))
            self.assertEqual(len(rows),6)
            self.assertEqual([r['节约分钟'] for r in rows if r['组别']=='资源'],['210']*3)
            self.assertIn('组合',(path/'人效诊断.html').read_text('utf8'))
            with self.assertRaises(FileExistsError):
                export82.export(path,data,doc)
