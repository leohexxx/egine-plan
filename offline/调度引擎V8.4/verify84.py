"""Recheck the archived schedules and reconcile the HTML, CSVs and acceptance evidence."""
from collections import Counter
from copy import deepcopy
import csv
import json
from build84 import DOC, E, NAMES, payload, render
from views84 import check_joint, load, read, require


def rows(name):
    with (E/name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def headcount(events):
    return max(len({e['worker'] for e in events if e['begin'] <= t < e['finish']})
               for t in {e['begin'] for e in events})


def intervals(events):
    return sorted((r['worker'], r['order'], r['begin'], r['finish']) for r in events)


def times(x):
    return sorted((r['order'],r['step'],r['begin'],r['finish']) for r in x['rows'])


def verify():
    results=[]
    def ok(name,condition,evidence):
        require(condition, name+' 核对失败')
        results.append([f'J{len(results)+1:02}',name,'通过',evidence])

    data=load()
    doc=payload()  # also runs the original timeline audit for each complete witness
    f,t,u,g=doc['cases']
    v=f['variants']
    z=v['isolated']
    cf=z['conflicts']
    good=[x for x in v.values() if x['executable']]
    k=[v[n]['metrics'] for n in ('unit','fixed','local','company')]
    unit,fixed,local,company=k
    valid={(o['id'],s['id']) for o in f['orders'] for s in o['steps']}
    ok('固定清单和人员输入',len(valid)==500 and len(f['orders'])==100 and len(f['workers'])==180
       and len({w['company'] for w in f['workers']})==3,'四机组、三单位、180 人、100 单、500 道工序')
    ok('固定停机窗口',[(p['begin'],p['window']) for p in f['plans']]==[(h*60,600) for h in (8,10,12,14)],
       '起点依次 08、10、12、14 时，各 10 小时')
    ok('历史班表复算',[v[n]['metrics']['people'] for n in ('v81','v82')]==[176,162],
       '旧版两套班表均全量重建人员时间轴')
    ok('独排叠加诊断',not z['executable'] and len(cf)==207 and len({c['worker'] for c in cf})==76
       and sum(c['reason']=='重复占用' for c in cf)==94,'76 人，94 对重复占用及 113 处转场不足')
    ok('所有完整候选逐工序核对',len(good)==6 and all(
       {(r['order'],r['step']) for r in x['rows']}==valid and not x['gaps'] and not x['conflicts']
       for x in good),'四套当前候选及两套历史班表均无漏项、未满岗或冲突')
    ok('交付与试车',all(
       x['byPlan'][p['plan']]['finish']<=p['begin']+p['window'] and
       min(r['begin'] for r in x['rows'] if r['plan']==p['plan'])>=p['begin']+p['delivery']
       for x in good for p in f['plans']),'每台交付及试车各 30 分钟，按各自截止时刻检查')
    ok('原日修锁定',len(data['events'])==50 and all(
       intervals(e for e in x['events'] if e['locked'])==intervals(data['events']) for x in v.values()),
       '50 笔逐人、逐任务、逐时段比对')
    ok('相同施工量',all(x['metrics']['work']==23640 for x in good),'各方案均为 394 施工人时')
    ok('同时在岗去重',all(headcount([e for e in x['events'] if e['kind']=='work' and e['plan']])
       ==x['metrics']['peak'] for x in v.values()) and z['metrics']['peak']==59,
       '按每个开工瞬间人员并集独立复算，独排重叠的同一个人只算一次')
    ok('单位自平衡',unit['loans']==0 and unit['cross']==60,'允许同单位跨机组，60 人跨机组，0 人跨单位')
    ok('锁工序时刻重配',times(v['unit'])==times(v['fixed']) and fixed['people']==163 and fixed['loans']==4,
       '工序起止逐条一致，跨单位 4 人，施工去重 170 降至 163')
    ok('少借调',local['borrowed']==['W058','W145'] and local['stop']==1740,
       '只借 W058 和 W145，限前两机组三级焊工岗')
    ok('公司统筹',company['loans']==104 and company['people']==unit['people']==170
       and company['cross']==52,'104 人跨单位，52 人跨机组，总人数未下降')
    for key,label,expected in [('stop','累计停机台分',[1860,1860,1740,1470]),
                               ('finish','最晚复机分钟',[1230,1230,1230,1170]),
                               ('travel','转场人分',[6090,6330,5850,6345]),
                               ('overtime','定修加班人分',[7785,7950,7815,6720])]:
        ok(label,[m[key] for m in k]==expected,'单位、只换人、少借调、统筹依次为 '+' / '.join(map(str,expected)))
    ok('加班核算边界',all(sum(e['overtime'] for e in x['events'])-x['metrics']['overtime']==3000
       for x in good),'锁定日修施工 50 人时参与工时校验，不重复计入定修加班')
    for desc,key in [('公司跨借不得冒充自排','company'),('漏排工序拒绝','unit')]:
        sol=deepcopy(read(E/(key+'.json.gz')))
        if key=='unit':
            sol['rows'].pop()
        try:
            check_joint(data,sol,'unit')
        except (ValueError,AssertionError) as exc:
            ok(desc,True,'主动破坏班表得到拦截 '+str(exc).split('", "')[0].strip('[]"'))
        else:
            raise ValueError(desc)
    v3=t['variants']
    ok('三机组缺口识别',[v3[n]['metrics']['holes'] for n in ('unit','direct','company')]==[5,3,1]
       and not any(x['executable'] for x in v3.values()),'乙有五人，直接支援 2，协调后共 4，仍缺 1')
    ok('调出单位保护与岗位不重计',v3['company']['metrics']['loans']==4
       and u['variants']['company']['executable'] and u['variants']['company']['metrics']['loans']==5,
       '乙增加一名合格人员后，重排满足五个支援岗位')
    ok('恢复转场后重新求解',g['variants']['company']['metrics']['travel']==60 and
       g['variants']['company']['metrics']['stop']-u['variants']['company']['metrics']['stop']==30,
       '转场增加 60 人分，累计停机增加 30 台分')

    snapshot=DOC.read_text(encoding='utf8')
    marker='<script id="d" type="application/json">'
    embedded=json.loads(snapshot.split(marker)[1].split('</script>')[0])
    ok('离线工作台来源一致',embedded==json.loads(json.dumps(doc)) and render(embedded)==snapshot,
       '逐字段对比全部内嵌样例与复算结果，核对脚本和样式')
    table=rows('底表/公司对比.csv')
    variants=[(c,n,x) for c in doc['cases'] for n,x in c['variants'].items()]
    fit=all(r['样本']==c['title'] and r['方案']==NAMES[n] and int(r['施工去重'])==x['metrics']['people']
        and r['可执行']==('是' if x['executable'] else '否') and all(
            r[col]==(str(x['metrics'][key]) if x['executable'] else '')
            for col,key in [('累计停机台分','stop'),('定修加班人分','overtime'),('转场人分','travel'),('施工峰值','peak')])
        for r,(c,n,x) in zip(table,variants,strict=True))
    ok('对比表与页面一致',fit and len(table)==19,'19 个组合，未排满的方案不发布完整工期或成本')
    for title,fields in [('工序班表',['rows']),('人员时间轴',['events']),('冲突与缺口',['conflicts','gaps'])]:
        cnt=Counter((r['样本'],r['方案']) for r in rows('底表/'+title+'.csv'))
        ok(title+'条数',all(cnt[c['title'],NAMES[n]]==sum(len(x[key]) for key in fields)
           for c,n,x in variants),f'逐方案核对，共 {sum(cnt.values())} 行')
    loan=rows('底表/跨单位借调明细.csv')
    moves=rows('底表/相对单位自排的人员进出.csv')
    matrix=rows('底表/单位间派工矩阵.csv')
    for n,m in zip(('unit','fixed','local','company'),k):
        ok(NAMES[n]+'支援明细',sorted({r['工号'] for r in loan if r['方案']==NAMES[n]})==m['borrowed']
           and {r['工号'] for r in moves if r['方案']==NAMES[n]}==set(m['ids'])^set(unit['ids'])
           and sum(int(r['施工人分']) for r in matrix if r['方案']==NAMES[n])==23640,
           f"逐人核对跨单位 {m['loans']} 人、进出名单及派工矩阵")
    res=rows('历史复用.csv')
    ok('历史试验记录',len(res)==12 and all(r['复验结果']=='通过' and int(r['完成单数'])==100 for r in res),
       '三种策略，原输入和新增搭接分别比较冷启动与复用')
    reg=read(E/'regression/继承回归明细.json')
    ok('旧模块复跑记录',sum(reg['counts'].values())==767 and reg['unchanged'],'五版 767 项，旧模块前后指纹一致')
    for title,col,key,count in [('原116项逐条复验','题号','用例结果',116),('原18项专项复验','编号','结论',18)]:
        r=rows('regression/'+title+'.csv')
        ok(title,len({v[col] for v in r})==len(r)==count and all(v[key]=='通过' and v['证据索引'] for v in r),
           '核验原模块合成用例清单与证据索引，非现场签收')
    stress=rows('regression/压力/班表逐人复核.csv')
    ok('扩量记录',sorted(int(r['完成单量']) for r in stress)==[500,500,1000,1000]
       and any(r['见证']=='1000-unit-repair' for r in stress),'旧联合入口，千单自平衡首次未得到方案，使用补充试验')
    tests=(E/'联合软件测试.txt').read_text(encoding='utf-8-sig')
    ok('软件测试记录',tests.count(' ... ok')==34 and tests.strip().endswith('OK'),'34 项，含资格、工时、转场、交底、锁定、超时及回放')
    browser=read(E/'浏览器验收.json')
    ok('浏览器测试记录',len(browser['done'])==12 and not browser['errors'],'离线及本机 12 项，含 W105、搭接重算、下载与非法覆盖拦截')
    with (E/'联合调度专项验收.csv').open('w',encoding='utf-8-sig',newline='') as dst:
        out=csv.writer(dst)
        out.writerow(['编号','核查项','结果','口径与依据'])
        out.writerows(results)
    print(f'联合专项 {len(results)}/{len(results)} 通过。包括班表复算、负向校验、交付文件和既有验收记录核对。')


if __name__=='__main__':
    verify()
