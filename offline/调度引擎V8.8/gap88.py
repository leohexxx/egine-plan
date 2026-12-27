"""Compute two-sided staffing intervals and independently recheck comparison claims."""
from bridge88 import E,HOME,OLD,v,e
from collections import defaultdict,Counter
from copy import deepcopy
import csv
import priority88,lower88,upper88

def table(file,header,rows):
    file.parent.mkdir(exist_ok=True,parents=True)
    with file.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)


def interval(original,feasible,lower):
    """If L ≤ optimum ≤ U ≤ B, then B-U ≤ original excess ≤ B-L."""
    v.require(all(type(k)==int for k in (original,feasible,lower)) and 0<lower<=feasible<=original,'人数上下界矛盾')
    return dict(original=original,lower=lower,upper=feasible,minimum_saved=original-feasible,
                maximum_excess=original-lower,remaining=feasible-lower,
                remaining_share=round(100*(feasible-lower)/feasible,2),
                excess_over_optimum_at_most=round(100*(feasible-lower)/lower,2),
                proven=lower==feasible)


def clock(rows):
    return sorted((r['order'],r['step'],r['begin'],r['finish']) for r in rows)


def who(rows):
    return {w for r in rows for team in r['crew'].values() for w in team}


def check_candidate(d,base,initial,sol,cap,balanced=False):
    m,c,_=e.audit(d,sol['rows'],sol['briefings'],cap,fixed=True)
    v.require(v.stamp(m)==v.stamp(sol['m']),'指标和原始班表不一致')
    v.require(m['levels']==initial['levels'] and m['work']==initial['work'],'委托或施工量变化')
    v.require(all(t<=initial['resume'][k] for k,t in m['resume'].items()),'复机拖后')
    v.require(not m['postponed'] and c['ok'] and not c['warnings'],'有遗漏或时间轴异常')
    if balanced:
        v.require(m['travel']<=initial['travel'] and m['overtime']<=initial['overtime'],'转场或加班增加')
    a=clock(base['rows']);b=clock(sol['rows'])
    diff=len({(x[0],x[1]) for x in set(a)^set(b)})
    v.require(diff==sol['shifted'],'工序时段变化数不符')
    staff=who(sol['rows'])
    origin=who(base['rows'])
    v.require(staff-origin==set(sol['added']) and origin-staff==set(sol['removed']),'增减工号不一致')
    v.require(len(staff)==m['people'] and len(origin)==initial['people'],'施工人数有误')
    return c


def digest(sol):
    m=sol['m']
    return dict(id=sol['id'],changed=sol.get('shifted',0),out=len(sol.get('removed',[])),enter=len(sol.get('added',[])),
                **{k:m[k] for k in ['people','peak','work','levels','brief','travel','overtime','loans','resume','finish','night']})


def best(options):
    return min(options,key=lambda z:tuple(z['m'][k] for k in ['people','loans','overtime','travel']))


def run(case,request):
    """Keep deadlines and the caller's lending limit. Return the proof and the actual candidates."""
    opts=dict(request)
    secs=opts.pop('price_seconds',10)
    r=upper88.run(case,opts)
    raw=opts['source']
    a=r['original']
    proof=lower88.run(case,raw,a['resume'],seconds=secs)
    fixed=[raw|{'m':a}];allchoices=list(fixed)
    for x in r['options']:
        check_candidate(case,raw,a,x,r['cap'],opts.get('balanced',False))
        allchoices.append(x)
        if clock(x['rows'])==clock(raw['rows']):fixed.append(x)
    r['intervals']={k:interval(a['people'],best(options)['m']['people'],proof[field])
                    for k,field,options in [('fixed','frozen_lower',fixed),('reschedule','lower',allchoices)]}
    chosen=best(allchoices)
    r['chosen_frozen_certificate']=lower88.frozen(lower88.profile(case,a['resume']),chosen)
    r['freeze_after_selection']=interval(chosen['m']['people'],chosen['m']['people'],
        max(r['chosen_frozen_certificate']['lower'],proof['lower']))
    r['proof']=proof
    return r


