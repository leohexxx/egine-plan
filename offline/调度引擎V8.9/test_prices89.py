import unittest,random
from copy import deepcopy
from decimal import Decimal
from bridge89 import E,v,e
from prices89 import *
from local89 import run
from test_upper88 import sample


def tiny(name,people,ot,travel,loans,lh=0):
    return dict(id=name,m=dict(people=people,overtime=ot,travel=travel,loans=loans,loanWork=lh))


class Pricing(unittest.TestCase):
    def test_unpriced(self):
        a=compare([tiny('S27',2,0,0,1),tiny('X',1,30,60,0)],None)
        self.assertEqual((a['status'],a['recommended'],a['smallest']),('unpriced',None,'X'))
        self.assertNotIn('results',a)

    def test_missing_is_not_zero(self):
        for price in [-1,True,1.002,1000001,'nan',float('inf'),None,'',{}]:
            with self.assertRaises(ValueError):rates(dict(DEFAULT,person=price))
        for p in ({},dict(DEFAULT,unknown=5),dict(person=10,overtime=100,loan=20)):
            with self.assertRaises(ValueError):rates(p)
        self.assertEqual(rates(dict(person='0.10',travel=0,overtime=0,loan=0))['person'],10)

    def test_four_parts(self):
        a=tiny('S27',7,90,45,1,120)
        p=rates(dict(DEFAULT,loan_hour=8))
        self.assertEqual(yuan(score(a['m'],p)),'1118.50')
        self.assertEqual(yuan(30),'0.01')
        self.assertEqual(yuan(-30),'-0.01')
        self.assertEqual(yuan(-29),'0.00')

    def test_all_zero_tie(self):
        p=dict.fromkeys(FIELDS,0)
        a=compare([tiny('S27',4,15,0,0),tiny('X',5,0,0,0)],p)
        self.assertEqual(a['recommended'],'X')
        self.assertEqual(a['results'][0]['delta'],0)

    def test_crossover_exact_cent(self):
        r=[tiny('S27',10,0,0,0),tiny('X',9,60,0,0)]
        q=compare(r,dict(DEFAULT,person=60))
        self.assertEqual(q['recommended'],'S27')
        self.assertEqual(q['breaks']['person'][0]['max_fen'],6000)
        self.assertEqual(compare(r,dict(DEFAULT,person='60.01'))['recommended'],'X')
        self.assertEqual(compare(r,DEFAULT,'双限')['recommended'],'S27')

    def test_exhaustive_prices(self):
        rng=random.Random(18)
        rows=[tiny('S27' if i==0 else str(i),rng.randint(1,10),rng.randrange(100),rng.randrange(160),rng.randrange(3),rng.randrange(120)) for i in range(12)]
        rates0=dict.fromkeys(FIELDS,77)
        for k in FIELDS:
            z=sensitivity(rows,rates0,k)
            check=set(range(0,800,19))
            for h in z:check.update([h['min_fen'],h['max_fen']])
            for amount in check:
                target=next(h for h in z if h['min_fen']<=amount<=h['max_fen'])
                a=min(rows,key=lambda x:rank(x,dict(rates0,**{k:amount})))
                self.assertEqual(target['id'],a['id'])

    def test_loan_ceiling(self):
        r=[tiny('S27',7,10,10,1),tiny('B',2,5,4,2),tiny('D',4,0,12,1)]
        self.assertEqual([compare(r,DEFAULT,s)['recommended'] for s in SCOPES],['D','S27','B'])
        with self.assertRaises(ValueError):compare(r,DEFAULT,'自动放宽')
        with self.assertRaises(ValueError):compare([*r,r[-1]],DEFAULT)

    def test_budget_not_qualification(self):
        d,w=sample()
        d['workers'][0]['validity']={'钳工':[[480,540]]}
        d['workers'][1]['unavailable']=[[480,540]]
        z=run(d,w,w,dict(DEFAULT,person=1000000))
        self.assertNotIn(1,{r['m']['people'] for r in z['options']})

    def test_reassign(self):
        d,w=sample()
        stamp=v.stamp([d,w])
        a=run(d,w,w,DEFAULT)
        self.assertEqual(v.stamp([d,w]),stamp)
        self.assertEqual(a['options'][-1]['m']['people'],1)
        self.assertEqual(a['options'][-1]['m']['travel'],15)
        self.assertEqual(yuan(a['initial']-a['final']),'112.50')
        self.assertEqual(run(d,w,w,dict(DEFAULT,person=1))['status'],'unchanged')

    def test_reject_late_or_wrong(self):
        d,w=sample()
        bad=deepcopy(w)
        bad['rows'][-1].update(begin=600,finish=660)
        with self.assertRaises(ValueError):verified(d,w,[('Q','变更',bad)])
        with self.assertRaises(ValueError):verified(d,w,[('Q','变更',dict(w,m=dict(people=0)))])
        with self.assertRaises(ValueError):verified(d,w,[('Q','变更',dict(w,rows=w['rows'][:1]))])

    def test_one_borrower_two_jobs(self):
        d,w=sample()
        d['workers'][0]['company']='外部'
        w['rows'][1]['crew']['钳工']=['甲']
        m,rows=reconcile(d,w['rows'],[],1)
        self.assertEqual((m['loans'],m['loanWork'],m['people']),(1,120,1))
        self.assertEqual((rows['甲']['loanWork'],rows['甲']['travel']),(120,15))

    def test_overlap_and_locked_work(self):
        d,w=sample()
        w['rows'][1]['crew']['钳工']=['甲']
        d['workers'][0].update(normal=[[480,540]],overtime=[[360,480],[540,720]])
        d['events']=[dict(worker='甲',trade='钳工',order='日修',step='固定',kind='work',begin=360,finish=390,
                  plant='热轧',unit='精轧',equipment='设备-A',locked=True)]
        m,rows=reconcile(d,w['rows'],[],0)
        self.assertEqual((m['travel'],m['overtime'],rows['甲']['travel_overtime']),(15,75,15))
        self.assertEqual(yuan(score(m,rates(DEFAULT))),'202.50')
