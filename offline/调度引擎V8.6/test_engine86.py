from copy import deepcopy
from collections import Counter
import unittest
from engine86 import solve,audit,v,windows,HOME
from decide86 import recommend,shortage
import samples86 as s
import test_daily86 as daily


def chosen(d,**opts):
    stamp=v.stamp(d)
    ans=solve(d,seconds=12,**opts)
    if stamp!=v.stamp(d) or not ans['options']:
        raise AssertionError(str(ans['trace'][:3]))
    r=next(r for r in ans['options'] if r['id']==ans['choices']['fast'])
    m,time,completed=audit(d,r['rows'],r['briefings'],r['cap'],opts.get('edges',()),opts.get('fixed',True))
    if r['m']!=m:
        raise AssertionError('重审不符')
    return r,time


class Shift86(unittest.TestCase):
    def test_annual(self):
        """七个完整班日，连续换班二十次，返场者也计时"""
        d=s.annual()
        r,t=chosen(d)
        a=sorted((x for x in r['rows'] if x['order']=='A'),key=lambda x:x['begin'])
        self.assertEqual(len(a),21)
        self.assertEqual([x['begin'] for x in a],list(range(480,10560,480)))
        self.assertTrue(all(x['finish']-x['begin']==480 for x in a))
        self.assertEqual((r['m']['splits'],r['m']['changes'],r['m']['handover']),(0,20,600))
        self.assertEqual(sum(e['kind']=='transfer' for e in t['events']),20)
        self.assertEqual(r['m']['overtime'],0)
        self.assertTrue(all(x['peak_24']<=720 and x['peak_round']<=600 for x in t['workers'].values()))
        self.assertEqual(len([x for x in r['rows'] if x['step']=='工艺等待' and x['crew']=={}]),1)
        self.assertEqual(r['m']['stop'],7*1440+60)

    def test_after_rest_arrival(self):
        """回来接班的人缺半小时提前位，不能沿用旧班表"""
        d=s.annual()
        z,_=chosen(d)
        d['workers'][0]['unavailable']=[[1890,1920]]
        with self.assertRaises(ValueError):
            audit(d,z['rows'],z['briefings'])

    def test_single_relief(self):
        """一人不变，另一人交替，工序全程两名合格钳工"""
        d=s.relief()
        r,t=chosen(d)
        self.assertEqual([set(x['crew']['钳工']) for x in r['rows']],[{'W01','W02'},{'W01','W03'}])
        a=[e for e in t['events'] if e['kind']=='transfer']
        self.assertEqual([(e['worker'],e['begin'],e['finish']) for e in a],[('W03',690,720)])
        self.assertEqual((r['m']['work'],r['m']['loans'],r['m']['peak']),(960,1,2))
        self.assertFalse(solve(d,cap=0)['options'])
        d['plans'][0]['orders'][0]['steps'][0]['change']=False
        self.assertFalse(solve(d)['options'])
        with self.assertRaises(ValueError):
            audit(d,r['rows'],[])

    def test_travel_once(self):
        """接班人从其他厂部赶来，按跨厂转场仅记一次"""
        d=s.relief()
        d['workers'][2]['normal']=[[600,960]]
        d['events']=[dict(kind='work',order='日修',step='检修',plant='冷轧',unit='酸轧',equipment='设备',
                          worker='W03',trade='钳工',begin=600,finish=660,locked=True)]
        r,t=chosen(d)
        self.assertEqual(r['m']['travel'],60)
        self.assertEqual(r['m']['handover'],60)
        d['events'][0]['finish']=690
        self.assertFalse(solve(d)['options'])

    def test_switches(self):
        """中断与替换开关互相独立"""
        for split in (False,True):
            for change in (False,True):
                a=s.case([s.order(steps=[s.step(duration=180,split=split,change=change)])],
                         [s.worker('x',[[480,570],[630,720]])],window=240)
                self.assertEqual(bool(solve(a)['options']),split)
                b=s.relief()
                b['plans'][0]['orders'][0]['steps'][0].update(split=split,change=change)
                self.assertEqual(bool(solve(b)['options']),change)

    def test_segments(self):
        """末段允许不足最短时长，首段不可过短，原本短工序完整执行"""
        def d(cut,total=150):
            return s.case([s.order(steps=[s.step(duration=total)])],[s.worker('X',[[480,480+cut],[660,810-cut]])],window=330)
        r,_=chosen(d(120))
        self.assertEqual([e['finish']-e['begin'] for e in r['rows']],[120,30])
        self.assertFalse(solve(d(60))['options'])
        self.assertEqual(len(chosen(d(60,60))[0]['rows']),1)
        w=d(120)
        w['plans'][0]['orders'][0]['steps']=[s.step('保温',150,{},kind='wait')]
        r,_=chosen(w)
        self.assertEqual((len(r['rows']),r['m']['people'],r['m']['work']),(1,0,0))

    def test_pause(self):
        """工艺等待允许穿插别单，实际净施工守恒"""
        r,c=chosen(s.pause())
        b=next(x for x in r['rows'] if x['order']=='B')
        w=next(x for x in r['rows'] if x['step']=='保温')
        self.assertTrue(w['begin']<=b['begin']<b['finish']<=w['finish'])
        self.assertEqual((r['m']['work'],r['m']['splits'],r['m']['travel']),(360,1,30))
        self.assertEqual(r['m']['tradePeak'],{'钳工':1})

    def test_night(self):
        """禁夜自动顺延，允许时按夜间与加班分别记账"""
        d=s.case([s.order(steps=[s.step(duration=120,split=False)])],
                 [s.worker('W',[[1320,1380],[1800,1920]],overtime=[[1380,1440]])],
                 begin=1320,window=600,allow_night=False)
        r,_=chosen(d)
        self.assertEqual(r['rows'][0]['begin'],1800)
        d['plans'][0]['allow_night']=True
        r,_=chosen(d)
        self.assertEqual((r['rows'][0]['begin'],r['m']['night'],r['m']['overtime']),(1320,120,60))

    def test_rolling(self):
        """午夜不能清零，足休息重置本轮，滚动上限继续独立生效"""
        d=s.case([s.order(steps=[s.step(duration=120,split=False)])],
                 [s.worker('W',[[1080,2100]])],begin=1440,window=120)
        d['events']=[dict(kind='work',order='日修',step='前序',worker='W',trade='钳工',
             plant='热轧',unit='精轧',equipment='设备-A',begin=1080,finish=1410,locked=True)]
        d['rules'].update(max_work=360,rolling=420)
        self.assertFalse(solve(d)['options'])
        d['plans'][0]['begin']=1890
        self.assertFalse(solve(d)['options'])
        d['rules']['rolling']=450
        r,c=chosen(d)
        self.assertEqual((c['workers']['W']['peak_24'],c['workers']['W']['peak_round']),(450,330))

    def test_flex(self):
        """两班模板、三班模板和授权平移，个人指定优先"""
        d=s.case([s.order()],[s.worker('W',roster86=['早','晚'],shift_flex={'earlier':30,'step':30})],window=120)
        d['shift_templates86']={'早':[[510,990]],'晚':[[990,60]]}
        r,c=chosen(d)
        self.assertEqual((r['m']['shifts']['W'],c['workers']['W']['shift_offset']),('早',-30))
        d['workers'][0]['shift']='晚'
        self.assertFalse(solve(d)['options'])
        self.assertEqual(windows([[1320,360]],0,2),[[1320,1800],[2760,3240]])
        d=s.annual(2)
        d['workers'][0]['shift']='中'
        r,c=chosen(d)
        self.assertEqual(c['workers']['W01']['shift'],'中')
        self.assertTrue(all(e['begin']%1440>=930 for e in c['events'] if e['worker']=='W01'))

    def test_wait(self):
        """允许插入待命，净待命与施工各记一次"""
        d=daily.base(w=1)
        d['events']=[daily.daily(480,630,'wait',same=True)]
        d['rules']['max_work']=150
        r,c=chosen(d)
        self.assertEqual((r['rows'][0]['begin'],r['m']['wait'],c['workers']['W1']['peak_round']),(510,120,150))
        self.assertTrue(any(x['wait'] for x in c['curves']))
        d['rules']['max_work']=120
        self.assertFalse(solve(d)['options'])

    def test_return(self):
        """不修改锁定日修，另行计入回程费时"""
        d=daily.base(w=1)
        d['events']=[daily.daily(630,690)]
        r,c=chosen(d)
        self.assertEqual((r['m']['travel'],r['rows'][0]['begin']),(60,510))
        self.assertEqual([(e['begin'],e['finish']) for e in c['events'] if e.get('locked') and e['kind']=='work'],[(630,690)])

    def test_brief(self):
        """有交底标志时默认半小时，同组实际参与人员只合并一次"""
        d=daily.base(n=2)
        for o in d['plans'][0]['orders']:
            o.pop('briefing',None)
            o['has_briefing']=True
        d['tick']=15
        r,c=chosen(d)
        self.assertEqual((len(r['briefings']),r['m']['brief']),(1,60))
        self.assertEqual(set(r['briefings'][0]['workers']),{w for a in r['rows'] for w in a['crew']['钳工']})
        self.assertEqual(r['briefings'][0]['begin'],510)

    def test_mutex(self):
        """同设备默认并行，配置干涉后自动错开"""
        d=daily.base(n=2)
        daily.order(d,1)['equipment']='E0'
        self.assertEqual(len({a['begin'] for a in chosen(d)[0]['rows']}),1)
        d['plans'][0]['mutex']=[['A','B']]
        self.assertEqual(len({a['begin'] for a in chosen(d)[0]['rows']}),2)


    def test_early(self):
        """提前完成整体和局部工序不占窗口"""
        d=daily.base(n=3)
        daily.order(d)['pre_completed']=True
        daily.order(d,1)['steps']=[daily.task('准备',1,2,90,pre_completed=True),daily.task('正式',2,3)]
        r,c=chosen(d)
        self.assertEqual((len(r['rows']),r['m']['work'],r['m']['stop']),(2,60,90))
        self.assertNotIn('准备',[x['step'] for x in r['rows']])

    def test_temporary(self):
        """跨班组临时补交底只复用已确认准备段，不重复扣时"""
        d=daily.base(w=2)
        o=daily.order(d)
        o.update(briefing=30)
        o['steps'][0]['crew']={'钳工':2}
        d['workers'][1]['team']='二班'
        d['temporary_transfers']=[dict(worker='W2',order='A',plan='J1',team=o['team'],from_team='二班',preparation_event='E1')]
        d['events']=[dict(worker='W2',plant='冷轧',unit='酸轧',equipment='E0',kind='work',begin=510,finish=540,
                     trade='钳工',event_id='E1',order='准备',step='临时准备',purpose='arrival_preparation',locked=True)]
        r,c=chosen(d)
        self.assertEqual((r['briefings'][0]['workers'],r['m']['brief']),(['W1'],30))
        d['events']=[]
        with self.assertRaises(ValueError):
            solve(d)

    def test_priority(self):
        """保留必做和前置，允许管理组调整其他项目再测"""
        d=s.optional()
        stamp=v.stamp(d)
        self.assertFalse(solve(d)['options'])
        x=recommend(d)
        self.assertEqual((x['suggested'],x['required']),(['C'],['A','B']))
        self.assertEqual(recommend(d,keep=['C'])['suggested'],['D'])
        self.assertEqual(recommend(d,drop=['D'])['suggested'],['D'])
        with self.assertRaises(ValueError):
            recommend(d,drop=['B'])
        self.assertEqual(v.stamp(d),stamp)

    def test_thresholds(self):
        """三个优先级范围、人员增援、两档工期缺口"""
        d=s.gap_input()
        stamp=v.stamp(d)
        x=shortage(d)['tiers']
        self.assertEqual([a['normal']['extension'] for a in x],[0,60,120])
        self.assertEqual([a['support']['primary']['added'] for a in x],[0,1,2])
        self.assertEqual([a['support']['primary']['added_minutes'] for a in x],[0,60,120])
        z=x[2]['support']['support_intervals']
        self.assertEqual([(p[0]['begin'],p[0]['finish']) for p in z.values()],[(480,540)]*2)
        self.assertEqual(v.stamp(d),stamp)
        d['workers'][0].update(normal=[[0,60],[120,240]],available=[[0,60],[120,240]],extra=[[60,120]])
        d['gap_options']['max_window']=240
        a=shortage(d)['tiers'][-1]
        self.assertGreater(a['normal']['extension'],a['adjusted']['extension'])

    def test_support_again(self):
        """单一工种模拟人不得并发兼岗，可连续参与两单"""
        d=s.gap_input()
        d.update(window=120)
        d['orders']=d['orders'][:2]
        d['workers'][0].update(trades={'电工':1},main='电工')
        d['gap_options'].update(support_limit=2)
        x=shortage(d)['tiers'][-1]['support']
        self.assertEqual(x['primary']['added'],1)
        self.assertEqual(len(next(iter(x['support_intervals'].values()))),2)

    def test_units(self):
        """机组优先保障、禁移、限移和转场，移动建议不写回"""
        from decide86 import coordinate
        d=s.case([s.order()],[s.worker('W',[[420,960]])],window=120)
        p=d['plans'][0]
        p.update(immovable=True,key_unit=True)
        d['plans'].append(dict(p,unit='卷取',plan='P2',orders=[s.order('B')],immovable=False,key_unit=False,
                               allowed_windows=[[480,810]]))
        stamp=v.stamp(d)
        q=coordinate(d,offsets={'P1':[180],'P2':[120,150,240]})
        self.assertEqual([a['offset'] for a in q['options']],[150])
        self.assertEqual(len(q['skipped']),3)
        self.assertFalse(q['write_back'])
        self.assertEqual(v.stamp(d),stamp)
        for p in d['plans']:
            p['window']=300
        d['plans'][0]['key_unit']=False
        d['plans'][1]['key_unit']=True
        r,_=chosen(d)
        self.assertEqual(r['rows'][0]['order'],'B')

    def test_choices(self):
        """历史复验、主目标容差、单价排序与借调上限"""
        d=s.relief()
        r,_=chosen(d)
        q=solve(d,history=[r],prices={'loan':3},weights={'changes':32},tolerance=30)
        self.assertEqual(q['options'][0]['phase'],'历史复验')
        self.assertTrue({'balanced','fast','cost','overtime'}<=q['choices'].keys())
        self.assertEqual(q['estimates'][q['choices']['cost']],3)
        self.assertFalse(solve(d,history=[r],cap=0)['options'])
        d['workers'][2]['dispatchable']=False
        self.assertFalse(solve(d,history=[r])['options'])

    def test_priority_pressure(self):
        """同类人员之间优先低负荷，输出实际占用曲线"""
        d=daily.base(n=2,w=2)
        d['balance_version']=2
        daily.order(d,1)['steps'][0]['earliest']=600
        r,c=chosen(d)
        self.assertEqual(r['m']['people'],2)
        self.assertTrue(all({'construction','occupied','wait','transfer'}<=k.keys() for k in c['curves']))
        self.assertEqual(r['m']['tradePeak']['钳工'],1)


    def test_donor(self):
        """同一调出方先锁原安排，再比较内部调整，原项目仍按时"""
        from decide86 import support
        d=daily.base(n=2,w=2,span=90)
        daily.order(d,1).update(company='检修二部',team='三班')
        d['workers'][0].update(company='检修二部',main='电工',trades={'电工':2,'钳工':2})
        d['workers'][1].update(company='检修二部')
        daily.order(d)['steps'][0]['crew']={'电工':1}
        original=[dict(order='B',step='拆卸',begin=510,finish=540,crew={'钳工':['W1']})]
        y=support(d,original=original)
        self.assertEqual(y['preferred'],'internal')
        r=y['internal']['options'][0]
        self.assertEqual((r['m']['loans'],r['m']['revised']),(1,1))
        self.assertEqual(set(x['order'] for x in r['rows']),{'A','B'})
        original[0]['crew']={'钳工':['W2']}
        self.assertEqual(support(d,original=original)['preferred'],'direct')

    def test_repair(self):
        """改动一张只重排该单，旧工人不可用时自动脱离历史"""
        from decide86 import repair
        d=daily.base(n=2,w=2)
        a,_=chosen(d)
        new=deepcopy(d)
        daily.order(new,1)['steps'][0]['minutes']=60
        x=repair(new,previous=d,roster=a)
        self.assertEqual(x['reused'],['A'])
        wid=next(r for r in a['rows'] if r['order']=='A')['crew']['钳工'][0]
        next(w for w in new['workers'] if w['id']==wid)['unavailable']=[[480,720]]
        x=repair(new,previous=d,roster=a)
        self.assertEqual((x['reused'],x['trial']['status']),([],'feasible'))
        new['stage']='executing'
        with self.assertRaises(ValueError):
            solve(new)

    def test_tolerance(self):
        """给定容差可选少借调，容差为零时只能保留最短工期"""
        d=daily.base(n=2,w=2,span=180)
        d['workers'][1]['company']='检修二部'
        daily.order(d,1)['equipment']=daily.order(d)['equipment']
        for minutes,loans in [(0,1),(30,0)]:
            z=solve(d,tolerance=minutes,weights={'loans':1000})
            best={x['id']:x['m'] for x in z['options']}
            a,b=best[z['choices']['fast']],best[z['choices']['balanced']]
            self.assertLessEqual(b['stop'],a['stop']+minutes)
            self.assertEqual(b['loans'],loans)


    def test_emergency(self):
        """指定抢修占用先测算延期，再试停机延长，不动实单"""
        from decide86 import interruption
        d=s.case([s.order()],[s.worker('W',[[480,810]])],window=120)
        actual=v.stamp(d)
        assign=[dict(order='R',step='处置',worker='W',begin=480,finish=540,trade='钳工',
                     plant='热轧',unit='精轧',equipment='设备-A')]
        q=interruption(d,assignment=assign,max_extension=120)
        self.assertEqual(q['extension'],60)
        self.assertEqual(v.stamp(d),actual)
        self.assertEqual(interruption(d,assignment=assign,max_extension=90,scanned=['A'])['status'],'review')
        d['plans'][0]['allowed_windows']=[[480,600]]
        self.assertIsNone(interruption(d,assignment=assign,max_extension=120)['extension'])


    def test_split_penalty(self):
        """在允许的30分钟容差内，采用拆分罚分可换取完整施工"""
        d=s.case([s.order(steps=[s.step(duration=180,split=True,change=False)])],
                 [s.worker('W1',[[480,570],[600,690]]),s.worker('W2',[[540,720]])],window=240)
        def row(w,a,b):
            return dict(order='A',step='主作业',crew={'钳工':[w]},begin=a,finish=b)
        h=[dict(rows=[row('W1',480,570),row('W1',600,690)],briefings=[]),
           dict(rows=[row('W2',540,720)],briefings=[])]
        for penalty,expected in [(0,1),(20,0)]:
            ans=solve(d,history=h,tolerance=30,weights={'splits':penalty})
            m=next(r['m'] for r in ans['options'] if r['id']==ans['choices']['balanced'])
            self.assertEqual(m['splits'],expected)
            self.assertEqual(m['work'],180)
