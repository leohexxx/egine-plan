"""Integration checks. Run directly for fresh evidence from the named tests."""
from copy import deepcopy
from pathlib import Path
import csv,json,unittest
from samples86 import order,step,case,worker,annual,relief
from rescue86 import run,solve


def request(**kw):
    data=dict(begin=480,minutes=60,plant='热轧',unit='精轧',equipment='抢修位',crew={'钳工':1})
    data.update(kw)
    return data


def demo(extra=0):
    d=case([dict(order('A'),priority='P2'),dict(order('B'),priority='P2')],
           [worker('W1',[[420,1200]]),worker('W2',[[420,1200]])],window=120)
    for i in range(extra):d['workers'].append(worker('保'+str(i),[[420,1200]],reserve=True))
    return d,request(scanned={'A':True,'B':False})


class RescueTests(unittest.TestCase):
    def test_release(self):
        d,q=demo()
        q['solution']=solve(d,seconds=3)
        old=deepcopy((d,q))
        r=run(d,q)
        self.assertEqual((d,q),old)
        self.assertEqual(r['release'],['B'])
        self.assertTrue(r['management_required'] and r['read_only'])
        self.assertFalse(r['write_back'] or r['delay_measured'])
        self.assertEqual(run(d,dict(q,locked=['B']))['release'],['A'])
        self.assertEqual(run(d,dict(q,locked=['A','B']))['status'],'shortage')
        self.assertEqual(run(d,dict(q,scanned={}))['status'],'shortage')
        self.assertEqual(run(d,dict(q,kind='daily'))['status'],'shortage')
        self.assertEqual(sorted(c['tier'] for c in run(d,dict(q,crew={'钳工':2}))['selected']),[1,2])

    def test_shift_guard(self):
        d,q=demo()
        for o in d['plans'][0]['orders']:o['steps'][0]['split']=False
        self.assertEqual(run(d,dict(q,locked=['B']))['status'],'shortage')
        # Already worked minutes remain, even if a P2 assignment is released.
        d,q=demo()
        d['rules']['max_work']=120
        q.update(begin=555,now=540,locked=['B'])
        self.assertEqual(run(d,q)['status'],'shortage')
        q.update(minutes=45)
        self.assertEqual(run(d,q)['release'],['A'])

    def test_reserve(self):
        d,q=demo(2)
        d['workers'][-1]['dispatchable']=False
        self.assertEqual(run(d,q)['selected'][0]['worker'],'保0')
        self.assertEqual(run(d,dict(q,kind='daily'))['status'],'shortage')
        d['workers'].append(worker('额外',[[420,1200]]))
        picked=run(d,dict(q,crew={'钳工':2}))['selected']
        self.assertEqual([x['tier'] for x in picked],[0,0])
        self.assertEqual({x['reserve'] for x in picked},{False,True})
        self.assertEqual(run(d,dict(q,kind='daily'))['status'],'recommended')

    def test_predecessor(self):
        os=[dict(order(k,[step(duration=60)]),priority='P2') for k in 'ABC']
        os[2]['priority']='P0'
        for prev,o in zip('AB',os[1:]):o['requires']=[dict(at=1,node=2,order=prev)]
        d=case(os,[worker('W1',[[420,1200]])],window=240)
        r=run(d,request(scanned={'A':False,'B':False}))
        self.assertEqual(r['status'],'shortage')
        self.assertIn('必要前置',r['protected']['A'])
        self.assertIn('必要前置',r['protected']['B'])

    def test_extra_edge_and_p1(self):
        d,q=demo()
        d['plans'][0]['window']=360
        d['plans'][0]['orders'][0]['priority']='P1'
        d['workers']=d['workers'][:1]
        q['solution']=solve(d,seconds=3,edges=[{'from':'B','end':'主作业','to':'A','start':'主作业'}])
        r=run(d,q)
        self.assertEqual(r['status'],'shortage')
        self.assertIn('必要前置',r['protected']['B'])

    def test_cutoff(self):
        d=case([order('A')],[worker('W1',[[420,1200]])])
        r=run(d,request(begin=450,minutes=None))
        self.assertEqual(r['common_until'],465)
        self.assertEqual(r['selected'][0]['next_task']['depart'],465)
        self.assertEqual(run(d,request(begin=450,minutes=16))['status'],'shortage')
        self.assertEqual(run(d,request(begin=450,minutes=15))['status'],'recommended')

    def test_ticket_cert(self):
        d=case([order('A')],[worker('W1',[[420,1200]]),worker('W2',[[420,1200]],reserve=True)])
        ticket=dict(order('抢1',[step('修理',60,certificates={'钳工':['证A']})]),plant='热轧',unit='精轧')
        q=dict(begin=480,rescue_order=ticket)
        w=d['workers'][1]
        w['certificates']={'证A':[[0,539]]}
        self.assertFalse(run(d,q)['selected'])
        w['certificates']['证A'][0][1]=540
        self.assertEqual(run(d,q)['finish'],540)
        with self.assertRaises(ValueError):run(d,dict(q,minutes=30))
        r=run(d,request(minutes=None,certificates={'钳工':['证A']}))
        self.assertEqual(r['common_until'],540)

    def test_experience(self):
        d,q=demo(2)
        a,b=d['workers'][-2:]
        q['standard']='S'
        a.update(history=['S'],team='甲')
        b.update(team='乙',team_history={'S':1})
        self.assertEqual(run(d,q)['selected'][0]['worker'],'保0')
        a['history']=[]
        self.assertEqual(run(d,q)['selected'][0]['worker'],'保1')
        b['unavailable']=[[480,500]]
        self.assertEqual(run(d,q)['selected'][0]['worker'],'保0')
        q.update(crew={'钳工':3},grades={'钳工':[3,1]})
        self.assertEqual(run(d,q)['shortage'],{'钳工':1})

    def test_lock_and_roster(self):
        d,q=demo(1)
        d['events']=[dict(worker='保0',kind='work',step='查',order='日修',trade='钳工',locked=True,
                          plant='热轧',unit='精轧',equipment='设备',begin=480,finish=540)]
        r=run(d,q)
        self.assertEqual(r['release'],['B'])
        q['solution']=solve(d,seconds=2)
        q['solution']['options'][0]['rows'].pop()
        q['choice']=q['solution']['options'][0]['id']
        with self.assertRaises(ValueError):run(d,q)
        d['workers'][2]['normal']=[[510,900]]
        with self.assertRaises(ValueError):run(d,q)

    def test_annual_and_arrival(self):
        r=run(relief(),request(begin=690,minutes=30))
        self.assertFalse(r['selected'])
        d=annual()
        q=request(begin=930+1440*3,minutes=30)
        r=run(d,q)
        self.assertNotIn('W02',{c['worker'] for c in r['candidates']})
        self.assertTrue(r['management_required'])


