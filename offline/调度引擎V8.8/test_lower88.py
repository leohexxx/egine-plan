"""Independent checks of path bounds, frozen-condition separation and misuse guards."""
from copy import deepcopy
from itertools import product
import unittest
from bridge88 import e,v
import lower88 as lo
from samples86 import case,order,worker,step


def pack(size=2,window=90,brief=0,equip='一号'):
    jobs=[dict(order('A'+str(j),[step('检修',30)],briefing=brief),equipment=equip) for j in range(size)]
    return case(jobs,[worker(str(i),[[420,1200]]) for i in range(size)],window=window)


def exhaustive(d):
    # Enumerate all timings and set partitions, including participants of the shared briefing.
    p=d['plans'][0]
    q=d['tick']
    briefing=p['orders'][0]['briefing']
    slots=range(480+briefing,480+p['window'],q)
    candidates=list(product(slots,range(len(d['workers']))))
    answer=None
    for assignment in product(candidates,repeat=len(p['orders'])):
        if len(set(assignment))!=len(assignment):continue
        people=sorted({str(k) for _,k in assignment})
        if answer and len(people)>=answer[0]:continue
        rows=[dict(begin=t,finish=t+q,crew={'钳工':[str(k)]},order=o['id'],step='检修')
              for o,(t,k) in zip(p['orders'],assignment)]
        meetings=[] if not briefing else [dict(plan='P1',team=p['orders'][0]['team'],workers=people,
                                              begin=480,finish=480+briefing)]
        try:m,_,_=e.audit(d,rows,meetings,fixed=True)
        except ValueError:continue
        answer=(m['people'],dict(rows=rows,briefings=meetings))
    return answer


class Bounds(unittest.TestCase):
    def test_enum(self):
        for n,b,w in [(3,0,60),(3,30,90),(3,30,120),(2,30,60),(2,0,60)]:
            d=pack(n,w,b)
            best,proof=exhaustive(d)
            got=lo.run(d,proof)
            self.assertEqual(got['lower'],best)
            self.assertEqual(got['status'],'optimal')
            self.assertLess(got['certificate']['prior'],got['certificate']['required'])

    def test_frozen_not_global(self):
        d=pack(2,90)
        d['plans'][0]['orders'][1]['equipment']='二号'
        rows=[dict(order='A'+str(i),step='检修',begin=480+i*30,finish=510+i*30,crew={'钳工':[str(i)]}) for i in (0,1)]
        r=lo.run(d,dict(rows=rows,briefings=[]))
        self.assertEqual((r['mandatory_peak'],r['frozen_lower'],r['lower']),(1,2,1))
        self.assertEqual(exhaustive(d)[0],1)

    def test_replay(self):
        d=pack()
        _,roster=exhaustive(d)
        a=lo.run(d,roster)
        self.assertEqual(a,lo.run(d,roster,certificate=a['certificate']))
        for key in ('individual','lower','prior','required','cap'):
            z=deepcopy(a['certificate'])
            z[key]+=1
            with self.assertRaises(ValueError):lo.run(d,roster,certificate=z)

    def test_two_plants(self):
        d=pack()
        p=d['plans'][0]
        b=p['orders'].pop()
        p['window']=30
        q=dict(p,plan='P2',plant='冷轧',unit='酸轧',orders=[b],begin=540)
        d['plans'].append(q)
        witness=dict(rows=[dict(order='A'+str(i),step='检修',begin=480+60*i,finish=510+60*i,crew={'钳工':[str(i)]}) for i in (0,1)],briefings=[])
        self.assertEqual(lo.run(d,witness)['lower'],2)
        q['window']=60
        self.assertEqual(lo.run(d,witness)['lower'],1)

    def test_grade_and_tight_bound(self):
        import exact87
        d=exact87.example(8)
        best=exact87.run(d,dict(fixed=True,seconds=5))
        self.assertEqual(best['status'],'optimal_on_grid')
        r=lo.run(d,best['witness'])
        self.assertEqual(r['lower'],best['witness']['m']['people'])
        self.assertEqual(r['lower'],2)

    def test_reject(self):
        d=pack()
        _,roster=exhaustive(d)
        with self.assertRaises(ValueError):lo.run(d,roster,dict(P1=510))
        d['plans'][0]['allow_split_briefing']=True
        with self.assertRaises(ValueError):lo.run(d,roster)
        d=pack()
        d['rules']['transfer'][1]=35
        with self.assertRaises(ValueError):lo.run(d,roster)
        d=pack()
        d['plans'][0]['window']=1400
        with self.assertRaises(ValueError):lo.run(d,roster)
