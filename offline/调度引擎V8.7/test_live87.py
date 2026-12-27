"""Live dispatch, each success re-audited independent of the residual builder."""
import csv,json,unittest
from pathlib import Path
from copy import deepcopy
import live87 as live
from live87 import e,v
from samples86 import order,case,worker,step

def source(d,now):
    original=e.solve(d,seconds=2,mode='shift')['options'][0]
    d.update(stage='executing',now=now,published_rows=original['rows'],published_briefings=original['briefings'],
             actual_rows=live.prefix(original['rows'],now),actual_briefings=deepcopy([b for b in original['briefings'] if b['finish']<=now]))
    return d

def urgent(w='W1',a=570,b=630,eq='设备-A'):
    return dict(order='R',step='处置',plant='热轧',unit='精轧',equipment=eq,trade='钳工',worker=w,begin=a,finish=b)

def automatic(a,b,eq='设备-A'):
    r=urgent(a=a,b=b,eq=eq)
    del r['worker'],r['trade']
    return dict(r,crew={'钳工':1})

def single(change=True,split=True,span=210):
    o=order('A',[step(duration=180,change=change,split=split)])
    return source(case([o],[worker('W1',[[420,930]]),worker('W2',[[420,930]])],window=span),570)

def two():
    a=order('A',[step(duration=90,split=False,change=False)])
    b=order('B',[step(duration=90,split=False,change=False)])
    b['equipment']=a['equipment']
    a['priority']=b['priority']='P2'
    return source(case([a,b],[worker('W1',[[420,930]]),worker('W2',[[420,930]])],window=90),480)

def daily():
    d=case([order('A',[step(duration=90)])],[worker('W1',[[420,900]])],window=90)
    d['events']=[dict(urgent(a=570,b=630),order='D',kind='work',trade='钳工',category='日修',
                      movable=True,latest_finish=690)]
    return source(d,540)

def crew_daily():
    d=daily()
    d['workers'].append(worker('W2',[[420,900]]))
    d['events'][0].update(joint_crew=['W1','W2'])
    d['events'].append(dict(d['events'][0],worker='W2'))
    return d


def external_case():
    d,q=live.demo()
    d['external']=dict(sources=['生产','能介'],as_of=570,
        records=[dict(plan=k,source=s,status='confirmed',version=1,hard=True,max_extend=60,
                      valid_from=480,valid_until=660,offset_range=[0,0])
                 for k in ('P1','P2') for s in ('生产','能介')])
    return d,q

