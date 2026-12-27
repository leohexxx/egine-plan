"""Independent verifier limited to the synthetic seven-day large() instance.
Does not use engine audit code or the original solver's timeline implementation.
"""
import csv
import gzip
import hashlib
import json
from collections import defaultdict, Counter
from copy import deepcopy
from pathlib import Path
from samples86 import large

HOME=Path(__file__).resolve().parent
BUNDLE=HOME/'evidence/年修/large.json.gz'
OUT=HOME/'evidence/年修审计'
DAY=1440


def require(condition,text):
    if not condition:
        raise ValueError(text)


def intersection(a,b,x,y):
    return max(0,min(b,y)-max(a,x))


def limits(intervals,rules):
    # Intersect piecewise-linear rolling loads at all slope changes, with no grid rounding.
    peak=running=0
    prev=None
    for a,b in intervals:
        require(prev is None or prev<=a,'人员重叠')
        if prev is None or a-prev>=rules['rest']:
            running=0
        running+=b-a
        peak=max(peak,running)
        prev=b
    require(peak<=rules['max_work'] and peak<DAY,'单轮工时超限')
    points={t-k for pair in intervals for t in pair for k in (0,DAY)}
    rolling=max(sum(intersection(a,b,t,t+DAY) for a,b in intervals) for t in points)
    require(rolling<=rules['rolling'],'滚动工时超限')
    return peak,rolling