def compare(n):
    d,orig=priority88.baseline(n)
    a,_,_=e.audit(d,orig['rows'],orig['briefings'],fixed=True)
    s=v.stamp(d)
    anchor=v.stamp([orig['rows'],orig['briefings']])
    solutions={'S27':dict(orig,id='S27',m=a)}
    for code,key in [('保限','cap'),('放开','open'),('双限','balanced')]:
        b=v.read(E/f'上界/{n}-{code}.json.gz')
        v.require(b['source']==s and b['anchor']==anchor and a==b['original'],'非同源输入')
        v.require(b['cap']==(len(d['workers']) if key=='open' else a['loans']),'借调限额变更')
        for x in b['options']:
            check_candidate(d,orig,a,x,b['cap'],key=='balanced')
        sol=best(b['options'])
        v.require(sol['id']==b['choice'],'选择不一致')
        solutions[key]=sol
        if key=='cap':
            solutions['frozen']=best([x for x in b['options'] if clock(x['rows'])==clock(orig['rows'])])
    fixed=solutions['frozen']
    limited=solutions['cap']
    balanced=solutions['balanced']
    free=best([solutions['open'],limited])
    v.require(clock(balanced['rows'])==clock(orig['rows']),'平衡候选应保留全部时刻')
    limits=[v.read(E/f'下界/{n}-{name}.json') for name in ('原窗口','S27')]
    for r,deadlines in zip(limits,[{p['plan']:p['begin']+p['window'] for p in d['plans']},a['resume']]):
        v.require(r['source']==s and r['work']==anchor and r['finish']==deadlines,'证明与原班表或复机条件不符')
    full,strict=limits
    pairs=[
       ('原停机窗口，借调不增',limited,full['lower']),
       ('逐台复机不晚于S27，借调不增',limited,strict['lower']),
       ('冻结原工序时刻，借调不增',fixed,strict['frozen_lower']),
       ('冻结原工序时刻，借调及转场加班不增',balanced,strict['frozen_lower']),
       ('逐台复机不晚于S27，允许更多借调',free,strict['lower'])]
    ranges=[]
    for name,option,low in pairs:
        m=option['m']
        ranges.append(dict(label=name,id=option['id'],loans=m['loans'],**interval(a['people'],m['people'],low)))
    freeze=lower88.frozen(lower88.profile(d,a['resume']),limited)
    u=limited['m']['people']
    more=interval(u,u,max(strict['lower'],freeze['lower']))
    ranges.append(dict(label='仅固定新方案工序时刻，借调不增',id=limited['id'],loans=limited['m']['loans'],**more))
    return dict(n=n,source=s,ranges=ranges,after_certificate=freeze,plans={p['plan']:p['unit'] for p in d['plans']},
                schedule={k:digest(x) for k,x in solutions.items()}),solutions,d


def export():
    rows=[];results=[];changes=[];cost=[]
    for n in [500,1000]:
        info,sols,d=compare(n)
        results.append(info)
        base=info['schedule']['S27']
        a=who(sols['S27']['rows'])
        names={'S27':'原班表','frozen':'固定时刻','cap':'借调不增','balanced':'三项不增','open':'放开借调'}
        for z in info['ranges']:
            rows.append([n]+[z[k] for k in ['label','id','loans','original','lower','upper','minimum_saved',
                                            'maximum_excess','remaining','remaining_share','proven']])
        staff={x['id']:x for x in d['workers']}
        for key,sol in sols.items():
            b=who(sol['rows'])
            p=info['schedule'][key]
            cost.append([n,names[key],p['id'],p['people'],len(a)-len(b),p['out'],p['enter'],p['changed'],p['loans'],
                         p['peak'],p['work']/60,p['travel']/60,(p['travel']-base['travel'])/60,p['overtime']/60,
                         (p['overtime']-base['overtime'])/60,*[p['resume'][k] for k in sorted(p['resume'])]])
            for w in sorted(a^b):
                changes.append([n,names[key],p['id'],w,staff[w]['company'],staff[w]['main'],'退出本批' if w in a else '新加入'])
        for label in ['balanced','cap']:
            items=[]
            for z in sorted(sols[label]['rows'],key=lambda z:(z['order'],z['begin'],z['step'])):
                for role,ids in z['crew'].items():
                    for worker in ids:items.append([z['order'],z['step'],z['begin'],z['finish'],role,worker])
            table(E/f"对照/{n}-{names[label]}-派工.csv",['委托单','工序','开始分钟','结束分钟','工种','人员'],items)
    table(E/'对照/最优人数区间.csv',['单数','范围','候选','借调','所用起点人数','证明下界','可行上界','已实排净减','起点最多可能多用','新班表最多可能多用','未闭合占上界百分比','是否证明最少'],rows)
    table(E/'对照/人数与代价.csv',['单数','方案','候选','人数','净减','原人退出','新加入','调整工序数','借调','施工峰值','施工人时','转场人时','转场变化人时','加班人时','加班变化人时','J1复机分','J2复机分','J3复机分','J4复机分'],cost)
    table(E/'对照/人员变化.csv',['单数','方案','候选','工号','单位','主工种','变化'],changes)
    v.save(E/'对照/区间及指标.json',results)
    return results

if __name__=='__main__':
    for row in export():print(row['n'],row['ranges'][1],flush=True)
