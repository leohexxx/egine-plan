"""Deterministic, synthetic examples on absolute minute clocks."""
from copy import deepcopy

def step(label='主作业',duration=120,crew=None,start=1,end=2,**kw):
    return dict(id=label,start=start,end=end,minutes=duration,crew={'钳工':1} if crew is None else crew,**kw)

def order(key='A',steps=None,company='一部',**kw):
    return dict(id=key,company=company,standard='标准-'+key,equipment='设备-'+key,
                priority='P0',team=company+'甲班',steps=steps or [step()],**kw)

def worker(key,normal=None,company='一部',trade='钳工',**kw):
    return dict(id=key,company=company,main=trade,trades={trade:2},history=[],
                **({'normal':normal} if normal is not None else {}),**kw)

def case(orders,workers,begin=480,window=600,**kw):
    p=dict(plan='P1',plant='热轧',unit='精轧',begin=begin,window=window,delivery=0,restart=0,
           orders=orders,allow_night=True)
    p.update(kw)
    return dict(tick=30,min_segment=90,workers=workers,events=[],plans=[p],
                rules=dict(max_work=600,rest=480,rolling=720,night=[[0,360],[1320,1440]],
                           transfer=[15,30,60],handover=30))

def relief():
    # A two-person continuous operation. One of the two fitters changes.
    return case([order('A',[step('连续对中',480,{'钳工':2},split=False,change=True,grades={'钳工':[2,1]})])],
                [worker('W01',[[480,960]]),worker('W02',[[480,720]]),
                 worker('W03',[[690,960]],'二部')],window=480)

def pause():
    return case([order('A',[step('更换轴承',270,split=True,change=False),
                             step('保温',120,{},2,3,kind='wait'),
                             step('复测',30,start=3,end=4)]),
                 order('B',[step('检查轴封',60,earliest=840,latest_finish=900)])],
                [worker('W01',[[480,600],[660,1020]])],window=540)

def annual(days=7):
    # Three daily crews. Each takes over at the work boundary, with prior travel.
    d=case([order('A',[step('连续监护',days*1440,split=False,change=True)]),
            order('B',[step('解体',120),step('工艺等待',1560,{},2,3,kind='wait'),
                       step('复装',180,start=3,end=4,split=True,change=False)]),
            order('C',[step('联动测试',60,{'电工':1})],requires=[dict(order='B',at=1,node=4)])],
           [worker('W01',roster86=['早','中','夜'],shift='早'),worker('W02',roster86=['中']),
            worker('W03',roster86=['夜'],company='二部'),worker('W04',roster86=['早']),
            worker('W05',roster86=['早','中'],trade='电工')],begin=450,window=days*1440+60,delivery=30,restart=30)
    d['shift_templates86']={'早':[[450,960]],'中':[[930,0]],'夜':[[1410,480]]}
    return d

def large(days=7,teams=100):
    # 100 four-person teams per day plus the continuous operation. Date-specific releases.
    d=annual(days)
    workers=d['workers']
    orders=d['plans'][0]['orders']
    for i in range(teams):
        trade=['起重工','电焊工','仪表工','焊工','电气工','架子工','管工','铆工','液压工','设备工'][i%10]
        dep=['检修一部','检修二部','检修三部'][i%3]
        code='机架%03d'%(i+1)
        for j in range(4):
            workers.append(worker('G%03d-%d'%(i+1,j+1),company=dep,trade=trade,roster86=['白'],
                                  team='组%03d'%i))
        jobs=[]
        for day in range(days):
            t=day*1440+480
            jobs.append(step('第%d日检修'%(day+1),480,{trade:4},day+1,day+2,split=False,change=False,
                             earliest=t,latest_finish=t+480))
        o=order(code,jobs,company=dep)
        o['team']='组%03d'%i
        orders.append(o)
    d['shift_templates86']['白']=[[480,960]]
    return d

def optional():
    d=case([order('A',[step('拆卸',90)]),order('B',[step('倒运',60)]),
            order('C',[step('非紧急',60)]),order('D',[step('恢复',60)])],
           [worker('W01',[[480,720]])],window=270)
    d['workers'][0]['normal']=[[480,750]]
    a,b,c,e=d['plans'][0]['orders']
    a['requires']=[dict(order='B',at=1,node=2)]
    b['priority']=c['priority']='P2'
    e['priority']='P1'
    return d


def gap_input():
    d=case([order(k,[step(duration=60)]) for k in ('A','B','C')],[worker('W',[[0,180]])],window=60)
    p=d['plans'][0]
    for i,o in enumerate(p['orders']):
        o.update(priority='P'+str(i),equipment='共同设备')
    p.update(tick=30,start_minute=p.pop('begin'),rules=d['rules'],min_segment=30,
             workers=d['workers'],gap_options=dict(max_window=180,support_available=[[0,180]],support_limit=3))
    return p
