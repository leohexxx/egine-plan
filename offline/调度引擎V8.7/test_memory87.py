"""Q99 regression and counterfactual evidence. All SQLite writes use a fresh private directory."""
from copy import deepcopy
from contextlib import closing
import csv,json,os,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
import memory87 as mem
import samples86 as s
from bridge87 import HOME,v,engine86

E=HOME/'evidence/记忆'
RECORDS=[]


def fixture():
    return s.case([s.order(x,[s.step(duration=60)]) for x in 'ABC'],
                  [s.worker(w,[[480,1200]]) for w in ('W1','W2','W3','W4')])


def best(z):
    return z['options'][0]


class Memory87(unittest.TestCase):
    def setUp(self):
        cache=tempfile.TemporaryDirectory()
        prior=mem.ROOT
        self.addCleanup(cache.cleanup)
        self.addCleanup(setattr,mem,'ROOT',prior)
        mem.ROOT=Path(cache.name)

    def trial(self,d,comment,**kw):
        before=deepcopy(d)
        z=mem.run(d,kw)
        self.assertEqual(before,d)
        if z['status']=='feasible':
            r=best(z)
            check=engine86.audit(d,r['rows'],r['briefings'],kw.get('cap'),kw.get('edges',[]))[0]
            self.assertEqual(check,r['m'])
        info=z['memory']
        RECORDS.append([self._testMethodName,comment,z['status'],info['route'],info['reused'],
                        z['first'],z['elapsed'],' / '.join(info['rejections'])])
        return z

    def test_persistence(self):
        """Close the connection and load the same witness in another Python process."""
        d=fixture()
        z=self.trial(d,'首算写库')
        code="""from pathlib import Path
import memory87 as m
from test_memory87 import fixture
import sys
m.ROOT=Path(sys.argv[1])
r=m.run(fixture(),{'learn':False})
assert r['memory']['route']=='精确复用'
print(m.v.stamp(r['options'][0]['rows']))"""
        other=subprocess.run([sys.executable,'-B','-X','utf8','-c',code,str(mem.ROOT)],
                             cwd=HOME,capture_output=True,encoding='utf8',timeout=45)
        self.assertEqual(other.returncode,0,other.stderr)
        self.assertEqual(other.stdout.strip(),v.stamp(best(z)['rows']))
        found=self.trial(d,'跨进程读取并核验')
        self.assertEqual(found['memory']['route'],'精确复用')
        self.assertEqual(best(found)['m'],best(z)['m'])

    def test_isolation(self):
        d=fixture()
        self.trial(d,'禁写',learn=False)
        self.assertEqual(list(mem.ROOT.iterdir()),[])
        self.trial(d,'独立名册',namespace='A')
        self.assertEqual(self.trial(d,'隔离缓存',namespace='B')['memory']['route'],'重算')
        self.assertEqual(self.trial(d,'禁读',namespace='A',use_memory=False)['memory']['route'],'重算')
        for args in ({'namespace':'../private'},{'seconds':0},{'cap':-1},{'learn':'true'},{'key':9}):
            with self.assertRaises(ValueError):
                mem.run(d,args)

    def test_altered_order(self):
        d=fixture()
        original=self.trial(d,'三单基准')
        d['plans'][0]['orders'][1]['steps'][0]['minutes']=90
        z=self.trial(d,'单B增加半小时')
        self.assertEqual((z['memory']['route'],z['memory']['reused']),('局部修复',2))
        self.assertEqual(z['memory']['changed'],['B'])
        for row in best(original)['rows']:
            if row['order']!='B':
                self.assertIn(row,best(z)['rows'])
        self.assertEqual(best(z)['m']['work'],210)
        d['plans'][0]['orders'].append(s.order('D',[s.step(duration=90)]))
        q=self.trial(d,'新增一单')
        self.assertEqual((q['memory']['route'],q['memory']['reused']),('局部修复',3))

    def test_staff_shift(self):
        d=fixture()
        z=self.trial(d,'原人员')
        w=best(z)['rows'][0]['crew']['钳工'][0]
        next(x for x in d['workers'] if x['id']==w)['unavailable']=[[480,1200]]
        q=self.trial(d,'原人临时不可用')
        self.assertNotIn(w,{x for r in best(q)['rows'] for x in r['crew']['钳工']})
        self.assertEqual((q['memory']['route'],q['memory']['reused']),('局部修复',2))

    def test_shift_plan(self):
        d=fixture()
        self.trial(d,'原计划原单号')
        p=d['plans'][0]
        p['begin']+=60
        p['plan']='新计划'
        for o in p['orders']:
            o['id']='下一次-'+o['id']
        q=self.trial(d,'计划和委托号变化，窗口晚一小时')
        self.assertEqual(q['memory']['route'],'整表重验')
        for row in best(q)['rows']:
            self.assertTrue(row['order'].startswith('下一次-'))
            self.assertEqual(row['begin'],540)

    def test_qualification(self):
        d=s.relief()
        self.trial(d,'接替基准')
        self.assertFalse(self.trial(d,'上限改为零',cap=0)['options'])
        d['workers'][2]['validity']={'钳工':[[0,900]]}
        self.assertFalse(self.trial(d,'接班时证书将过期')['options'])
        d['workers'][2].pop('validity')
        d['workers'][2]['dispatchable']=False
        self.assertFalse(self.trial(d,'接班人员停用')['options'])

    def test_edge_and_history(self):
        d=fixture()
        self.trial(d,'原并行班表')
        edge={'from':'A','end':'主作业','to':'B','start':'主作业'}
        z=self.trial(d,'新增A到B搭接',edges=[edge])
        by={r['order']:r for r in best(z)['rows']}
        self.assertLessEqual(by['A']['finish'],by['B']['begin'])
        self.assertTrue(z['memory']['rejections'])

    def test_protected(self):
        d=fixture()
        self.trial(d,'历史班表')
        for prop in ({'stage':'issued'},{'stage':'executing'},{'actual_rows':[{}]},{'published_rows':[{}]}):
            ans=self.trial(dict(d,**prop),'保护 '+str(prop))
            self.assertEqual((ans['status'],ans['options']),('review',[]))
        d['plans'][0]['orders'][1]['steps'][0]['lock_time']=True
        self.assertEqual(self.trial(d,'工序锁定')['status'],'review')

    def test_modified_cache(self):
        d=fixture()
        self.trial(d,'生成缓存')
        path=next(mem.ROOT.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as connection,connection:
            body=json.loads(connection.execute('SELECT body FROM schedules').fetchone()[0])
            body['row']['rows'][0]['crew']['钳工']=['不存在']
            connection.execute('UPDATE schedules SET body=?,stamp=?',(json.dumps(body),v.stamp(body)))
        z=self.trial(d,'重做摘要仍不能绕过派工复核',learn=False)
        self.assertEqual(z['memory']['route'],'重算')
        self.assertTrue(z['memory']['rejections'])
        fixed=self.trial(d,'伪造派工被拒后替换失效同键记录')
        self.assertEqual(fixed['memory']['storage'],'替换失效记录')
        self.assertEqual(fixed['memory']['route'],'重算')
        self.assertEqual(self.trial(d,'修复后命中')['memory']['route'],'精确复用')
        with closing(sqlite3.connect(path)) as connection,connection:
            connection.execute('UPDATE schedules SET body=?',('bad',))
        z=self.trial(d,'摘要或JSON损坏')
        self.assertIn('缓存记录损坏',z['memory']['rejections'])

    def test_metadata_repair(self):
        d=fixture()
        initial=self.trial(d,'元数据基线')
        path=next(mem.ROOT.glob('*.sqlite3'))
        for col in ('缺少来源','来源错误','伪造质量'):
            with closing(sqlite3.connect(path)) as conn,conn:
                body=json.loads(conn.execute('SELECT body FROM schedules').fetchone()[0])
                if col=='缺少来源':
                    body.pop('source')
                elif col=='来源错误':
                    body['source']='0'*64
                else:
                    body['quality']['people']=0
                conn.execute('UPDATE schedules SET body=?,stamp=?',(json.dumps(body),v.stamp(body)))
            z=self.trial(d,col)
            self.assertTrue(z['memory']['rejections'])
            self.assertEqual(z['memory']['storage'],'替换失效记录')
            self.assertEqual(z['memory']['route'],'精确复用' if col=='伪造质量' else '重算')
            self.assertEqual(best(initial)['m'],best(z)['m'])
            loaded=self.trial(d,col+'修复后')
            self.assertEqual(loaded['memory']['route'],'精确复用')
            self.assertFalse(loaded['memory']['rejections'])

    def test_concurrent_repair(self):
        self.trial(fixture(),'修复期间有更新的有效方案')
        path=next(mem.ROOT.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as conn,conn:
            payload,stamp,saved=conn.execute('SELECT body,stamp,saved FROM schedules').fetchone()
            conn.execute('UPDATE schedules SET saved=saved+1')
        item=json.loads(payload)
        item['quality']['stop']+=60
        self.assertEqual(mem._save('local',item,rejected=(stamp,saved)),'保留已有优解')
        z=self.trial(fixture(),'过时的修复请求不能覆盖新版本')
        self.assertEqual(z['memory']['route'],'精确复用')
        self.assertFalse(z['memory']['rejections'])

    def test_previous_work(self):
        for limit in ('max_work','rolling','overlap'):
            d=s.case([s.order('A',[s.step(duration=60)])],
                     [s.worker(w,[[0,1440]]) for w in ('W1','W2')],window=60)
            if limit!='overlap':
                d['rules'][limit]=480
            base=self.trial(d,'已有工作前基线 '+limit,namespace=limit)
            original=best(base)['rows'][0]['crew']['钳工'][0]
            # Prior 420 min work + 60 min transfer + 60 min job = 540, over selected cap.
            a,b=(480,540) if limit=='overlap' else (0,420)
            d['events']=[dict(worker=original,order='日修',kind='work',plant='其他厂',unit='其他机组',
                              equipment='设备X',begin=a,finish=b,locked=True)]
            result=self.trial(d,'纳入既有日修和转场 '+limit,namespace=limit)
            token={'max_work':'MAX_WORK','rolling':'ROLLING_24','overlap':'OVERLAP'}[limit]
            self.assertIn(token,str(result['memory']['rejections']))
            self.assertNotIn(original,best(result)['rows'][0]['crew']['钳工'])

    def test_two_plants(self):
        d=s.case([s.order('A',[s.step(duration=60)])],
                 [s.worker(w,[[0,1440]]) for w in ('W1','W2')],window=60)
        d['plans'].append(dict(d['plans'][0],plan='P2',plant='冷轧',unit='U2',orders=[s.order('B',[s.step(duration=60)])]))
        self.trial(d,'两机组同时施工')
        path=next(mem.ROOT.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as conn,conn:
            item=json.loads(conn.execute('SELECT body FROM schedules').fetchone()[0])
            rows=item['row']['rows']
            rows[1]['crew']=deepcopy(rows[0]['crew'])
            conn.execute('UPDATE schedules SET body=?,stamp=?',(json.dumps(item),v.stamp(item)))
        z=self.trial(d,'拒绝伪造的一人两机组同时施工')
        self.assertIn('OVERLAP',str(z['memory']['rejections']))
        self.assertEqual(z['memory']['storage'],'替换失效记录')
        self.assertEqual(best(z)['m']['people'],2)

    def test_refine(self):
        d=s.annual(2)
        self.trial(d,'跨日换班基准')
        x=self.trial(d,'命中后继续求优',refine=True)
        self.assertIn('search_options',x['memory'])
        self.assertEqual(best(x)['m']['changes'],5)
        self.assertEqual(best(x)['m']['handover'],150)


if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Memory87)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if result.wasSuccessful():
        E.mkdir(exist_ok=True,parents=True)
        with (E/'记忆专项.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f,lineterminator='\n')
            w.writerow(['测试','情形','预期对应状态','路径','保留委托','首解秒','总秒','历史拒绝明细'])
            w.writerows(RECORDS)
        print('用例及分支通过',len(RECORDS))
    else:
        sys.exit(1)