def check(d,opt):
    p=d['plans'][0]
    require(len(d['plans'])==1 and not d.get('events') and not opt['briefings'],'样例范围错误')
    rules=d['rules']
    first=p['begin']+p['delivery']
    end=p['begin']+p['window']-p['restart']
    require(end-first==7*DAY and rules['handover']==30,'不是七日监护样例')
    staff={w['id']:w for w in d['workers']}
    orders={o['id']:o for o in p['orders']}
    defs={(o['id'],s['id']):s for o in p['orders'] for s in o['steps']}
    require(len(orders)==103 and len(defs)==705 and len(staff)==405,'输入规模异常')
    incoming=defaultdict(list)
    starts=defaultdict(list)
    items=defaultdict(list)
    by_worker=defaultdict(list)
    handovers=[]
    peak=Counter()
    trades=defaultdict(Counter)
    borrowed=set()
    loan_work=0
    events=[]
    for r in opt['rows']:
        k=r['order'],r['step']
        require(k in defs,'陌生工序')
        s=defs[k]
        a,b=r['begin'],r['finish']
        require(first<=a<b<=end and a%d['tick']==b%d['tick']==0,'工期窗口或粒度')
        require(s.get('earliest',first)<=a and b<=s.get('latest_finish',end),'工序窗口')
        require(s['crew']=={trade:len(ids) for trade,ids in r['crew'].items()},'工种人数不符')
        incoming[k[0],s['end']].append(b)
        starts[k[0],s['start']].append(a)
        items[k].append(r)
        for trade,ids in r['crew'].items():
            for wid in ids:
                require(wid in staff and trade in staff[wid]['trades'],'工种资格错误')
                if staff[wid]['company']!=orders[k[0]]['company']:
                    borrowed.add(wid)
                    loan_work+=b-a
                peak[a]+=1
                peak[b]-=1
                trades[trade][a]+=1
                trades[trade][b]-=1
                by_worker[wid].append((a,b,'施工',k[0]))
    require(set(items)==set(defs),'清单不完整')
    for k,s in defs.items():
        chunks=items[k]
        require(sum(x['finish']-x['begin'] for x in chunks)==s['minutes'],'工序总时长错误')
        if k[0]!='A':
            require(len(chunks)==1,'普通班表被拆分')
        if incoming[k[0],s['start']]:
            require(max(incoming[k[0],s['start']])<=min(starts[k[0],s['start']]),'前序未结束')
    for oid,o in orders.items():
        for dep in o.get('requires',[]):
            require(max(incoming[dep['order'],dep['node']])<=min(starts[oid,dep['at']]),'跨单前置错误')
    watch=sorted(items['A','连续监护'],key=lambda x:x['begin'])
    require(len(watch)==21,'监护段数不符')
    prior=None
    for i,row in enumerate(watch):
        a,b=row['begin'],row['finish']
        require(a==first+480*i and b==a+480,'监护未连续覆盖')
        wid=row['crew']['钳工'][0]
        require(wid!=prior,'连续监护未换人')
        begin=a-rules['handover'] if i else a
        if i:
            by_worker[wid].append((begin,a,'接班','A'))
        handovers.append([opt['id'],i+1,wid,prior or '',begin,a,b,a-begin])
        prior=wid
    m=opt['m']
    require(set(m['shifts'])==set(by_worker),'实际人员与出勤表不同')
    individual=[]
    night=0
    for wid,seq in sorted(by_worker.items()):
        normal=m['shifts'][wid]
        w=staff[wid]
        require(normal in w['roster86'] and w.get('shift',normal)==normal,'班次未获授权')
        windows=[]
        for start,finish in d['shift_templates86'][normal]:
            for j in range(-1,9):
                windows.append((start+j*DAY,finish+(j+int(finish<start))*DAY))
        seq.sort()
        for a,b,kind,oid in seq:
            require(any(x<=a and b<=y for x,y in windows),'出勤越界或接班人未提前到场')
            night+=sum(intersection(a,b,x+j*DAY,y+j*DAY) for x,y in rules['night'] for j in range(8))
            events.append((wid,a,b,kind))
        highest,rolling=limits([(a,b) for a,b,_,_ in seq],rules)
        work=sum(b-a for a,b,k,_ in seq if k=='施工')
        transfer=sum(b-a for a,b,k,_ in seq if k=='接班')
        individual.append([opt['id'],wid,normal,work,transfer,highest,rolling])
    def concurrency(counts):
        running=total=0
        for t in sorted(counts):
            running+=counts[t]
            total=max(running,total)
        return total
    summary=dict(work=sum(row[3] for row in individual),people=len(by_worker),count=len(orders),
                 night=night,peak=concurrency(peak),tradePeak={k:concurrency(x) for k,x in trades.items()},
                 stop=end+p['restart']-p['begin'],finish=end+p['restart'],changes=len(watch)-1,
                 loans=len(borrowed),borrowed=sorted(borrowed),loanWork=loan_work,
                 splits=0,overtime=0,travel=sum(row[4] for row in individual),handover=20*30)
    for key,value in summary.items():
        require(m[key]==value,'原指标不符 '+key)
    require(len(borrowed)<=opt['cap'],'实际借调超过限制')
    require(summary['work']==(400*8*7+7*24+2+3+1)*60,'施工总人分错误')
    daily=[]
    for label,zero,days in [('施工日08时',first,7),('自然日00时',0,8)]:
        by_day=[]
        for j in range(days):
            x=zero+j*DAY
            y=x+DAY
            minutes=Counter()
            dispatch=set()
            attendance=set()
            for wid,a,b,kind in events:
                duration=intersection(a,b,x,y)
                if duration:
                    minutes[kind]+=duration
                    attendance.add(wid)
                    if kind=='施工':
                        dispatch.add(wid)
            by_day.append([opt['id'],label,j+1,x,y,len(dispatch),len(attendance),
                           minutes['施工'],minutes['施工']/60,minutes['接班'],sum(minutes.values())])
        require(sum(row[7] for row in by_day)==summary['work'],'按日施工不守恒')
        require(sum(row[9] for row in by_day)==600,'按日接班不守恒')
        daily.extend(by_day)
    return daily,handovers,individual,summary


