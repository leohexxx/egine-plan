"""Use only synthetic worker, order and calendar IDs. Produce the evidence table after green tests."""
from copy import deepcopy
from pathlib import Path
import csv,json,unittest
from datetime import date
from samples86 import worker,case,order,step
from workflow86 import trial

OUT=Path(__file__).resolve().parent/'evidence/计划'


def example():
    p=dict(plan='P1',unit='精轧',type='16小时',category='定修',date='2026-06-22',start_minute=480,
           window=960,scale={'orders':1,'staff':1},interval_reference=[15,22],
           orders=[dict(id='O1',standard='S1',version='V2',priority='P2',next_window='2026-08-10')])
    a=dict(as_of='2026-06-09',plans=[p],workers=[dict(id='W1',team='甲',phone='sample-1'),dict(id='W2',team='甲')],
           history=[dict(plan='H',unit='精轧',date='2026-05-22',category='定修',type='16小时',orders=4,restoration=1)],
           standards=[dict(id=s,unit='精轧',category='定修',kind='周期',cycle_days=31,last_done='2026-05-22',
                           equipment='设备-'+s,version='V2') for s in ('S1','S2')],
           scan_orders=[dict(id='H1',plan='H',standard='S1'),dict(id='H2',plan='H',standard='S2')],scans=[])
    for day,kind,oid in [('22','start','H1'),('22','start','H2'),('22','start','H1'),
                         ('22','day_end','H1'),('23','start','H1'),('23','project_end','H1')]:
        a['scans'].append(dict(date='2026-05-'+day,event=kind,order=oid,phone='sample-1'))
    a['scans'].append(dict(date='2026-05-22',event='start',order='H1',worker='W2'))
    d=case([], [worker(w,[[i*1440+480,i*1440+960] for i in range(50)]) for w in ('W2','W1')])
    profiles={s:dict(order(s,steps=[step(duration=60)]),standard=s,version='V2') for s in ['S1','S2']}
    return a,d,profiles


