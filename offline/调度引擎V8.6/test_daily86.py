"""Read-only V8.5 probes. Each passing probe reports its scope, including reproduced gaps.

Run this file directly to save inputs, schedules and rejection evidence. Importing with
unittest never modifies the evidence directory or any archived release.
"""
import csv
import gzip
import json
import sys
import unittest
from collections import Counter,defaultdict
from pathlib import Path

HOME=Path(__file__).resolve().parent
sys.path.insert(0,str(HOME.parent/'调度引擎V8.5'))
from copy import deepcopy
from engine85 import sample,solve,audit,v
from itertools import chain

def task(label='拆卸',a=1,b=2,duration=30,crew=None,**kwargs):
    return dict(id=label,start=a,end=b,minutes=duration,crew={'钳工':1} if crew is None else crew,**kwargs)

def base(n=1,w=3,begin=480,span=240):
    d=sample(100)
    d['events']=[]
    d['plans']=d['plans'][:1]
    p=d['plans'][0]
    p.update(begin=begin,window=span,delivery=30,restart=30,orders=p['orders'][:n],allow_night=False)
    for i,o in enumerate(p['orders']):
        o.update(id=chr(65+i),standard='维标-'+chr(65+i),priority='P0',equipment='E'+str(i),
                 company='检修一部',team='一班',briefing=0,steps=[task()],requires=[])
    d['workers']=[dict(id=f'W{i+1}',company='检修一部',team='一班',main='钳工',trades={'钳工':2},
                      normal=[[0,1440]],overtime=[],history=[],validity={'钳工':[[0,1440]]}) for i in range(w)]
    return d

def order(d,i=0):
    return d['plans'][0]['orders'][i]



DIRECT='直接验证'
PARTIAL='部分验证'
GAP='缺口复现'
EVIDENCE={}


def rule(q,title,result,details,limit=''):
    def attach(fn):
        fn.rules=getattr(fn,'rules',[])+[(str(q),title,result,details,limit)]
        return fn
    return attach


def daily(a,b,kind='work',same=False):
    return dict(order='日修',worker='W1',step='在场',category='日修',kind=kind,trade='钳工',
                begin=a,finish=b,plant='冷轧' if same else '热轧',unit='酸轧' if same else '卷取',
                equipment='E0' if same else '卷取-日修点',locked=kind!='wait')


def workers(row):
    return set(chain.from_iterable(row['crew'].values()))


def rows_by_order(solution,key):
    return [r for r in solution['rows'] if r['order']==key]