evidence=[
('67','lock_and_roster,release','日修仅用常规空闲人员，锁定任务不可抽走。','不自动移动原日修。'),
('68','predecessor,release','抢修只读建议，保护必做，缺口提交管理人员。','未估算停机延长分钟。'),
('69','release','返回暂缓名单且不修改正式输入。','范围限抢修抽调建议。'),
('74','ticket_cert,cutoff','已有抢修单按指定工序和证书，未开单按人员需求。','由调用方提供工单，不对接开单系统。'),
('75','cutoff,ticket_cert','定长按整段检查，不定长显示截止、后续责任和回程。','截止以给定日历、任务和证书为准。'),
('76','release','班表只读、建议不预占。','不登记临时调动或补开委托。'),
('77','experience,ticket_cert','技能等级、资格、可用时段先行，再比个人和班组履历。','使用已提供履历，无位置追踪。'),
('78','experience','同等技能下个人记录优先，个人无记录时按班组补分。','沿用既有软权重，未用现场反馈校准。'),
('94','reserve','保驾和常规空闲同层，停用人不派，日修排除保驾。','需正确维护保驾例外。'),
('102','release,shift_guard','先无冲突人，再未扫码 P2，再可换人可停工的已扫码 P2。','缺扫码状态按受保护处理，实际开工由现场确认。'),
('103','predecessor,extra_edge_and_p1','仅 P2 可抽调，锁定、P1、P0 和受保护必要前置不抽调。','不擅自更改原项目。'),
('104','predecessor,extra_edge_and_p1','递归保护必做两层前置及新增搭接。','本表核抢修范围，施工先后由引擎复验。'),
('37','annual_and_arrival','接班到场时间不能再推荐去抢修，含跨日。','仅基于输入时轴。')]


if __name__=='__main__':
    out=Path(__file__).resolve().parent/'evidence/抢修'
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(RescueTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped:raise SystemExit(1)
    out.mkdir(parents=True,exist_ok=True)
    with (out/'抢修验收.csv').open('w',encoding='utf-8-sig',newline='') as f:
        csvout=csv.writer(f,lineterminator='\n')
        csvout.writerow(['题号','验收范围','测试','结果','限制'])
        for n,tests,scope,limits in evidence:
            names=['test_'+t for t in tests.split(',')]
            if not all(hasattr(RescueTests,t) for t in names):raise ValueError(n)
            csvout.writerow([n,scope,' / '.join(names),'通过',limits])
    d,q=demo()
    for name,data in [('case',d),('request',q),('result',run(d,q))]:
        (out/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8',newline='\n')