class Bridge(unittest.TestCase):
    def setUp(self):
        self.a,self.d,self.profiles=example()
        self.p=self.a['plans'][0]

    def run_plan(self,simulate=False,expected='feasible'):
        models=(self.a,self.d,self.profiles)
        before=deepcopy(models)
        z=trial(*models,origin='2026-06-01',plan='P1',simulate=simulate)
        self.assertEqual(before,models)
        self.assertEqual(z['status'],expected,str(z.get('plan')))
        if expected=='feasible':
            opt=next(r for r in z['schedule']['options'] if r['id']==z['recommended'])
            self.assertEqual({x['id'] for x in z['dispatch']['plans'][0]['orders']},{x['order'] for x in opt['rows']})
            self.assertEqual(z['schedule']['version'],'8.6')
        return z

    def test_scans(self):
        z=self.run_plan()
        h=z['experience']
        self.assertEqual(h['people']['W1']['S1'],dict(visits=1,days=2))
        self.assertEqual(h['teams']['甲']['S1'],dict(visits=2,days=3))
        self.assertEqual(h['orders']['H1']['day_ends'],['2026-05-22'])
        self.assertEqual(h['orders']['H1']['project_end'],'2026-05-23')
        self.assertEqual(h['people']['W1']['S2']['visits'],1)
        self.assertEqual(z['dispatch']['workers'][1]['history'],['S1','S2'])
        self.assertTrue(all(o['m']['work']==120 for o in z['schedule']['options']))
        self.assertEqual(z['history_scores'][z['recommended']],[2,2,3,4])
        self.assertIn([1,2,3,4],z['history_scores'].values())

    def test_cutover(self):
        early=self.run_plan()
        self.assertEqual((early['plan']['demand_count'],early['pending_restoration'],early['forecast_orders']),(3,1,['预测/P1/S2']))
        self.assertEqual(early['plan']['opening'],'2026-06-10')
        self.assertFalse(early['complete_estimate'])
        self.a['as_of']='2026-06-10'
        final=self.run_plan()
        self.assertEqual((final['plan']['phase'],final['plan']['demand_count'],final['forecast_orders']),('实单',1,[]))
        self.assertEqual(final['plan']['deferral_checks'][0]['status'],'可能超周期')

    def test_cycle(self):
        self.p['orders'][0]['active']=False
        z=self.run_plan()
        self.assertEqual(z['plan']['cycles'][0]['due'],'2026-06-22')
        self.assertEqual(len(z['forecast_orders']),2)

    def test_annual_daily(self):
        self.p.update(category='年修',actual_only=True)
        self.a['standards'][0]['category']='年修'
        self.assertEqual(self.run_plan()['plan']['opening'],'2026-04-22')
        self.a['plans'].append(dict(self.p,plan='P2',date='2026-09-10',orders=[]))
        self.run_plan(expected='review')
        self.a['plans'].pop()
        self.p.update(category='日修',finalized_at='2026-06-09')
        self.a['standards'][0]['category']='日修'
        self.assertEqual(self.run_plan()['plan']['opening'],'2026-06-18')

    def test_history_soft_limits_hard(self):
        z=self.run_plan()
        self.assertEqual(z['plan']['reference']['restoration_mean'],1)
        self.assertTrue(any('参考' in note for note in z['plan']['notes']))
        self.p['limits']=dict(max_interval_days=28)
        self.run_plan(expected='review')

    def test_overlap(self):
        self.a['plans'].append(dict(self.p,plan='long',type='20小时',window=1200,orders=[]))
        z=self.run_plan(expected='review')
        self.assertEqual(z['plan']['covered_by'],'long')
        self.assertEqual(z['plan']['orders'][0]['id'],'O1')

    def test_move(self):
        self.a['as_of']='2026-06-10'
        self.p['proposal']=dict(date='2026-07-01')
        a=self.run_plan()
        b=self.run_plan(True)
        self.assertEqual(a['plan']['released'],[])
        self.assertEqual(len(b['plan']['released']),1)
        self.assertEqual(b['plan']['phase'],'实单')
        self.assertEqual(b['plan']['orders'],a['plan']['orders'])
        self.assertEqual(b['schedule']['begins']['P1']-a['schedule']['begins']['P1'],9*1440)
        self.p.pop('proposal')
        self.p['changes']=[dict(effective='2026-06-10',date='2026-07-01')]
        self.assertEqual(self.run_plan()['schedule']['begins'],b['schedule']['begins'])
        self.p['changes']=[dict(effective='2026-06-10',cancelled=True)]
        cancelled=self.run_plan(expected='review')
        self.assertEqual(cancelled['plan']['phase'],'撤销')
        self.assertNotIn('schedule',cancelled)

    def test_review(self):
        self.profiles['S1']['version']='V1'
        with self.assertRaisesRegex(ValueError,'版本'):
            self.run_plan()
        self.profiles['S1']['version']='V2'
        self.p['orders'].append(dict(self.p['orders'][0],id='O2'))
        with self.assertRaisesRegex(ValueError,'重复开单'):
            self.run_plan()
        self.p['orders'].pop()
        self.a['scans'].append(dict(worker='W1',order='O1',event='start',date=self.a['as_of']))
        self.run_plan(expected='review')

    def test_early_move_recomputes(self):
        self.p['proposal']=dict(date='2026-06-29')
        self.run_plan()
        self.a['standards'][1].update(cycle_days=38)
        original=self.run_plan()
        later=self.run_plan(True)
        self.assertEqual(original['forecast_orders'],[])
        self.assertEqual(later['forecast_orders'],['预测/P1/S2'])
        self.assertEqual(later['plan']['phase'],'预测')

    def test_advisory_category(self):
        self.a['standards'][0]['category']='日修'
        z=self.run_plan(expected='review')
        self.assertNotIn('schedule',z)
        self.p['orders'][0]['approved_exception']=True
        self.run_plan()

    def test_empty_calendar(self):
        self.d['workers'][0]['normal']=[[480,960]]
        self.d['workers'][1]['normal']=[[480,960]]
        self.run_plan(expected='unknown')


