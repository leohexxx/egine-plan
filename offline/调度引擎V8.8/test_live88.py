"""Daily/urgent dispatch acceptance including failures, old cases and counterfeit schedules."""
import unittest
import csv,json
from copy import deepcopy
from pathlib import Path
from bridge88 import E,v
import live88 as live
import test_live87 as old

def locked_group():
    d,q=live.demo()
    d['events'][-1]['locked']=True
    return d,q

def meeting():
    d,q=live.demo()
    q['assignment'][0].update(begin=600,finish=690)
    for s in d['events'][:3]:s['split']=False
    return d,q

def whole():
    d,q=live.demo()
    for s in d['events'][:3]:
        s.update(change=False)
    q['assignment'][0].update(finish=630)
    return d,q

def two_urgent():
    d,q=live.demo()
    t=q.pop('assignment')[0]
    q['demand']=dict(t,crew={'钳工':2},finish=630)
    del q['demand']['trade'],q['demand']['worker']
    return d,q

def late():
    d=old.daily()
    d['plans'][0]['window']=180
    d['actual_rows'][0]['begin']=510
    return d,dict(snapshot_confirmed=True)

def booked():
    d=old.daily()
    r=d['events'][0]
    r.update(begin=540,finish=600,latest_finish=660)
    d.update(now=480,actual_rows=[])
    return d,dict(snapshot_confirmed=True)


