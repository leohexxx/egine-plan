"""Unrounded staffing series on half-open intervals, including waits and arrival time."""
from collections import defaultdict,Counter
from bridge87 import engine86,v


def profile(clock,roster):
    if not clock.get('ok') or clock.get('warnings'):
        raise ValueError('人员时间轴尚未核实')
    events=clock['events']
    edges=defaultdict(list)
    for event in events:
        for key,sign in (('begin',1),('finish',-1)):
            edges[event[key]].append((sign,event))
    times=sorted(edges)
    active={}
    rows=[]
    peaks=Counter()
    for i,a in enumerate(times):
        for sign,z in sorted(edges[a],key=lambda x:x[0]):
            who=z['worker']
            if sign<0:
                if active.pop(who,None)!=z:raise ValueError('人员区间不闭合')
            elif who in active:raise ValueError('同一人员并发在岗')
            else:active[who]=z
        if i==len(times)-1:break
        actions=Counter(z['kind'] for z in active.values())
        trades=Counter(z.get('trade','未知') for z in active.values() if z['kind']=='work')
        occupied=actions['work']+actions['briefing']+actions['transfer']
        onsite=occupied+actions['wait']
        row=dict(begin=a,finish=times[i+1],work=actions['work'],brief=actions['briefing'],transfer=actions['transfer'],
                 occupied=occupied,wait=actions['wait'],onsite=onsite,busy=actions['busy'],trades=dict(sorted(trades.items())))
        v.require(sum(trades.values())==row['work'] and onsite+row['busy']==len(active)<=roster,'口径不守恒')
        rows.append(row)
        peaks|=trades
    v.require(not active,'有未结束的派工')
    for kind,field in [('work','work'),('transfer','transfer'),('briefing','brief'),('wait','wait'),('busy','busy')]:
        v.require(sum((r['finish']-r['begin'])*r[field] for r in rows)==clock['totals'][kind],kind+' 分钟不守恒')
    v.require(all([(x['begin'],x['finish'],x['occupied'],x['wait'])==(z['begin'],z['finish'],z['occupied'],z['wait'])
                   for x,z in zip(rows,clock['curves'],strict=True)]),'与原时间轴不一致')
    return dict(periods=rows,tradePeak=dict(sorted(peaks.items())),
                peaks={k:max((x[k] for x in rows),default=0) for k in ('work','occupied','onsite','wait')},
                totals=clock['totals'])


def run(case,request):
    r=request['roster']
    m,c,_=engine86.audit(case,r['rows'],r['briefings'],r.get('cap'),request.get('edges',[]),request.get('fixed',True))
    return dict(source=v.stamp(case),m=m,**profile(c,len(case['workers'])))
