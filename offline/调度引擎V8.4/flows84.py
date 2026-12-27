"""Explain cross-department movements using construction events, with no inferred location."""
from collections import defaultdict
import csv
from build84 import E, NAMES, four
from views84 import require


def write_flows(case):
    folder=E/'底表'
    people={w['id']:w for w in case['workers']}
    org={wid:w['company'] for wid,w in people.items()}
    orders={o['id']:o for o in case['orders']}
    base=set(case['variants']['unit']['metrics']['ids'])
    line,stats,change=[],[],[]
    for name in ('unit','fixed','local','company'):
        x=case['variants'][name]
        current=set(x['metrics']['ids'])
        routes=defaultdict(list)
        any_loan=set()
        for e in x['events']:
            if e['kind']!='work' or e['locked']:
                continue
            w=e['worker']
            a,b=org[w],orders[e['order']]['company']
            routes[a,b].append(e)
            require((a!=b)==e['borrow'],'借调标识与派工不一致')
            if a!=b:
                any_loan.add(w)
                line.append([NAMES[name],a,b,w,e['trade'],e['plan'],e['order'],e['step'],
                             e['begin'],e['finish'],e['finish']-e['begin'],e['overtime']])
        require(sorted(any_loan)==x['metrics']['borrowed'],'跨单位人数不符')
        require(sum(e['finish']-e['begin'] for r in routes.values() for e in r)==23640,'工作量不符')
        for a in sorted(set(org.values())):
            for b in sorted(set(org.values())):
                r=routes[a,b]
                stats.append([NAMES[name],a,b,'本单位' if a==b else '跨单位',len({e['worker'] for e in r}),
                              len(r),sum(e['finish']-e['begin'] for e in r)])
        for w in sorted(current ^ base):
            off=people[w].get('unavailable',[])
            ev=[e for e in x['events'] if e['worker']==w]
            free=w in base and not off and not ev
            if name=='fixed':
                require(free,'只换人方案存在未清空记录')
            change.append([NAMES[name],w,org[w],people[w]['main'],'退出施工' if w in base else '新增施工',
                           len(ev),str(off),'是' if free else '否'])
    for title,header,records in [
        ('跨单位借调明细','方案 人员单位 委托承接单位 工号 工种 计划号 委托单 工序 开始分钟 结束分钟 施工人分 施工加班人分',line),
        ('单位间派工矩阵','方案 人员单位 委托承接单位 性质 本方向去重人数 派工段数 施工人分',stats),
        ('相对单位自排的人员进出','方案 工号 人员单位 主工种 变化 候选所有占用段数 已知不可用分钟区间 本例全段无占用和不可用记录',change)]:
        with (folder/(title+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            out=csv.writer(f)
            out.writerow(header.split())
            out.writerows(records)


if __name__=='__main__':
    write_flows(four())