class SingleDay85(unittest.TestCase):
    def setUp(self):
        self.runs=EVIDENCE[self._testMethodName]=[]

    def solve_case(self,d,expect='feasible',**kwargs):
        before=deepcopy(d)
        witness=dict(input=before,parameters=deepcopy(kwargs))
        self.runs.append(witness)
        try:
            res=solve(d,seconds=3,**kwargs)
        except ValueError as exc:
            self.assertEqual(d,before)
            if not expect.startswith('error:'):
                raise
            self.assertIn(expect[6:],str(exc))
            witness.update(status='ValueError',error=str(exc))
            return str(exc)
        self.assertEqual(d,before)
        self.assertEqual(res['source'],v.stamp(d))
        witness.update(status=res['status'],input_hash=res['source'],first=res['first'],elapsed=res['elapsed'],
                       choices=res['choices'],candidates=len(res['options']),trace=res['trace'])
        self.assertEqual(res['status'],expect,res['trace'][:2])
        if expect=='unknown':
            self.assertFalse(res['options'])
            self.assertFalse(res['choices'])
            return '|'.join(x.get('why','') for x in res['trace'])
        self.assertTrue(res['options'])
        for opt in res['options']:
            self.review(d,opt)
        fast=next(x for x in res['options'] if x['id']==res['choices']['fast'])
        witness.update(fast=fast)
        return fast

    def review(self,d,x):
        """Independent roster checks. No call to optimizer validation code."""
        staff={w['id']:w for w in d['workers']}
        active=defaultdict(list)
        for e in d.get('events',[]):
            if e['kind']=='work':
                active[e['worker']].append((e['begin'],e['finish']))
        for b in x['briefings']:
            for w in b['workers']:
                active[w].append((b['begin'],b['finish']))
        defs={(o['id'],s['id']):(p,o,s) for p in d['plans'] for o in p['orders'] for s in o['steps']}
        self.assertCountEqual(defs.keys(),[(r['order'],r['step']) for r in x['rows']])
        people,loans=set(),set()
        labor=0
        for r in x['rows']:
            p,o,s=defs[r['order'],r['step']]
            a,b=r['begin'],r['finish']
            self.assertGreaterEqual(a,p['begin']+p['delivery'])
            self.assertLessEqual(b,p['begin']+p['window']-p['restart'])
            self.assertEqual(b-a,s['minutes'])
            self.assertEqual({t:len(ids) for t,ids in r['crew'].items()},s['crew'])
            for trade,ids in r['crew'].items():
                level,need=s.get('grades',{}).get(trade,[1,len(ids)])
                self.assertGreaterEqual(sum(staff[w]['trades'][trade]>=level for w in ids),need)
                for w in ids:
                    active[w].append((a,b))
                    people.add(w)
                    labor+=b-a
                    if staff[w]['company']!=o['company']:
                        loans.add(w)
        for events in active.values():
            seq=sorted(events)
            self.assertTrue(all(prev[1]<=nxt[0] for prev,nxt in zip(seq,seq[1:])))
        self.assertEqual((x['m']['work'],x['m']['people'],x['m']['loans']),(labor,len(people),len(loans)))
        self.assertEqual(set(x['m']['borrowed']),loans)
        self.assertLessEqual(len(loans),x['cap'])

    def timeline(self,d,x):
        z=v.check_joint(d,x,'company')['timeline']
        self.runs[-1]['timeline']=z
        return z

    @rule(9,'两个不同项目在同一节点汇合',DIRECT,'前置 A、B 分别需 60 和 30 分钟，交换长短后 C 均等至第 570 分钟。')
    @rule(10,'同起点两道出边全部受限',DIRECT,'C 的拆卸和检测同起点，均不能在任一前置完成前启动。','本项按维标节点 requires 测试，临时工序边见第 11 题。')
    def test_09_join(self):
        for longer in (0,1):
            d=base(n=3)
            order(d,longer)['steps'][0]['minutes']=60
            order(d,2)['requires']=[dict(order=k,node=2,at=1) for k in ('A','B')]
            order(d,2)['steps'].append(task('检测',1,3))
            x=self.solve_case(d)
            self.assertEqual(sorted(r['finish'] for r in x['rows'] if r['order']!='C'),[540,570])
            self.assertEqual([r['begin'] for r in rows_by_order(x,'C')],[570,570])

    @rule(11,'临时边不改原维标',PARTIAL,'不加边、临时按工序加边、移除后三轮得到 B 开始 510、570、510 分钟，原输入未变化。','只检验本批工序边隔离，未检验标准维护、持久化或版本审批。')
    def test_11_overlay(self):
        d=base(n=2)
        order(d)['steps'][0]['minutes']=60
        edge={'from':'A','end':'拆卸','to':'B','start':'拆卸'}
        for edges,expected in [([],510),([edge],570),([],510)]:
            x=self.solve_case(d,edges=edges)
            self.assertEqual(rows_by_order(x,'B')[0]['begin'],expected)

    @rule(12,'同计划引用同一标准号',DIRECT,'同单量只改第二单标准号，重复时终验拒收，恢复后两单均可排。','原入口仅返回 unknown 及异常明细，不替代开单前置校验。')
    def test_12_repeat(self):
        d=base(n=2)
        order(d,1)['standard']='维标-A'
        self.assertIn('必做数据异常',self.solve_case(d,'unknown'))
        order(d,1)['standard']='维标-B'
        self.assertEqual(self.solve_case(d)['m']['count'],2)

    @rule(13,'缺少前置节点或前置单',PARTIAL,'缺单和缺节点均阻断排程，补齐即可重算。','缺少针对点检员的具体工单、节点及确认处置。')
    def test_13_missing(self):
        d=base(n=2)
        for prev,end in [('Z',2),('A',77),('A',2)]:
            order(d,1)['requires']=[dict(order=prev,node=end,at=1)]
            if prev=='A' and end==2:
                self.assertEqual(self.solve_case(d)['m']['count'],2)
            else:
                self.solve_case(d,'error:缺少前置项目节点')

    @rule(14,'提前完成整单和单工序',GAP,'标明已完成整单或前置工序，原搜索仍排入并被终验拒收。','原构造器未先排除已完成工作。')
    @rule('15a','不同提前作业时长',GAP,'分别输入 30 和 90 分钟的提前准备，均未生成整表。','原入口无法独立验证任意提前量。')
    @rule('15b','提前准备不计入停机',GAP,'含已完成标志的工序未得到可用班表。','需先排除已完成工序，再核对工期。')
    def test_14_previous(self):
        d=base(n=2)
        order(d)['pre_completed']=True
        self.assertIn('非法工序段',self.solve_case(d,'unknown'))
        for duration in (30,90):
            d=base(n=1)
            order(d)['steps']=[task('准备',1,2,duration,pre_completed=True),task('拆卸',2,3)]
            self.assertIn('非法工序段',self.solve_case(d,'unknown'))

    @rule(18,'跨班组人员与项目履历',PARTIAL,'同一单位不同班组选人，二班 W1 可凭项目履历参加一班任务。','班组整体履历评分未验证。')
    @rule(19,'仅使用标准项目级履历',PARTIAL,'只提供标准号，调换两人历史后优先人选随之改变，不要求工序履历。','未打通原始扫码及手机号入库。')
    @rule(73,'施工人分按维标岗位计算',DIRECT,'只改变项目参与履历始终排 30 人分，修改标准工时至 60 分钟后排 60 人分。','合成数据使用已清洗项目履历，不验证原始扫码入库。')
    def test_18_history(self):
        d=base(w=2)
        d['workers'][0]['team']='二班'
        for index,duration in [(0,30),(1,30),(0,60)]:
            for i,w in enumerate(d['workers']):
                w['history']=['维标-A'] if i==index else []
            order(d)['steps'][0]['minutes']=duration
            x=self.solve_case(d)
            self.assertEqual(workers(x['rows'][0]),{f'W{index+1}'})
            self.assertEqual(x['m']['work'],duration)

    @rule(21,'优先主工种且保留稀缺资格人员',DIRECT,'相同资格下优先主工种。并行电工和钳工时唯一电工转电工岗，普通钳工补另一岗。','小样例检验偏好与冲突效果，不证明任意未来任务下最优。')
    def test_21_scarce(self):
        d=base(w=2)
        d['workers'][0].update(main='电工',trades={'钳工':2,'电工':2})
        self.assertEqual(workers(self.solve_case(d)['rows'][0]),{'W2'})
        d=base(n=2,w=2,span=90)
        d['workers'][0].update(trades={'钳工':2,'电工':2})
        order(d,1)['steps'][0]['crew']={'电工':1}
        x=self.solve_case(d)
        self.assertEqual(workers(rows_by_order(x,'B')[0]),{'W1'})
        self.assertEqual(workers(rows_by_order(x,'A')[0]),{'W2'})

    @rule(24,'直接套用不同单位正常班日历',DIRECT,'两单位仅给公司日历，互换 510 和 570 的起班时刻后两单开工跟随各单位日历，均无加班。')
    def test_24_calendars(self):
        d=base(n=2,w=2)
        for i,w in enumerate(d['workers']):
            w.pop('normal')
            w['company']=order(d,i)['company']=f'检修{i+1}部'
        for a,b in [(510,570),(570,510)]:
            d['company_calendars']={f'检修{i+1}部':dict(normal=[[t,660]]) for i,t in enumerate([a,b])}
            x=self.solve_case(d,cap=0)
            self.assertEqual([rows_by_order(x,k)[0]['begin'] for k in ('A','B')],[a,b])
            self.assertEqual(x['m']['overtime'],0)

    @rule(31,'夜间许可开关',DIRECT,'同一夜间时段禁夜时终验拒收，开启后可排。','夜间冲突由终验拦截，未验证在更长窗口自动避开夜间。')
    @rule(32,'夜班和加班独立核算',DIRECT,'22–23 时同一任务，正常夜班全覆盖为夜间 60、加班 0，正常班结束提早半小时则为夜间 60、加班 30。','夜间分项取自实际班表时间轴，不代表主页面已展示。')
    def test_31_night(self):
        d=base(begin=1290,w=1,span=120)
        order(d)['steps'][0]['minutes']=60
        self.assertIn('NIGHT',self.solve_case(d,'unknown'))
        d['plans'][0]['allow_night']=True
        for stop in [1380,1350]:
            d['workers'][0].update(normal=[[1320,stop]],overtime=[[stop,1440]])
            x=self.solve_case(d)
            m=self.timeline(d,x)['totals']
            self.assertEqual((m['night'],m['overtime'],x['m']['overtime']),(60,1380-stop,1380-stop))

    @rule(33,'个人固定白班与机选班次共存',GAP,'提供合法的 shifts 且不提供 normal 时原构造器直接读取 normal 报错。','需先展开班次模板或切换支持模板的联合构造器。')
    @rule(34,'双班和三班模板',GAP,'两类模板均复现原入口缺少 normal 字段。','原入口只支持直接提供明确正常班时段。')
    def test_33_shift(self):
        for count in [2,3]:
            d=base(w=2)
            for w in d['workers']:
                w.pop('normal')
                w['shifts']={'白班':[[510,840]],'夜班':[[1320,1440]]}
                if count==3:
                    w['shifts']['中班']=[[840,1320]]
            d['workers'][0]['shift']='白班'
            before=deepcopy(d)
            with self.assertRaisesRegex(KeyError,'normal') as cm:
                solve(d,seconds=3)
            self.assertEqual(before,d)
            self.runs.append(dict(input=before,status='KeyError',error=str(cm.exception)))

    @rule(40,'跨单同设备连续施工',DIRECT,'强制单人跨单，同设备转场为 0，改为同机组内不同设备后转场 15 分钟。')
    @rule(51,'从排程明细独立核算施工峰值和占用曲线',PARTIAL,'同工号跨设备产生施工人数 0、占用人数 1 的转场时段。','仅核原始时间轴，未验页面分工种三曲线。')
    def test_40_travel(self):
        d=base(n=2,w=1)
        for site,travel in [('E0',0),('E1',15)]:
            order(d,1)['equipment']=site
            x=self.solve_case(d)
            self.assertEqual(x['m']['travel'],travel)
            timeline=self.timeline(d,x)
            self.assertEqual(x['m']['peak'],1)
            self.assertEqual(sum(r['finish']-r['begin'] for r in timeline['curves']
                                 if r['construction']==0 and r['occupied']==1 and r['transfer']==1),travel)

    @rule(42,'显式待命区间内插入施工',GAP,'原构造器等到待命结束才施工。独立给出可验证的早排解，净待命 120、施工 30 分钟。','终验支持待命净扣，原构造未自动穿插。')
    @rule(107,'显式待命计入连续工时',PARTIAL,'待命 150 分钟后施工 30 分钟，180 分钟上限通过，150 分钟上限拦截。','手工早排见证可净扣。自动构造仍错过该见证。')
    def test_42_standby(self):
        d=base(w=1)
        d['events']=[daily(480,630,'wait',same=True)]
        d['rules']['max_work']=180
        x=self.solve_case(d)
        self.assertEqual(x['rows'][0]['begin'],630)
        z=self.timeline(d,x)
        self.assertEqual(z['workers']['W1']['peak_round'],180)
        d['rules']['max_work']=150
        self.solve_case(d,'unknown')
        early=dict(rows=[dict(order='A',step='拆卸',begin=510,finish=540,crew={'钳工':['W1']})],briefings=[])
        z=v.check_joint(d,early,'company')['timeline']
        self.assertEqual((z['totals']['wait'],z['totals']['work'],z['totals']['total']),(120,30,150))
        self.runs[-1].update(manual=early,manual_timeline=z)

    @rule(47,'同一委托单连续同工种优先原人',DIRECT,'同工种连续两道工序在资格等价时由同人承接；两人可用时段互补时允许不同人承接。')
    @rule(50,'固定窗口内施工人数下界',PARTIAL,'单人可完成两道串行工序时用 1 人，不重叠窗口需 2 人时用 2 人。','仅证明两份可手算样例的最少人数，未证明普遍全局最优。')
    def test_47_continuity(self):
        d=base(w=2,span=120)
        order(d)['steps'].append(task('试验',2,3))
        x=self.solve_case(d)
        self.assertEqual(x['m']['people'],1)
        self.assertEqual(workers(x['rows'][0]),workers(x['rows'][1]))
        d['workers'][0]['normal']=[[510,540]]
        d['workers'][1]['normal']=[[540,570]]
        x=self.solve_case(d)
        self.assertEqual(x['m']['people'],2)
        self.assertNotEqual(workers(x['rows'][0]),workers(x['rows'][1]))

    @rule(52,'交底半小时与十五分钟施工粒度分离',PARTIAL,'两单同班组共交底一次 30 分钟，两单工序各 15 分钟。仅 has_briefing 标记时原构造漏排，被终验拒收。','只支持显式时长时的正确派工，需补默认交底转换。')
    def test_52_briefing(self):
        d=base(n=2)
        d['tick']=15
        for o in d['plans'][0]['orders']:
            o.update(briefing=30,steps=[task(duration=15)])
        x=self.solve_case(d)
        self.assertEqual(len(x['briefings']),1)
        b=x['briefings'][0]
        self.assertEqual((b['finish']-b['begin'],len(b['workers']),x['m']['work']),(30,2,30))
        for o in d['plans'][0]['orders']:
            o.pop('briefing')
            o['has_briefing']=True
        self.assertIn('交底',self.solve_case(d,'unknown'))

    @rule(66,'锁定日修在前与在后',PARTIAL,'先日修可预留 60 分钟跨厂转场。日修在后时存在可行返程，原终验误把派生返程视为新增锁定任务。','后置日修的自动返程继承 locked，误报日修占用变更。')
    def test_66_locked(self):
        d=base(w=1)
        d['events']=[daily(480,540)]
        x=self.solve_case(d)
        self.assertEqual((x['rows'][0]['begin'],x['m']['travel']),(600,60))
        d['events']=[daily(630,690)]
        self.assertIn('日修占用变更',self.solve_case(d,'unknown'))
        early=dict(rows=[dict(order='A',step='拆卸',begin=510,finish=540,crew={'钳工':['W1']})],briefings=[])
        z=v.check_joint(d,early,'company')['timeline']
        self.assertEqual([(e['kind'],e['begin'],e['finish']) for e in z['events']],
                         [('work',510,540),('transfer',570,630),('work',630,690)])
        self.assertTrue(z['events'][1]['locked'])
        self.runs[-1].update(manual=early,manual_timeline=z)

    @rule(83,'生产、物流、能介确认窗口入参',PARTIAL,'三个来源分别输入已确认的硬窗口，重叠时可排，任一来源不允许该窗口时拒收。','未调用生产接口，也未验证回传各系统。')
    def test_83_external(self):
        d=base()
        d['external']={'records':[dict(source=origin,plan='J1',version=1,status='confirmed',hard=True,
                                       allowed_windows=[[480,720]]) for origin in ['生产','物流','能介']]}
        self.solve_case(d)
        for record in d['external']['records']:
            record['allowed_windows']=[[1000,1340]]
            self.assertIn('许可范围',self.solve_case(d,'unknown'))
            record['allowed_windows']=[[480,720]]

    @rule(97,'调出单位保留必做任务',PARTIAL,'检修二部唯一电工支援一部，另一名钳工承接二部必做单，缺任一人则没有完整方案。','已验跨单位重配，未提供先空闲再调整的两档决策对照。')
    def test_97_donor(self):
        d=base(n=2,w=2,span=90)
        order(d,1).update(company='检修二部',team='三班')
        d['workers'][0].update(company='检修二部',main='电工',trades={'电工':2,'钳工':2})
        d['workers'][1].update(company='检修二部')
        order(d)['steps'][0]['crew']={'电工':1}
        self.solve_case(d,'unknown',cap=0)
        x=self.solve_case(d)
        self.assertEqual(x['m']['borrowed'],['W1'])
        self.assertEqual(workers(rows_by_order(x,'B')[0]),{'W2'})
        for w in d['workers']:
            w['normal']=[[700,1200]]
            self.solve_case(d,'unknown')
            w['normal']=[[0,1440]]

    @rule(99,'有效历史、失效历史与限额复验',PARTIAL,'直接提交原排程可复用，修改工号的可用时段后拒绝失效派工而重算。记录首解与结束时间。','只验证完整候选重放，不推断记忆提速或新增项目局部重排。')
    def test_99_memory(self):
        d=base(w=2,span=90)
        old=self.solve_case(d)
        x=self.solve_case(d,history=[old])
        self.assertEqual(x['phase'],'历史复核')
        self.assertLessEqual(self.runs[-1]['first'],self.runs[-1]['elapsed'])
        wid=next(iter(workers(old['rows'][0])))
        next(w for w in d['workers'] if w['id']==wid)['normal']=[[840,1000]]
        y=self.solve_case(d,history=[old])
        self.assertNotIn(wid,workers(y['rows'][0]))
        self.assertTrue(any(t['phase']=='历史复核' and t['status']=='rejected' for t in self.runs[-1]['trace']))

    @rule(100,'编制、已下发锁定与在施保护',PARTIAL,'编制期可排；下发后的既有班表可通过历史复验留用；在施工阶段禁止重新排。','未验下发后对所有未锁定安排的软稳定性成本。')
    def test_100_issued(self):
        d=base(w=2)
        old=self.solve_case(d)
        d.update(stage='issued',published_rows=[dict(r,locked=True) for r in old['rows']])
        x=self.solve_case(d,history=[old])
        self.assertEqual(x['rows'],old['rows'])
        d['stage']='executing'
        self.solve_case(d,'error:已进入执行期')

    @rule(104,'多层前置保留及中间节点放行',PARTIAL,'A、B 均可延期，C 必做。仍完整保留 A 和 B，C 等 B 指定节点完成即可与其余工序并行。','固定清单全部保留，不能据此声称实现随选单递归提升优先级。')
    def test_104_predecessor(self):
        d=base(n=3)
        order(d)['priority']='P2'
        order(d,1).update(priority='P2',requires=[dict(order='A',node=2,at=1)],
                          steps=[task(),task('试验',2,3)])
        order(d,2).update(requires=[dict(order='B',node=2,at=1)])
        x=self.solve_case(d)
        self.assertEqual(rows_by_order(x,'C')[0]['begin'],570)
        self.assertEqual(max(r['finish'] for r in rows_by_order(x,'B')),600)
        self.assertEqual(order(d,1)['priority'],'P2')

    @rule(106,'同设备并行与互斥',PARTIAL,'同一设备不同单默认可并行，添加互斥后非法并行被拒收。独立见证验证两单可串行完成。','原入口未主动调整互斥顺序，实际可排却返回 unknown。')
    def test_106_mutex(self):
        d=base(n=2)
        order(d,1)['equipment']='E0'
        x=self.solve_case(d)
        self.assertEqual(len({r['begin'] for r in x['rows']}),1)
        d['plans'][0]['mutex']=[['A','B']]
        self.assertIn('施工干涉',self.solve_case(d,'unknown'))
        serial=dict(rows=deepcopy(x['rows']),briefings=[])
        serial['rows'][1].update(begin=540,finish=570)
        m=audit(d,serial)
        self.assertEqual(m['work'],60)
        self.runs[-1].update(manual=serial,manual_metrics=m)

    @rule(108,'高级工最低人数与普通工共同配岗',DIRECT,'两个钳工名额至少一名三级，恰有一名时可排；撤掉唯一三级后不出整表。')
    def test_108_grade(self):
        d=base(w=3)
        order(d)['steps'][0].update(crew={'钳工':2},grades={'钳工':[3,1]})
        d['workers'][0]['trades']['钳工']=3
        x=self.solve_case(d)
        self.assertIn('W1',workers(x['rows'][0]))
        d['workers'][0]['trades']['钳工']=2
        self.solve_case(d,'unknown')


