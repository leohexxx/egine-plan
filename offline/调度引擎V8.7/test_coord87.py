from copy import deepcopy
from pathlib import Path
import tempfile, unittest
from bridge87 import v,engine86
from samples86 import worker,step,order,case
import windows87 as w
from links87 import Catalog,run
from curves87 import profile


def tiny():
    return case([order('A',[step('拆卸',60)]),order('B',[step('检测',60)])],
                [worker('W1',[[420,1320]]),worker('W2',[[420,1320]])],window=240)


def two():
    d=tiny()
    d['workers']=d['workers'][:1]
    p=d['plans'][0]
    p['window']=60
    b=p['orders'].pop()
    d['plans'].append(dict(p,plan='P2',unit='卷取',orders=[b]))
    return d


class Windows(unittest.TestCase):
    def test_multi(self):
        """同一焊工四线错峰，三台必须联合移动"""
        d,req=w.demo()
        original=v.stamp(d)
        r=w.run(d,req)
        self.assertEqual(v.stamp(d),original)
        self.assertEqual(r['mandatory_pressure']['capacity'],60)
        self.assertEqual(r['mandatory_pressure']['required'],240)
        self.assertGreaterEqual(len(r['options']),2)
        for z in r['options']:
            self.assertEqual(z['changes']['J1'],(0,0))
            self.assertEqual(z['adjusted'],3)
            self.assertEqual((z['m']['count'],z['m']['travel'],z['m']['work']),(16,90,960))
            self.assertEqual((z['m']['loans'],z['m']['people']),(1,13))
            m,c,_=engine86.audit(w.changed(d,z['changes']),z['rows'],z['briefings'])
            self.assertEqual(z['m'],m)
            self.assertEqual(sum(x['work'] for x in z['planRows']),m['work'])
            self.assertTrue(all(x['slack']>=0 for x in z['planRows']))

    def test_skip(self):
        d=two()
        d['plans'][1]['orders'][0]['priority']='P2'
        z=w.run(d,{})
        self.assertEqual(z['grids'],0)
        self.assertEqual(z['options'][0]['m']['postponed'],['B'])
        self.assertEqual(w.run(d,{'fixed':True,'horizon':90})['options'][0]['m']['postponed'],[])

    def test_protect(self):
        d=two()
        d['plans'][1]['key_unit']=True
        z=w.run(d,{'horizon':90,'limit':5})
        self.assertEqual(z['options'][0]['changes']['P2'],(0,0))
        self.assertTrue(any(o['keyChanges'] for o in z['options']))
        d['plans'][1]['key_unit']=False
        z=w.run(d,{'horizon':90,'impact':{'P1':{'fixed':200},'P2':{'early':3}}})
        self.assertEqual(z['options'][0]['changes']['P2'],(90,0))

    def test_external(self):
        d=two()
        p,q=d['plans']
        p['immovable']=True
        s=dict(plan='P2',source='生产',status='confirmed',version=1,hard=True,locked=True)
        d['external']=dict(sources=['生产'],records=[dict(s,plan='P1'),s])
        self.assertFalse(w.run(d,{'horizon':150})['options'])
        s.update(locked=False,offset_range=[-60,60])
        self.assertFalse(w.run(d,{'horizon':150})['options'])
        s.update(offset_range=[0,150])
        d['proposals']=[120]
        r=w.run(d,{})
        self.assertEqual([z['changes']['P2'] for z in r['options']],[(120,0)])
        self.assertTrue(r['options'][0]['external']['ok'])
        s.update(forbidden_windows=[[630,690]])
        self.assertFalse(w.run(d,{})['options'])
        d['now']=510
        self.assertEqual(w.run(d,{})['status'],'review')

    def test_same_unit(self):
        d=two()
        p,q=d['plans']
        q['unit']=p['unit']
        p['immovable']=True
        q['begin']=540
        d['workers'].append(worker('W2',[[420,1320]]))
        r=w.run(d,{'horizon':60,'compare_moves':True})
        self.assertTrue(r['options'])
        self.assertTrue(all(x['changes']['P2'][0]>=0 for x in r['options']))

    def test_bounds(self):
        d=two()
        p,q=d['plans']
        p.update(immovable=True)
        q.update(offset_range=[-60,150],allowed_windows=[[480,630]])
        a=w.run(d,{})
        self.assertEqual(len(a['options']),1)
        self.assertEqual(a['options'][0]['changes']['P2'],(90,0))
        q['immovable']=True
        self.assertEqual(w.run(d,{})['status'],'unknown')
        q['allowed_windows']=[[550,650]]
        self.assertEqual(w.run(d,{})['status'],'review')

    def test_extension(self):
        d=two()
        p,q=d['plans']
        p['immovable']=True
        q.update(offset_range=[0,0],max_extend=90)
        a=w.run(d,{})
        self.assertEqual(a['options'][0]['extended'],90)
        self.assertEqual(a['options'][0]['adjusted'],1)
        self.assertEqual(a['options'][0]['changes']['P2'],(0,90))
        q['no_extend']=True
        self.assertFalse(w.run(d,{})['options'])

    def test_safety(self):
        d=two()
        for bad in [{'seconds':0},{'impact':{'P1':{'late':-1}}},{'limit':0},{'max_trials':True},{'horizon':-1}]:
            with self.assertRaises(ValueError):w.run(d,bad)
        d['plans'][1].update(immovable=True)
        z=w.run(d,{'max_trials':1})
        self.assertEqual(z['status'],'unknown')
        self.assertFalse(z['grid_exhausted'])
        d['stage']='executing'
        with self.assertRaises(ValueError):w.run(d)

    def test_relative(self):
        d=two()
        s=d['plans'][0]['orders'][0]['steps'][0]
        s['start_after_stop']=30
        z=w.changed(d,{'P1':(90,30),'P2':(0,0)})
        self.assertEqual(z['plans'][0]['orders'][0]['steps'][0]['earliest'],600)
        s['earliest']=480
        with self.assertRaises(ValueError):w.changed(d,{'P1':(90,30),'P2':(0,0)})


