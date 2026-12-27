"""Closed-form micro cases, counterexamples and economic ranking tests."""
import unittest
from copy import deepcopy
from engine85 import sample,solve,audit,v,choose,cost
from history85 import matches

def tiny(local=1,size=4):
    d=sample(100)
    d['events']=[]
    d['workers']=d['workers'][:5]
    for i,w in enumerate(d['workers']):
        w.clear()
        w.update(id=f'W{i+1:03d}',company='检修一部' if i<local else '检修二部',
                 main='钳工',trades={'钳工':2},normal=[[0,1440]],overtime=[],history=[],validity={'钳工':[[0,1440]]})
    d['plans']=d['plans'][:size]
    for p in d['plans']:
        o=p['orders'][0]
        p.update(orders=[o],begin=480,window=90,delivery=30,restart=30)
        o.update(company='检修一部',team='检修一部作业组',briefing=0,requires=[],
                 steps=[dict(id='拆卸',start=1,end=2,minutes=30,crew={'钳工':1})])
    return d


def fast(d,**kwargs):
    result=solve(d,seconds=2,**kwargs)
    return next(r for r in result['options'] if r['id']==result['choices']['fast'])


class Capacity(unittest.TestCase):
    def test_staff_sensitivity(self):
        """同四台、同四个并发岗位，本单位每加一人就少借一人"""
        for i in range(5):
            d=tiny(i)
            for seed in [37,113]:
                z=fast(d,seed=seed)
                self.assertEqual((z['m']['loans'],z['m']['loanPeak'],z['m']['people']),(4-i,4-i,4))

    def test_scale_sensitivity(self):
        """一个本地岗位可用，二、三、四机组分别借一、二、三人"""
        for size in [2,3,4]:
            self.assertEqual(fast(tiny(1,size))['m']['loans'],size-1)

    def test_caps_and_preservation(self):
        """借调上限不足时禁止少排单或冒报无解"""
        d=tiny()
        for cap in range(3):
            z=solve(d,seconds=1,cap=cap)
            self.assertEqual((z['options'],z['status'],z['choices']),([], 'unknown',{}))
        self.assertEqual(fast(d,cap=3)['m']['count'],4)

    def test_qualified(self):
        """保驾及证书到期人员不能替代合格施工人"""
        d=tiny(4)
        for key,value in [('reserve',True),('validity',{'钳工':[[0,480]]}),('dispatchable',False)]:
            d['workers'][0][key]=value
            self.assertEqual(fast(d)['m']['borrowed'],['W005'])
            d=tiny(4)

    def test_fake_worker(self):
        """实排禁止以模拟人员补足人数"""
        d=tiny()
        d['workers'][0]['simulated']=True
        with self.assertRaisesRegex(ValueError,'模拟增援'):
            solve(d)

    def test_worker_unavailable(self):
        """扣掉局部可用时间后应重新匹配"""
        d=tiny(4)
        d['workers'][0]['normal']=[[0,510],[540,1440]]
        self.assertEqual(fast(d)['m']['loans'],1)

    def test_concurrency(self):
        """同一时刻的跨机组重复派工被拦截"""
        d=tiny()
        r=fast(d)
        r['rows'][0]['crew']=deepcopy(r['rows'][1]['crew'])
        with self.assertRaises(ValueError):
            audit(d,r)

    def test_mutation(self):
        """不得改动输入、原委托单或原工时"""
        d=tiny()
        stamp=v.stamp(d)
        r=fast(d)
        self.assertEqual(v.stamp(d),stamp)
        r['rows'].pop()
        with self.assertRaises(ValueError):
            audit(d,r)

    def test_history_limit(self):
        """过时的借调班表不能绕过人员上限和资质校验"""
        d=tiny()
        r=fast(d)
        self.assertFalse(solve(d,seconds=1,cap=2,history=[r])['options'])
        w=r['rows'][0]['crew']['钳工'][0]
        next(x for x in d['workers'] if x['id']==w)['dispatchable']=False
        z=solve(d,seconds=1,history=[r])
        self.assertTrue(z['options'])
        self.assertTrue(all(x['phase']!='历史复核' for x in z['options']))

    def test_history_source(self):
        """输入变化不套用原有案例库"""
        d=sample(100)
        self.assertIsNotNone(next(matches(d),None))
        d['workers'][0]['reserve']=True
        self.assertIsNone(next(matches(d),None))

    def test_dependency(self):
        """补充搭接改变开工顺序并按实际依赖更新下界"""
        d=tiny(2,2)
        a,b=[p['orders'][0]['id'] for p in d['plans']]
        edge=dict(from_=a,end='拆卸',to=b,start='拆卸')
        edge['from']=edge.pop('from_')
        with self.assertRaises(ValueError):
            solve(d,edges=[edge])
        d['plans'][1]['window']+=30
        r=fast(d,edges=[edge])
        self.assertEqual((r['m']['stop'],r['m']['finish']),(210,600))
        with self.assertRaises(ValueError):
            solve(d,edges=[edge,{**edge,'from':b,'to':a}])

    def test_no_guess(self):
        """无效输入和非法借调额度不可静默修改"""
        for cap in (True,-1,3.1):
            with self.assertRaises(ValueError):
                solve(tiny(),cap=cap)
        d=tiny()
        d['plans'][0]['orders'][0]['requires']=[dict(at=1,order='不存在',node=2)]
        with self.assertRaises(ValueError):
            solve(d)


class Economy(unittest.TestCase):
    def setUp(self):
        self.begins={'A':0,'B':0}
        self.rows=[dict(id=name,m=dict(loans=l,people=p,peak=1,stop=a+b,finish=max(a,b),
                       resume=dict(A=a,B=b),overtime=60,travel=30))
                   for name,l,p,a,b in [('自排',0,12,180,180),('折中',1,11,110,150),
                                        ('最快',4,10,120,120),('浪费',5,15,125,125)]]

    def test_recommendation(self):
        """无单价不给虚构的金额，并且分开推荐拐点和最短工期"""
        r=choose(self.rows,self.begins)
        self.assertEqual(r['curve'],['自排','折中','最快'])
        self.assertNotIn('浪费',r['frontier'])
        self.assertNotIn('cost',r['choices'])
        self.assertEqual(r['choices']['bend'],'折中')
        self.assertEqual(r['choices']['fast'],'最快')

    def test_cost(self):
        """不同计费口径应能得出三种不同推荐"""
        for prices,expected in [({'person':100},'最快'),({'loan':100},'自排'),({'stop':{'A':100}},'折中')]:
            self.assertEqual(choose(self.rows,self.begins,prices)['choices']['cost'],expected)
        self.assertEqual(cost(self.rows[1]['m'],dict(loan=10,person=1,overtime=2,travel=4,stop={'A':60}),self.begins),135)

    def test_prices_cannot_overrule_cap(self):
        """费用排序严格服从上限"""
        r=choose(self.rows,self.begins,dict(person=1),limit=1)
        self.assertEqual(r['choices']['cost'],'折中')
        self.assertEqual(set(r['estimates']),{'自排','折中'})

    def test_invalid_price(self):
        """拒绝非法单价和不存在的机组"""
        for field in [{'loan':-1},{'stop':{'C':1}},{'person':float('inf')},{'travel':True}]:
            with self.assertRaises(ValueError):
                choose(self.rows,self.begins,field)
        self.assertNotIn('cost',choose(self.rows,self.begins,dict(loan=0))['choices'])