def save_evidence():
    result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(SingleDay85))
    if not result.wasSuccessful():
        return 1
    folder=HOME/'evidence'/'单日补测'
    folder.mkdir(exist_ok=True,parents=True)
    rows=[]
    for name,witnesses in EVIDENCE.items():
        target=folder/(name+'.json.gz')
        target.write_bytes(gzip.compress(json.dumps(witnesses,ensure_ascii=False,sort_keys=True,
                                                     allow_nan=False).encode('utf8'),mtime=0))
        if json.loads(gzip.decompress(target.read_bytes()))!=witnesses:
            raise ValueError('证据写入复核失败 '+name)
        for q,detail,category,observed,gap in getattr(SingleDay85,name).rules:
            rows.append([q,name,detail,category,observed,gap,target.name])
    rows.sort(key=lambda r:(int(r[0].rstrip('ab')),r[0]))
    with (folder/'V85单日逐条补测.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['题号','用例','核查范围','实测结论','核查详情','未覆盖或缺口','证据'])
        w.writerows(rows)
    count=Counter(r[3] for r in rows)
    total=sum(len(x) for x in EVIDENCE.values())
    summary=f"""# 原生 V8.5 单日补测

本次调用原 engine85.solve 共 {total} 次，共 {len(EVIDENCE)} 组独立用例，涉及 {len(rows)} 条需求。全部为合成的单日小算例。通过表示观察结果与测试断言一致，其中也包括成功复现原有缺口。

[逐条结论](V85单日逐条补测.csv) 中直接验证 {count[DIRECT]} 条、部分验证 {count[PARTIAL]} 条、缺口复现 {count[GAP]} 条。第 40、66、108 题属于原 29 条已有直接证据的规则，追加反例以复核不同边界。其余来源按原 116 条对照表的题号匹配。跨版本验收另看新入口测试。

- 每份 gzip 内为 JSON 数组，依次记录各轮输入、试算条件、搜索轨迹与首选班表。原始时间采用从当日 00:00 开始的分钟数。
- 检查可行输出是否保留全部工序和时长、交付试车时窗、工种等级、人员不重叠、施工人数和借调去重。按题目要求再核对关键岗位、起止分钟或是否拒绝违规输入。时间轴明细由原版复验器生成。
- 返回 unknown 仅说明当次未得到合格班表。manual 字段为人工构造且经原终验器复核的可行反例，不计作自动求解成果。
- 52、66、106 等题标为部分验证，限制栏明确列出已复现的具体缺口。权重、系统对接或现场业务确认不由单日测试推断。
- 在调度引擎V8.6 下使用带原版依赖的解释器执行 python -B -X utf8 test_daily86.py 重新生成本目录。为保护归档，常规 unittest discover 只执行断言。
"""
    (folder/'说明.md').write_text(summary,encoding='utf8',newline='\n')
    print(summary.splitlines()[2],dict(count))
    return 0


if __name__=='__main__':
    raise SystemExit(save_evidence())
