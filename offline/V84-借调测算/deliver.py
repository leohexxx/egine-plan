"""Export named alternatives and individual cross-unit duty segments for management review."""
import json,base64,gzip
from pathlib import Path
from collections import Counter, defaultdict
from audit import OUT, HERE, ORD, ORG, D, tm, csvout
from views84 import require

LABELS={'unit':'原单位自平衡','Runit':'自平衡重配','Ccap-002-227':'两人支援','Ccap-008-227':'少量支援',
        'target-018-balanced':'工期优先','target-024-labor':'精简人数','Rcap-032-349':'减少加班',
        'company':'原公司统筹','balanced':'原时刻压借调','local':'原少借调'}
def main():
    data=json.loads((OUT/'summary.json').read_bytes())
    index={a['id']:a for a in data['cases']}
    require(len(index)==128 and len(data['tiers'])==19 and len(data['curve'])==7,'试验范围有变')
    blob=json.loads((HERE/'outputs/blob.json').read_bytes())
    def get(key):
        return json.loads(gzip.decompress(base64.b64decode(blob[key])))
    movements=[]
    roll=[]
    staff=[]
    for k,name in LABELS.items():
        case=get(k)
        x=index[k]
        require(x['loans']==case['metrics']['loans'],'页面数字不符')
        roll.append([name,x['loans'],x['loanPeak'],x['people'],x['peak'],x['stop']/60,tm(x['finish']),
                     x['travel']/60,x['overtime']/60,*map(tm,x['times']),x['segments'],x['loanMinutes']/60,k])
        logs=defaultdict(list)
        for e in case['events']:
            if e['borrow']:
                w=e['worker']
                logs[w].append(e)
                movements.append([name,w,ORG[w],ORD[e['order']]['company'],e['plan'],e['order'],e['step'],e['trade'],
                                  tm(e['begin']),tm(e['finish']),e['finish']-e['begin'],e['overtime'],k])
        require(len(logs)==x['loans'],'借调名单不符')
        if k=='target-018-balanced':
            for w,events in sorted(logs.items()):
                b=[e for e in case['events'] if e['worker']==w and e['plan']]
                staff.append([w,ORG[w],'、'.join(sorted({ORD[e['order']]['company'] for e in events})),
                              '、'.join(sorted({e['trade'] for e in events})),len(events),
                              sum(e['finish']-e['begin'] for e in events),
                              sum(e['finish']-e['begin'] for e in b if e['kind']=='transfer'),
                              sum(e['overtime'] for e in b),
                              ' / '.join(f"{tm(e['begin'])}–{tm(e['finish'])} {e['order']} {e['step']}"
                                  for e in sorted(events,key=lambda i:i['begin']))])
    require(len(staff)==15 and sum(r[4] for r in staff)==45,'15 人方案未对齐')
    csvout('关键方案对照.csv','方案 实借去重 同时支援峰值 施工去重 施工峰值 累计台时 最晚复机 转场人时 加班人时 酸轧 镀锌 精轧 卷取 外借派工段 外借施工人时 试验编号',roll)
    csvout('15人支援名单.csv','工号 所属单位 支援单位 外借工种 借调段数 外借施工分钟 个人定修全部转场分钟 个人定修全部加班分钟 外借任务',staff)
    csvout('关键方案借调逐段明细.csv','方案 工号 所属单位 支援单位 计划号 委托单 工序 工种 开始 结束 施工分钟 施工加班分钟 试验编号',movements)
    print('通过',len(roll),'套关键方案',len(movements),'段借调明细，15 人推荐班表已逐人比对')
if __name__=='__main__':
    main()