class Multi(unittest.TestCase):
    def call(self,d,q,ok=True):
        start=deepcopy((d,q))
        r=live.run(d,q)
        self.assertEqual(start,(d,q))
        self.assertTrue(r['read_only'] and r['management_confirmation'] and not r['write_back'])
        self.assertEqual(r['verified'],ok)
        if ok:
            self.assertEqual(r['status'],'proposal')
            self.assertTrue(live.audit(d,q,json.loads(json.dumps(r))))
            self.assertEqual(r['daily_summary']['labor'],r['daily_summary']['confirmed']+r['daily_summary']['remaining'])
        else:
            self.assertIn(r['status'],('unknown','review'))
            self.assertNotIn('daily_changes',r)
        return r

    def test_fork_join(self):
        d,q=live.demo()
        r=self.call(d,q)
        self.assertEqual(r['daily_summary'],dict(orders=3,steps=4,adjusted=4,replacements=1,confirmed=270,
                         remaining=390,labor=660,original_finish=750,finish=780))
        self.assertEqual(r['finish_delta'],{'P1':0})
        a,b,c,z=r['daily_steps']
        self.assertEqual(a['planned'],[[480,570],[600,690]])
        self.assertEqual(a['after'],['F03','F02','H01'])
        self.assertEqual((b['planned'],c['planned'],z['planned']),([[690,750]],[[690,720]],[[750,780]]))
        self.assertEqual([(s['worker'],s['begin'],s['finish']) for s in r['transfer']],[('F03',570,600)])

    def test_lag(self):
        d,q=live.demo()
        d['events'][4]['latest_finish']=780
        d['events'][4]['mutex']=[dict(order='D1',step='尺寸复测')]
        self.assertEqual(self.call(d,q,False)['status'],'review')
        del d['events'][4]['mutex']
        d['daily_edges']=[dict(**{'from':'D1'},end='对中焊接',to='D2',start='焊缝检查',lag=30)]
        self.assertEqual(self.call(d,q,False)['status'],'review')
        d['daily_edges']=[dict(**{'from':'D2'},end='焊缝检查',to='D3',start='校准交验',lag=30)]
        self.call(d,q)

    def test_whole(self):
        r=self.call(*whole())
        self.assertEqual(r['daily_steps'][0]['planned'],[[480,570],[630,720]])
        self.assertEqual(r['daily_summary']['replacements'],0)
        self.assertEqual(r['daily_summary']['finish'],810)

    def test_nonstop(self):
        d,q=meeting()
        r=self.call(d,q)
        self.assertEqual(r['daily_steps'][0]['planned'],[[480,600],[600,660]])
        self.assertEqual(r['daily_summary']['finish'],750)
        q['assignment'][0].update(begin=570)
        self.call(d,q,False)

    def test_unverified(self):
        for a in [None,540,600]:
            d,q=live.demo()
            d['events'][1]['actual_through']=a
            self.assertEqual(self.call(d,q,False)['status'],'review')

    def test_demand(self):
        r=self.call(*two_urgent())
        self.assertEqual(len({s['worker'] for s in r['assignment']}),2)
        self.assertTrue(all(s['trade']=='钳工' for s in r['assignment']))

    def test_incomplete(self):
        d,q=live.demo()
        d['events'].pop(1)
        self.assertEqual(self.call(d,q,False)['status'],'review')
        d,q=live.demo()
        d['events'][1]['trade']='焊工'
        self.call(d,q,False)
        d,q=live.demo()
        d['events'][2]['finish']=630
        self.call(d,q,False)

    def test_qualification(self):
        for change in [dict(trades={'焊工':3}),dict(trades={'钳工':1}),dict(validity={'钳工':[[0,660]]}),
                dict(reserve=True),dict(dispatchable=False),dict(normal=[[630,930]])]:
            d,q=live.demo()
            d['events'][0]['minimum_grade']={'钳工':2}
            d['workers'][3].update(change)
            self.call(d,q,False)
        d,q=live.demo()
        d['events'][0]['certificates']={'钳工':['登高']}
        d['workers'][1]['certificates']={'登高':[[480,900]]}
        self.call(d,q,False)
        d['workers'][3]['certificates']={'登高':[[480,900]]}
        self.call(d,q)

    def test_locked(self):
        self.call(*locked_group(),False)
        for mode in ('workers','order','time'):
            d,q=live.demo()
            d['events'][1].update(lock_scope=mode)
            self.call(d,q,False)
        d,q=live.demo()
        self.call(d,dict(q,locked=['D2']),False)
        d['events'][2]['locked']=True
        self.call(d,q,False)
        d,q=live.demo()
        d['events'][-1]['latest_finish']=750
        self.call(d,q,False)
        d,q=live.demo()
        d['events'][2]['movable']=False
        self.call(d,q,False)

    def test_bad_graph(self):
        d,q=live.demo()
        d['events'][-1]['requires'][0]['node']=999
        self.call(d,q,False)
        d,q=live.demo()
        d['events'][-1]['successors']=['D1']
        self.call(d,q,False)
        d,q=live.demo()
        d['events'][-1]['requires']=['D404']
        self.call(d,q,False)
        d,q=live.demo()
        d['events'][-1]['requires']=['D1','D2']
        self.call(d,q)

    def test_min_and_hours(self):
        d,q=live.demo()
        d['min_segment']=120
        self.call(d,q,False)
        for name in ('max_work','rolling'):
            d,q=live.demo()
            d['events'].append(dict(worker='F03',kind='busy',order='培训',step='培训',plant='热轧',
                                   unit='精轧',equipment='设备-D',begin=330,finish=540))
            d['workers'][3]['normal']=[[330,1100]]
            d['rules'][name]=270
            self.call(d,q,False)
            d['rules'][name]=360
            self.call(d,q)

    def test_no_urgency(self):
        d,q=live.demo()
        r=self.call(d,dict(snapshot_confirmed=True))
        self.assertEqual(r['daily_summary']['adjusted'],0)
        self.assertEqual(r['daily_changes'],[])

    def test_delayed_shutdown(self):
        r=self.call(*late())
        self.assertEqual(r['daily_steps'][0]['planned'],[[600,660]])

    def test_cross_plant(self):
        d,q=live.demo()
        q['assignment'][0]['plant']='外厂'
        self.call(d,q,False)
        q['assignment'][0].update(begin=630,finish=750)
        r=self.call(d,q)
        self.assertTrue(any(x['worker']=='F01' and x['finish']-x['begin']==60 for x in r['transfer']))

    def test_legacy(self):
        for d in [old.crew_daily(),old.daily()]:
            self.call(d,dict(assignment=[old.urgent()],snapshot_confirmed=True))
        for d,q in [old.live.demo(),old.external_case()]:
            r=live.run(d,q)
            self.assertTrue(live.audit(d,q,r))
            self.assertEqual(r['extension'],{'P1':60,'P2':0})

    def test_existing_conflict(self):
        d,q=booked()
        r=self.call(d,q)
        self.assertEqual(r['daily_steps'][0]['planned'],[[570,630]])
        self.assertEqual(r['finish_delta'],{'P1':0})
        self.assertTrue(r['staged_daily'])
        d['events'][0]['locked']=True
        self.call(d,q,False)

    def test_free_first(self):
        d,q=two_urgent()
        q['demand']['crew']['钳工']=1
        r=self.call(d,q)
        self.assertEqual(r['assignment'][0]['worker'],'F03')
        self.assertEqual(r['daily_summary']['adjusted'],0)

    def test_attacks(self):
        d,q=live.demo()
        orig=self.call(d,q)
        for change in [
            lambda x:x['daily_steps'][-1]['planned'][0].__setitem__(0,720),
            lambda x:x['daily_summary'].update(remaining=300),
            lambda x:x['daily_changes'][1]['retained'].update(finish=540),
            lambda x:x['shadow_input']['events'].pop(0),
            lambda x:x['shadow_input']['rules'].update(max_work=630),
            lambda x:x['assignment'][0].update(finish=660),
            lambda x:x['transfer'].pop(0),
            lambda x:x['remaining'].pop(0),
            lambda x:x.update(management_confirmation=False),
            lambda x:x['finish_delta'].update(P1=60),
            lambda x:x.pop('daily_summary'),
            lambda x:x['daily_changes'][0]['after'].update(worker='F01'),
            lambda x:x['daily_changes'][0]['after'].update(handover=False),
            lambda x:x['daily_changes'][1]['after'].update(begin=630),
            lambda x:x['daily_changes'].pop(-1),
            lambda x:x['rows'][0].update(begin=510)]:
            r=deepcopy(orig)
            change(r)
            with self.assertRaises(ValueError):live.audit(d,q,r)

