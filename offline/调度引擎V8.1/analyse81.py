"""Paired comparisons. Lower ranks win, no comparison when either side has no accepted schedule."""
from collections import Counter
from pathlib import Path
import csv,json
import v81base
from v81base import HOME,V8
import bench,race,check,compare
from contest import (E,RUNS,entries,file,material,LABELS,ORIGINAL,read,save,require,sha)
from compare import rank,first,best,verdict,tallies,mid,latencies,pair_stats,summary

NAMES={'compact':'小联合调时','focus':'重点机组补单','pack':'工种容量与实名匹配','wide':'大联合先全选后压工期',
       'joint':'常规联合','short':'常规短班','replay':'整表复核','review':'待复核'}
METHODS={'CP':'CP-SAT','MIP':'MILP','GA_ALNS':'GA + ALNS','ALNS_CP':'ALNS + CP-SAT'}
ACTIONS={'exact':'整表复核','cold':'重新计算','probe':'限时试修','local':'常规修复','incumbent':'续算'}


def fmt(q):
    return ' / '.join(map(str,[-q[0],-q[1],*q[2:]])) if q else '无合格结果'


def text_methods(ms):
    return '、'.join(METHODS.get(m,m) for m in ms)


def get(v,k,c,s):
    return read(file(v,k,c,s))


def compare_row(k,c,s,t):
    a,b=[get(v,k,c,s) for v in LABELS]
    require((a['input'],a['seed'],a['budget'])==(b['input'],s,t)==(b['input'],b['seed'],b['budget']),c)
    if k in ('change','legacy'):require(a['history_sha']==b['history_sha'],c)
    decision=b['decision']
    return dict(case=c,seed=s,budget=t,tag=k,input=b['input'],decision=decision,
          route=NAMES[decision['route']],source=b.get('primary',{}).get('source'),
          v8=summary(a),v81=summary(b),balanced=b.get('balanced',{}).get('rank'),
          result=verdict(rank(b),rank(a)),hours=b['business_verified'],original_hours=a['business_verified'],
          bounds=b.get('stats',{}).get('both_quantity_bounds'),proven=b.get('optimality_proven',False),
          delta=(b['primary']['count']-a['primary']['count']) if rank(b) and rank(a) else None,
          common=latencies(a,b),unknown=b.get('reason'),late=b['late'])


def memory_row(v,k,c,s,t):
    typ='cold' if file(v,'cold',c,s).exists() else 'controls'
    a,b=get(v,typ,c,s),get(v,k,c,s)
    require((a['input'],a['seed'],a['budget'])==(b['input'],s,t),('different target',v,c,s))
    st=b.get('stats',{})
    decision=b.get('decision',{})
    variant=('完全相同' if k=='repeat' else 'V7 遗传档案' if k=='legacy' else '短班变更 10%' if c.endswith('N')
          else '短班变更 40%' if c.endswith('F') else '重点机组变化' if c=='J100K' else '联合单工序变更')
    return dict(version=v,case=c,seed=s,tag=k,parent=c if k=='repeat' else race.PARENTS[c],
           budget=t,variant=variant,input=b['input'],history=b['history_sha'],control=typ,
           base=rank(a),warm=rank(b),result=verdict(rank(b),rank(a)),
           identical=bool(a.get('primary') and b.get('primary') and all(
               a['primary'][f]==b['primary'][f] for f in ('rows','briefings'))),
           cold_first=first(a),cold_best=best(a),cold_total=a['outer_seconds'],
           route=decision.get('route'),action=decision.get('memory'),direct=decision.get('direct'),
           affected=decision.get('affected'),reason=decision.get('memory_reason',st.get('memory_reason')),
           status=st.get('memory_status'),reused=st.get('memory_reused',0),
           kept=st.get('memory_final',st.get('memory_reused') if k=='repeat' else None),
           **latencies(a,b))


def main_groups(rows):
    old=read(V8/'evidence/comparison.json')['groups']
    require(len(old)==len(rows)==30,'main')
    groups=[]
    for g,row in zip(old,rows):
        c,s=g['case'],g['seed']
        require((c,s,g['input'],g['budget'])==(row['case'],row['seed'],row['input'],row['budget']),c)
        methods={m:read(bench.path_for(RUNS/'reference',c,m,s)) for m in g['previous']}
        valid={m:z for m,z in methods.items() if rank(z)}
        leader=min((rank(z) for z in valid.values()),default=None)
        winners=[m for m,q in valid.items() if rank(q)==leader]
        prior=g['reference'].get('rank')
        cur=row['v81']['rank']
        groups.append(dict(row,plans=g['plans'],orders=g['orders'],workers=g['workers'],
          original=g['v8'],ref=prior,old_winners=g['leaders'],published=g['result'],
          vs_original=verdict(cur,g['v8']['rank']),vs_fixed=verdict(cur,prior),
          vs_all_old=verdict(cur,g['old']),v8_fixed=verdict(row['v8']['rank'],prior),
          fresh=leader,winners=winners,vs_fresh=verdict(cur,leader),v8_fresh=verdict(row['v8']['rank'],leader),
          methods={m:summary(q) for m,q in methods.items()}))
    require(tallies(groups,'published')==[16,6,8,0],'old standings')
    return groups