class Links(unittest.TestCase):
    def setUp(self):
        box=tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.path=Path(box.name)/'标准.sqlite'
        self.roles=dict(source='验收名单',inspectors=['点检甲'],releasers=['组长乙'])
        self.c=Catalog(self.path,self.roles)
        self.d=tiny()

    def propose(self,**kw):
        arg=dict(plan='P1',author='点检甲',reason='拆卸后方能检测',source='标准-A',target='标准-B',node=2,at=1)
        arg.update(kw)
        return self.c.propose(self.d,**arg)

    def test_local(self):
        a=run(self.d,dict(plan='P1',links=[dict(order='A',target='B',node=2,at=1)]),catalog=self.c)
        self.assertTrue(a['complete'])
        self.assertEqual(a['trial_result']['options'][0]['m']['stop'],120)
        self.assertEqual(self.c.apply(self.d,'P1'),(0,self.d))

    def test_version(self):
        t=self.propose()
        stale=self.propose()
        self.assertEqual(self.c.apply(self.d,'P1'),(0,self.d))
        with self.assertRaises(ValueError):
            self.c.decide(self.d,'P1',t,'点检甲',True)
        self.c.decide(self.d,'P1',t,'组长乙',True)
        with self.assertRaises(ValueError):
            self.c.decide(self.d,'P1',stale,'组长乙',True)
        with self.assertRaises(ValueError):
            self.propose(source='标准-B',target='标准-A')
        d=deepcopy(self.d)
        p=d['plans'][0]
        p['plan']='P2'
        for o in p['orders']:o['id']+='2'
        count,after=Catalog(self.path,self.roles).apply(d,'P2')
        self.assertEqual(count,1)
        self.assertEqual(after['plans'][0]['orders'][1]['requires'][0]['order'],'A2')
        self.assertEqual(len(self.c.trail(d,'P2')),3)
        p['orders'][0]['version']='新'
        with self.assertRaises(ValueError):self.c.apply(d,'P2')
        p['orders'].pop(0)
        with self.assertRaises(ValueError):self.c.apply(d,'P2')
        self.c.decide(self.d,'P1',self.propose(action='remove'),'组长乙',True)
        self.assertEqual(self.c.apply(self.d,'P1'),(2,self.d))

    def test_dual_role(self):
        self.c.roles['releasers'].append('点检甲')
        with self.assertRaises(ValueError):
            self.c.decide(self.d,'P1',self.propose(),'点检甲',True)
        self.d['plans'][0]['orders'][1]['requires']=[dict(order='A',node=2,at=1)]
        with self.assertRaises(ValueError):self.propose()

    def test_reject(self):
        self.c.decide(self.d,'P1',self.propose(),'组长乙',False)
        self.assertEqual(self.c.apply(self.d,'P1'),(0,self.d))
        with self.assertRaises(ValueError):self.propose(author='未授权')
        with self.assertRaises(ValueError):self.propose(node=99)


class Curves(unittest.TestCase):
    def test_wait(self):
        d=tiny()
        d['plans'][0]['orders']=d['plans'][0]['orders'][:1]
        d['events']=[dict(worker='W1',order='待命',step='等候',kind='wait',begin=450,finish=660,plant='热轧',unit='精轧',equipment='设备-A')]
        r=engine86.solve(d)['options'][0]
        _,clock,_=engine86.audit(d,r['rows'],r['briefings'])
        y=profile(clock,2)
        self.assertEqual(y['totals']['wait'],150)
        self.assertEqual(y['tradePeak'],{'钳工':1})
        self.assertTrue(all(t['occupied']+t['wait']==t['onsite'] for t in y['periods']))
        clock['events'].append(clock['events'][0])
        with self.assertRaises(ValueError):profile(clock,2)