SCENES={'多人在施与关联日修':live.demo,'不可中断单岗接替':meeting,'禁换人整组续作':whole,
        '双岗位抢修':two_urgent,'定修延误挪日修':late,'已排日修与定修冲突':booked,'后继锁定不能移动':locked_group}


def replay():
    for label,fn in SCENES.items():
        blob=v.read(E/'动态'/(label+'.json'))
        d,q=fn()
        assert d==blob['case'] and q==blob['request']
        result=blob['result']
        fresh=live.run(d,q)
        assert fresh['status']==result['status']
        if label!='后继锁定不能移动':
            assert live.audit(d,q,result)
            for f in ['daily_steps','daily_summary','remaining','assignment','extension','metrics','staged_daily']:
                assert result[f]==fresh[f]
        else:assert result['status']=='unknown' and not result['verified']
    return len(SCENES)


def build():
    path=E/'动态'
    path.mkdir(exist_ok=True,parents=True)
    table=[['场景','状态','原定修复机分','调整后复机分','日修单数','工序数','变化工序','更换岗位',
            '实绩人分','剩余人分','合计人分','日修原完工分','日修新完工分','管理确认','写回']]
    details=[['场景','单号','工序','原区间','试算时段','岗位','原人员','末段人员','完工推迟分','施工人分','前置及最小间隔分']]
    for label,fn in SCENES.items():
        d,q=fn()
        result=live.run(d,q)
        v.save(path/(label+'.json'),dict(case=d,request=q,result=result))
        totals=result.get('daily_summary',{})
        def finish(z):return result.get(z,{}).get('resume',{}).get('P1','')
        table.append([label,result['status'],finish('original'),finish('metrics')]+
                     [totals.get(k,'') for k in ['orders','steps','adjusted','replacements','confirmed','remaining','labor','original_finish','finish']]+
                     [result['management_confirmation'],result['write_back']])
        def span(pair):return '–'.join('%02d:%02d'%divmod(x,60) for x in pair)
        for s in result.get('daily_steps',[]):
            deps=[f"{z['order']}/{z['step']} +{z['lag']}" for z in s['depends']]
            details.append([label,s['order'],s['step'],span(s['before']),'、'.join(map(span,s['planned'])),
                '、'.join(s['trades']),'、'.join(s['crew']),'、'.join(s['after']),s['delay'],s['labor'],'、'.join(deps)])
    for filename,lines in [('动态验收.csv',table),('日修工序明细.csv',details)]:
        with (path/filename).open('w',encoding='utf-8-sig',newline='') as f:
            csv.writer(f,lineterminator='\n').writerows(lines)
    print('动态场景复核',replay())


if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Multi)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():raise SystemExit(1)
    build()