def publish():
    import io
    report=io.StringIO()
    tests=unittest.defaultTestLoader.loadTestsFromTestCase(Bridge)
    r=unittest.TextTestRunner(stream=report,verbosity=2).run(tests)
    print(report.getvalue())
    if not r.wasSuccessful() or r.testsRun!=11:
        raise SystemExit(1)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'计划测试.txt').write_text(report.getvalue(),encoding='utf8')
    a,d,p=example()
    def store(label,sim=False):
        z=trial(a,d,p,origin='2026-06-01',plan='P1',simulate=sim)
        row=dict(input=dict(source=a,dispatch=d,standards=p,origin='2026-06-01',plan='P1',simulate=sim),result=z)
        (OUT/(label+'.json')).write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    store('切换前')
    a['as_of']='2026-06-10'
    store('实单排程')
    a['plans'][0]['proposal']=dict(date='2026-07-01')
    store('跨月试排',True)
    rows=[
    ('3','版本与设备校验','review','切换前.json','版本错误拒收，维标具体工序仍须业务方提供'),
    ('12','同计划同标准重复拒绝','review','计划测试.txt','入口只读，无委托开具或写回'),
    ('19','项目履历参与候选比较','scans','切换前.json','扫码只到项目，不推断工序及岗位'),
    ('71','按人开工并区分两种完工','scans','切换前.json','不由完工扫码推算个人工时，未对接扫码设备'),
    ('72','同日多单与重复开工去重','scans','切换前.json','按人、单、日去重，未补造中途状态'),
    ('73','按维标岗位时长计算人分','scans','切换前.json','预测样例两道60分钟、各1人，合计120人分'),
    ('78','个人经历优先，同档班组补充','scans','切换前.json','同停机、复机、实借和人数下择优，未校准权重'),
    ('79','甲班同项目两人参与记2人次','scans','切换前.json','同人同单多日只算1次参与'),
    ('80','个人与班组人次人天分别入表','scans','切换前.json','履历使用开工扫码确认参与日'),
    ('84','开单节点与类别校验','annual_daily / test_advisory_category','计划测试.txt','年修提前两月提示，切实单以原业务标志为准'),
    ('85','周期只按实际实施日滚动','cycle / test_annual_daily','计划测试.txt','日修核对上周四，未接日计划下发'),
    ('86','年修次数与规模参考','annual_daily / test_history_soft_limits_hard','切换前.json','参考规模不作为派工上限'),
    ('87','长修覆盖短修且保留原单','overlap','计划测试.txt','未确认去向时停止试排，不自动迁单'),
    ('88','历史区间软提示，明示限制硬拦截','history_soft_limits_hard','切换前.json','沿用原预测模块区间口径'),
    ('89','调整日期后重新生成预测工序','early_move_recomputes','计划测试.txt','模拟草案不改正式窗口'),
    ('90','切换前实单加周期预测，切换后仅实单','cutover','切换前.json / 实单排程.json','无标准号的恢复均值只展示数量，不生成虚假派工'),
    ('91','实际改期后计划与单号保留','move','跨月试排.json','只排指定计划，人员日历须覆盖新窗口'),
    ('92','模拟跨月、正式改期与正式撤销分流','move','跨月试排.json','撤销不排，释放区间仅用于提示，不修改资源台账'),
    ('105','可能超周期返回提示','cutover','实单排程.json','仅提示，不改优先级或发送通知'),
    ('110','切实单后跨月不恢复预测','move','跨月试排.json','依赖已生效的变更时间与开单阶段')]
    with (OUT/'计划扫码验收.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f,lineterminator='\n')
        out.writerow(['题号','结果','证据','限制'])
        for k,desc,test,proof,limit in rows:
            out.writerow([k,'通过 · '+desc,'test_workflow86.Bridge.test_'+test+' / '+proof,limit])
    (OUT/'README.md').write_text("""# 计划与扫码到派工

运行 `python -B -X utf8 test_workflow86.py`，重新执行 11 个用例并生成 3 组完整输入和输出。
[逐项证据](计划扫码验收.csv) 映射 20 个业务条目，多条可以共用一次测试。

- [切换前](切换前.json) 6 月 9 日，预测需求为 3 单。O1 实单与 S2 周期预测单有维标，实际送入引擎 2 单。恢复项目的 1 单均值没有维标，单列未排，不能据此承诺全部需求按期完成。
- [实单排程](实单排程.json) 6 月 10 日进入提前 8 个工作日的节点，只送入已开 O1。保留延期可能超周期的核对提示。
- [跨月试排](跨月试排.json) 实单口径保持，开始时刻向后 9 天。日历原点固定，不将人员可用时间跟着机组平移。

`workflow86.trial` 调用原预测模块生成只读计划，再按设备与维标版本生成新引擎输入。每个 JSON 的 input 可直接传给 trial，以 result.schedule 查看 V8.6 的工序、工号、评价和候选。result.recommended 在停机、复机、实借和参与人数相同时比较个人及班组扫码经历。结果为试算，不回写系统。一次选择一个计划，所需班次和已占用时间以 origin 当地零点为绝对分钟原点，切换后的服务数据须由业务系统提供。含已开工订单的计划转人工确认。
""",encoding='utf8')


if __name__=='__main__':
    publish()