class Live(unittest.TestCase):
    def result(self,d,q,expect=True):
        before=deepcopy([d,q])
        x=live.run(d,dict(snapshot_confirmed=True,**q))
        self.assertEqual(before,[d,q])
        self.assertTrue(x['read_only'] and x['management_confirmation'] and not x['write_back'])
        if expect:
            self.assertEqual(x['status'],'proposal',x)
            a,c,_=e.audit(x['shadow_input'],x['rows'],x['briefings'],x['cap'],x['edges'])
            self.assertEqual(a,x['metrics'])
            self.assertEqual(live.stamp(live.prefix(x['rows'],x['now'])),live.stamp(d['actual_rows']))
            self.assertTrue(all(r['begin']>=d['now'] for r in x['remaining']))
            self.assertFalse(set(x['release'])&set(x['protected']))
        else:
            self.assertIn(x['status'],['review','unknown'])
            self.assertFalse(x['verified'])
        return x

    def test_parallel(self):
        d,q=live.demo()
        q.pop('snapshot_confirmed')
        x=self.result(d,q)
        self.assertEqual(x['extension'],{'P1':60,'P2':0})
        self.assertEqual(x['finish_delta'],x['extension'])
        self.assertEqual(x['metrics']['work'],360)
        self.assertEqual(x['metrics']['splits'],1)
        self.assertEqual(x['remaining'][-1]['crew'],d['actual_rows'][0]['crew'])
        self.result(d,dict(q,max_extension=30),False)
        d['plans'][0]['allowed_windows']=[[480,660]]
        self.result(d,q,False)

    def test_snapshot(self):
        d,q=live.demo()
        self.assertEqual(live.run(d,dict(q,snapshot_confirmed=False))['status'],'review')
        q.pop('snapshot_confirmed')
        self.result(d,dict(q,scanned={'A':False}),False)
        d['actual_rows'][0]['finish']=600
        self.result(d,q,False)
        del d['actual_rows']
        self.result(d,q,False)

    def test_real_progress(self):
        d=single(span=270)
        # Started later than the published clock. Finish depends on reported work only.
        d['actual_rows'][0]['begin']=510
        x=self.result(d,{})
        self.assertEqual(x['remaining'][0]['finish'],690)
        self.assertEqual(x['remaining'][0]['finish']-x['remaining'][0]['begin'],120)

    def test_handover(self):
        d=single()
        x=self.result(d,dict(assignment=[urgent()]))
        self.assertEqual(x['remaining'][0]['crew']['钳工'],['W2'])
        self.assertEqual([(r['worker'],r['begin'],r['finish']) for r in x['transfer']],[('W2',570,600)])
        self.assertEqual(x['metrics']['splits'],1)
        # No time machine. Incoming workers cannot start their first transfer at 09:00 after 09:30 confirmation.
        self.result(single(split=False),dict(assignment=[urgent(b=600)]),False)

    def test_no_change(self):
        d=single(change=False)
        x=self.result(d,dict(assignment=[urgent(b=600)]))
        self.assertEqual(x['remaining'][0]['crew']['钳工'],['W1'])
        self.result(d,dict(assignment=[urgent()],locked=['A'],max_extension=90),False)
        d=single(split=False,change=False)
        self.result(d,dict(assignment=[urgent()],max_extension=90),False)

    def test_locked(self):
        d=single()
        d['published_rows'][0]['locked']=True
        self.result(d,dict(assignment=[urgent()]),False)
        x=self.result(d,{})
        self.assertEqual(x['strategy'],'保留原排')
        self.assertEqual(x['rows'],d['published_rows'])

    def test_preferred(self):
        d=two()
        x=self.result(d,dict(demand=automatic(480,570),scanned={'A':True,'B':False}))
        self.assertEqual((x['release'],x['assignment_tier']),(['B'],1))
        y=self.result(d,dict(demand=automatic(480,570),scanned={'A':True,'B':False},locked=['B']))
        self.assertEqual((y['release'],y['assignment_tier']),(['A'],2))
        self.result(d,dict(demand=automatic(480,570),scanned={}),False)
        d['workers'].append(worker('W3',[[420,900]],reserve=True))
        x=self.result(d,dict(demand=automatic(480,570),scanned={'A':False,'B':False}))
        self.assertEqual((x['release'],x['assignment'][0]['worker']),([], 'W3'))

    def test_protected(self):
        a=order('A',[step(duration=90)])
        b=order('B',[step(duration=90)])
        a['priority']='P2'
        b['requires']=[dict(at=1,node=2,order='A')]
        b['equipment']='设备-A'
        d=source(case([a,b],[worker('W1',[[450,930]])],window=180),480)
        x=self.result(d,dict(demand=automatic(480,570),scanned={'A':False,'B':False}),False)
        self.assertEqual(x['protected'],['A','B'])
        y=self.result(d,dict(demand=automatic(480,570),scanned={'A':False,'B':False},max_extension=90))
        self.assertEqual(y['release'],[])
        self.assertEqual(y['extension']['P1'],90)

    def test_joint_daily(self):
        d=crew_daily()
        y=self.result(d,dict(assignment=[urgent()]))
        self.assertEqual({(x['after']['worker'],x['after']['begin'],x['after']['finish']) for x in y['daily_changes']},
                         {('W1',630,690),('W2',630,690)})
        d['events'][1]['locked']=True
        self.result(d,dict(assignment=[urgent()]),False)
        d['events'].pop()
        self.result(d,dict(assignment=[urgent()]),False)

    def test_same_unit_extension(self):
        d,q=live.demo()
        q.pop('snapshot_confirmed')
        # Reserve a second stop just after the original finish.
        p=d['plans'][1]
        p.update(unit='精轧',begin=660)
        for r in d['published_rows']:
            if r['order']=='B':r.update(begin=660,finish=840)
        d['actual_rows']=live.prefix(d['published_rows'],570)
        self.result(d,{},True)
        self.result(d,q,False)
        p['begin']=720
        for r in d['published_rows']:
            if r['order']=='B':r.update(begin=720,finish=900)
        self.result(d,q,True)

    def test_daily(self):
        d=daily()
        y=self.result(d,dict(assignment=[urgent()]))
        self.assertEqual(y['daily_changes'][0]['after']['begin'],630)
        self.assertEqual(y['daily_changes'][0]['after']['finish'],690)
        d['events'][0]['locked']=True
        self.result(d,dict(assignment=[urgent()]),False)

    def test_earlier_daily(self):
        d=daily()
        d['now']=600
        d['actual_rows']=live.prefix(d['published_rows'],600)
        self.result(d,dict(assignment=[urgent(a=600,b=630)]),False)

    def test_hours(self):
        d=single(span=300,change=False)
        d['rules']['max_work']=210
        self.result(d,dict(assignment=[urgent()]),False)
        d['rules'].update(max_work=480,rolling=210)
        self.result(d,dict(assignment=[urgent()]),False)

    def test_qualification(self):
        d=single()
        self.result(d,dict(assignment=[dict(urgent(),trade='电工')]),False)
        self.result(d,dict(assignment=[dict(urgent(),certificates={'钳工':['特种证']})]),False)
        self.result(d,dict(demand=dict(automatic(570,630),finish=None)),False)
        self.result(d,dict(assignment=[dict(urgent(),begin=540)]),False)

    def test_briefing(self):
        a=order('A',[step(duration=180)],briefing=30)
        d=source(case([a],[worker('W1',[[450,930]]),worker('W2',[[450,930]])],window=240),600)
        self.assertEqual(self.result(d,{})['briefings'],d['actual_briefings'])
        self.result(d,dict(assignment=[urgent(a=600,b=690)]),False)
        d['actual_briefings']=[]
        self.result(d,{},False)

    def test_in_progress_daily(self):
        d=daily()
        d.update(now=660,actual_rows=d['published_rows'])
        day=d['events'][0]
        day.update(finish=720,latest_finish=810,split=True,change=False,actual_through=660)
        q=dict(assignment=[urgent(a=660,b=720)])
        x=self.result(d,q)
        change=x['daily_changes'][0]
        self.assertEqual(change['retained']['finish'],660)
        self.assertEqual((change['after']['begin'],change['after']['finish']),(720,780))
        day.update(split=False)
        self.result(d,q,False)

    def test_delayed_maintenance(self):
        d=daily()
        d['plans'][0]['window']=180
        d['actual_rows'][0]['begin']=510
        x=self.result(d,{})
        self.assertEqual(x['remaining'][0]['finish'],600)
        self.assertEqual(x['daily_changes'][0]['after']['begin'],600)

    def test_early_maintenance(self):
        d=single()
        d['published_rows'][0].update(begin=510,finish=690)
        x=self.result(d,{})
        self.assertEqual(x['remaining'][0]['finish'],660)
        self.assertEqual(x['finish_delta'],{'P1':-30})

    def test_external_anchor(self):
        d,q=external_case()
        q.pop('snapshot_confirmed')
        y=self.result(d,q)
        self.assertEqual(y['external_before']['plans']['P1']['extension'],0)
        p=y['external_after']['plans']['P1']
        self.assertEqual((p['extension'],p['offset'],p['proposed']),(60,0,[480,720]))
        self.assertTrue(y['external_after']['ready'])
        changed=deepcopy(y['shadow_input'])
        changed['plans'][0]['window']+=30
        self.assertFalse(live.audit_external(changed)['ok'])
        # Replaying the output through JSON must not discard its original anchor.
        replay=json.loads(json.dumps(y['shadow_input']))
        replay.update(actual_rows=d['actual_rows'],now=570)
        self.result(replay,q,False)

    def test_external_limits(self):
        d,q=external_case()
        q.pop('snapshot_confirmed')
        for fields in [dict(max_extend=30),dict(max_extend=0),dict(locked=True),
                       dict(forbidden_windows=[[690,720]]),dict(allowed_windows=[[480,690]]),
                       dict(valid_until=570),dict(offset_range=[30,60])]:
            sample=deepcopy(d)
            sample['external']['records'][1].update(fields)
            with self.subTest(limit=fields):
                self.result(sample,q,False)
        del d['external']
        for fields in [dict(max_extend=30),dict(immovable=True),dict(no_extend=True),
                       dict(forbidden_windows=[[660,720]])]:
            sample=deepcopy(d)
            sample['plans'][0].update(fields)
            with self.subTest(limit=fields):
                self.result(sample,q,False)

    def test_external_version(self):
        d,q=external_case()
        q.pop('snapshot_confirmed')
        rows=d['external']['records']
        rows.append(dict(rows[0],version=2,max_extend=0,valid_from=600))
        x=self.result(d,q)
        self.assertEqual(x['external_after']['plans']['P1']['sources']['生产']['applied_version'],1)
        rows[-1]['valid_from']=570
        self.result(d,q,False)