def inversions(d,opt):
    rows=[]
    def failure(desc,fn,why):
        try:
            fn()
        except ValueError as exc:
            require(why in str(exc),'错误类型不符 '+str(exc))
            rows.append([desc,'拦截',str(exc)])
        else:
            raise AssertionError(desc)
    example=deepcopy(opt)
    example['rows'].pop()
    failure('删除工序记录',lambda:check(d,example),'')
    example=deepcopy(opt)
    watch=sorted([r for r in example['rows'] if r['order']=='A'],key=lambda r:r['begin'])
    watch[1]['begin']+=30
    watch[1]['finish']+=30
    failure('监护漏30分钟且下段重叠',lambda:check(d,example),'监护未连续覆盖')
    changed=deepcopy(d)
    changed['shift_templates86']['中']=[[960,0]]
    failure('中班未提前30分钟到场',lambda:check(changed,opt),'出勤越界')
    for key,why,value in [('handover','原指标不符 handover',570),('work','原指标不符 work',0),
                          ('people','原指标不符 people',400)]:
        case=deepcopy(opt)
        case['m'][key]=value
        failure('篡改 '+key,lambda:check(d,case),why)
    failure('同工号重叠',lambda:limits([(0,60),(30,90)],d['rules']),'人员重叠')
    failure('午休不能重置单轮工时',lambda:limits([(0,300),(420,750)],d['rules']),'单轮工时超限')
    failure('满8小时休息仍须核对滚动24小时',lambda:limits([(0,390),(870,1230)],d['rules']),'滚动工时超限')
    require(limits([(0,360),(840,1200)],d['rules'])==(360,720),'休满8小时应重置，滚动边界720分钟应通过')
    return rows


def save(name,fields,rows):
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(fields.split())
        w.writerows(rows)


def main():
    d=large()
    if BUNDLE.is_file():
        raw=BUNDLE.read_bytes()
        r=json.loads(gzip.decompress(raw))
        provenance='evidence/年修/large.json.gz 的 SHA256 为 '+hashlib.sha256(raw).hexdigest()
    else:
        from engine86 import solve
        r=solve(d,seconds=45)
        provenance='未读取归档，使用即时求解的同份合成输入'
    source=hashlib.sha256(json.dumps(d,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    require(r['status']=='feasible' and r['source']==source,'输入指纹或归档状态不符')
    summaries=[]
    daily=[]
    changes=[]
    people=[]
    for opt in r['options']:
        a,b,c,m=check(d,opt)
        daily.extend(a)
        changes.extend(b)
        people.extend(c)
        summaries.append([opt['id'],m['people'],m['work']/60,m['peak'],m['loans'],m['night']/60,
                          m['changes'],m['handover']/60,max(row[5] for row in c),max(row[6] for row in c),'通过'])
    best=next(o for o in r['options'] if o['id']==r['choices']['fast'])
    tamper=inversions(d,best)
    OUT.mkdir(parents=True,exist_ok=True)
    save('独立核算.csv','方案 施工去重 施工人时 施工峰值 借调去重 夜间人时 换班次数 接班人时 单轮最大分钟 滚动24小时最大分钟 结果',summaries)
    save('逐日核算.csv','方案 口径 序号 开始分钟 结束分钟 施工去重 在岗去重 施工人分 施工人时 接班人分 总在岗人分',daily)
    save('逐段接班.csv','方案 监护段 施工人 交出人 到岗分钟 开始分钟 结束分钟 提前分钟',changes)
    save('个人工时.csv','方案 工号 班次 施工人分 接班人分 单轮最大分钟 滚动24小时最大分钟',people)
    save('反向核验.csv','反例 结论 拦截原因',tamper)
    msg=f"""# 七日年修独立核算

{provenance}。共核对 {len(summaries)} 份候选，另有 {len(tamper)} 组反向检查。输入指纹为 {source}。

仅适用于 samples86.large 的 7 天、103 单、705 道标准工序。每天 400 个白班施工岗位各 8 小时，另有 168 小时连续监护及 6 小时其他作业。合计 22574 施工人时。第 1 个监护班已到场，后续 20 次每次提前 30 分钟，共 10 人时。复核程序从派工段重建到岗时段，并与输出汇总核对。该样例无日修、无交底、无其他转场且无加班授权。不同样例需另行适配。

按 08 时开始的施工日与自然日分别切分。施工共 7 个整日，跨 8 个自然日。人数每段时间内独立去重，不能跨日相加。休息未满 480 分钟不重置，单轮上限 600 分钟。滚动 24 小时在所有作业及接班边界及各自向前 1440 分钟处核算，限额 720 分钟。未调用引擎内部验证器。
"""
    (OUT/'说明.md').write_text(msg,encoding='utf8',newline='\n')
    print(provenance,summaries,len(tamper))


if __name__=='__main__':
    main()