def day_groups():
    from day81 import tasks
    rows=[]
    for c in dict.fromkeys(c for c,v in tasks()):
        a,b=[read(RUNS/'day'/(c+'-'+v+'.json.gz')) for v in LABELS]
        require(a['input']==b['input'],c)
        for cap in (60,300):
            x,y=[r['observed'].get(str(cap),{}).get('event',{}) for r in (a,b)]
            rows.append(dict(case=c,budget=cap,v8=x,v81=y,result=verdict(y.get('rank'),x.get('rank')),
                      route=NAMES[b['decision']['route']]))
    return rows


def summarize():
    rows=[compare_row(*e) for e in entries()]
    groups=main_groups([r for r in rows if r['tag']=='cold'])
    losses=[r for r in groups if r['published']=='负']
    cp=[r for r in groups if r['hours'] and r['original_hours']]
    pairs={v:[memory_row(v,*e) for e in entries() if e[0] in ('repeat','change','legacy')] for v in LABELS}
    return dict(groups=groups,all_runs=rows,days=day_groups(),memory=pairs,env=ORIGINAL['env'],
        totals={k:tallies(groups,k) for k in ('published','result','vs_original','vs_fixed','vs_fresh',
                        'vs_all_old','v8_fixed','v8_fresh')},
        hours=tallies(cp),scale=tallies([r for r in groups if r['orders']>=500]),
        losses={k:tallies(losses,k) for k in ('result','vs_fixed','vs_fresh','vs_original')},
        by_tag={k:tallies([r for r in rows if r['tag']==k]) for k in dict.fromkeys(r['tag'] for r in rows)},
        repeat_stats={v:{k:pair_stats([x for x in pairs[v] if k in (x['tag'],x['action'],x['variant'])])
          for k in ('repeat','change','legacy','probe','短班变更 10%','短班变更 40%','重点机组变化','联合单工序变更')}
            for v in LABELS})


def sheet(path,head,rows):
    with open(path,'w',encoding='utf-8-sig',newline='') as fp:
        w=csv.writer(fp)
        w.writerow(head)
        for r in rows:
            require(len(r)==len(head),('column count',path))
            w.writerow([round(x,7) if isinstance(x,float) else x for x in r])


def export(d):
    gs=d['groups']
    sheet(E/'30组主赛.csv',
       '样本 种子 秒限 单数 选路 原V8 原参照算法 原参照 V8复跑 V8.1 比复跑V8 比原V8 比原参照 重测参照算法 重测参照 比重测参照 V8单数 新单数 新增 V8人数 新人数 V8加班人分 新加班人分 V8转场人分 新转场人分 V8首案秒 新首案秒 V8返回秒 新返回秒 已核工时 新平衡方案 输入摘要'.split(),
       ([g['case'],g['seed'],g['budget'],g['orders'],g['route'],fmt(g['original']['rank']),text_methods(g['old_winners']),
         fmt(g['ref']),fmt(g['v8']['rank']),fmt(g['v81']['rank']),g['result'],g['vs_original'],g['vs_fixed'],
         text_methods(g['winners']),fmt(g['fresh']),g['vs_fresh'],g['v8']['count'],g['v81']['count'],g['delta'],
         *[g[v][k] for k in ('people','overtime','transfer','first','total') for v in LABELS],g['hours'],
         fmt(g['balanced']),g['input']] for g in gs))
    sheet(E/'历史复用.csv',
       '版本 场景 样本 种子 秒限 历史来源 选择 直接影响 波及单数 原因 修复状态 首次复用单 末案保留单 冷启结果 有档结果 胜负 同一班表 冷首秒 热首秒 首案倍速 冷同质秒 热同质秒 同质倍速 达冷末案秒 冷返回秒 热返回秒 返回倍速 历史摘要'.split(),
       ([v,x['variant'],x['case'],x['seed'],x['budget'],x['parent'],ACTIONS.get(x['action']),x['direct'],x['affected'],
         x['reason'],x['status'],x['reused'],x['kept'],fmt(x['base']),fmt(x['warm']),x['result'],x['identical'],
         *[x[k] for k in ('cold_first','warm_first','initial_ratio','cold_target','warm_target','ratio',
                     'cold_final_hit','cold_total','warm_total','runtime_ratio','history')]]
        for v in LABELS for x in d['memory'][v]))
    sheet(E/'全量对照.csv',
       '分组 样本 种子 秒限 算法路径 选择依据 历史策略 V8 V8.1 结论 V8首案秒 新首案秒 V8返回秒 新返回秒 V8处理器秒 新处理器秒 新末案命中秒 原工时已核 新工时已核 输入摘要'.split(),
       ([r['tag'],r['case'],r['seed'],r['budget'],r['route'],r['decision'].get('reason'),
         ACTIONS.get(r['decision'].get('memory')),fmt(r['v8']['rank']),fmt(r['v81']['rank']),r['result'],
         *[r[v][k] for k in ('first','total','cpu') for v in LABELS],r['v81']['best'],
         r['original_hours'],r['hours'],r['input']] for r in d['all_runs']))
    sheet(E/'分钟检查点.csv','样本 秒限 选路 V8 V8.1 结论'.split(),
        ([r['case'],r['budget'],r['route'],fmt(r['v8'].get('rank')),fmt(r['v81'].get('rank')),r['result']]
         for r in d['days']))


if __name__=='__main__':
    import audit81
    checks=audit81.main()
    d=summarize()
    save(E/'audit.json',checks)
    save(E/'metrics.json',d)
    export(d)
    print(d['totals'],d['losses'])