def main():
    import io
    output=Path(__file__).resolve().parent/'evidence'/'动态'
    output.mkdir(parents=True,exist_ok=True)
    log=io.StringIO()
    tests=unittest.defaultTestLoader.loadTestsFromTestCase(Live)
    result=unittest.TextTestRunner(stream=log,verbosity=2).run(tests)
    print(log.getvalue())
    if not result.wasSuccessful():
        raise SystemExit(1)
    (output/'测试.txt').write_text(log.getvalue(),encoding='utf8',newline='\n')
    case0,q0=live.demo()
    scenes={'双机组抢修':(case0,q0),
            '双机组能介生产约束':external_case(),
            '单人交接':(single(),dict(assignment=[urgent()])),
            '整组日修移位':(crew_daily(),dict(assignment=[urgent()])),
            '日修移位':(daily(),dict(assignment=[urgent()])),
            '临时推荐':(two(),dict(demand=automatic(480,570),scanned={'A':True,'B':False}))}
    for name,(d,q) in scenes.items():
        q.update(snapshot_confirmed=True)
        x=live.run(d,q)
        if x['status']!='proposal':
            raise RuntimeError(x)
        e.audit(x['shadow_input'],x['rows'],x['briefings'],x['cap'],x['edges'])
        packet=dict(case=d,request=q,result=x)
        (output/(name+'.json')).write_text(json.dumps(packet,ensure_ascii=False,indent=2)+'\n',encoding='utf8',newline='\n')
    checks=[
        (67,'定修与抢修挪动已排日修，在施日修按已确认进度和可拆属性续作。人工锁定、交接、证书、连续和滚动工时保护。',
         'test_joint_daily / test_daily / test_in_progress_daily / test_delayed_maintenance / test_earlier_daily / test_locked / test_handover / test_no_change / test_qualification / test_hours',
         '支持单人事件和名单齐全的未开工独立整组平移。多人在施或关联工序需完整计划，否则保持原占用。'),
        (68,'空闲与保驾优先，再按未扫码、已扫码的可延期单推荐。保护必做与前置。双机组抢修试算 P1 延长 60 分钟，P2 不延。',
         'test_parallel / test_preferred / test_protected / test_qualification / test_external_anchor / test_external_limits / test_external_version',
         '仅测算明确定时抢修。未知时长转管理确认。延长按给定范围与粒度搜索，结果不保证全局最短。'),
        (100,'下发后能沿用先沿用，施工中冻结实绩、在途转场与已交底名单。提前、滞后、迟到和锁定分别复核。',
         'test_snapshot / test_early_maintenance / test_real_progress / test_locked / test_briefing / test_handover',
         '实绩须由业务确认。未接现场接口，不从扫码推算进度。未对齐时间粒度、在交底中、原始班表无效均转确认。')]
    with (output/'动态验收.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['题号','验收范围','测试','结果','限制'])
        for n,scope,tests,bound in checks:
            w.writerow([n,scope,tests,'样例通过',bound])
    notes="""# 施工中的动态调度

从 V8.7 目录执行 `python -B -X utf8 test_live87.py` 复验并更新本目录。五个 JSON 都包含完整合成输入、请求及只读建议，支持直接调用 `live87.run(case,request)`。双机组案例可通过 `case,request = live87.demo()` 生成。未使用现场实绩。

## 业务输入

沿用 V8.6 的标准案例，时间用绝对分钟。补充 now、下发好的 published_rows 和 published_briefings、截止当前已经确认的 actual_rows 和 actual_briefings。实际片段要体现每个工种实际施工人员及起止，包含做了一半的工序。扫码仅用于派工顺序，不能代替施工片段。测试工具 prefix 只用来构造合成数据，生产环境须人工确认或由可信系统提供。

request 的 snapshot_confirmed 必须为 true。assignment 指定抢修占用，demand 按工种人数推荐，两者选填其一。scanned 按单号声明是否已扫码，未声明的单不得建议移除。locked 传入禁止调整的单号。max_extension 可按计划号配置延长试探分钟数，默认不延长。日修外部事件仅在 movable 明确为 true 时考虑移动，用 latest_finish 限制最晚完成，用 eligible 指定可替代名单。未开工的多人单工序独立日修，在每条记录的 joint_crew 中明确完整工号名单、各人原时段一致且都允许移动时，可整组平移。在施日修还要有 actual_through 与 now 一致、允许中断、已达到最短连续施工时长，允许换人需明确 change。

若提供 external 或 external_before，试算先按原计划及约束版本生成时间基准，再按试算后的停机窗口逐方案复验。不移动实际开始时刻，延长量相对原窗口计算，禁移、禁延、禁入和多来源限制取交集。双机组能介生产约束.json 保留了原锚及延长前后对照。已下发的班表仍需管理组和厂部协调，重跑请传原始 case 与 request，禁止拿导出的 shadow_input 当成新原始计划。

## 如何看建议

proposal 表示一套通过完整时间轴复核的试算。remaining 是剩余工序，assignment 是抢修，daily_changes 是独立日修调整。release 只建议暂缓整张尚无施工实绩的可延期单，已施工的单保留已发生部分且只试算续作。extension 表示试探的窗口增加量，finish_delta 表示较原排恢复生产时点的变化。metrics 中工单施工量属于计划内工序，外部抢修、独立日修以事件纳入人员时间轴。所有方案须现场确认，无业务写回。

review 是快照不完整或需要人工核实。unknown 是本次有限搜索没找到方案，不证明无解。候选人员组合、日修移动与工序排布采取有界搜索。每岗位最多取 40 组备选组合，多工种试探前 300 种组合再保留前 40 组，单项日修至多 25 个备选，最多取 80 套联合日修调整。单机组延长试探上限 1440 分钟，沿用已下发的班次。每个成功案例另调用 V8.6 的 audit 复核全量候选，并在专项测试中比对实绩和原输入。
"""
    (output/'说明.md').write_text(notes,encoding='utf8',newline='\n')

if __name__=='__main__':
    main()
