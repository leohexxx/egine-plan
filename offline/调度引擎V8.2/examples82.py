"""Export witnessed V8.2 reductions from the frozen V8.1 day and joint trials."""
from pathlib import Path
from time import perf_counter
import json
import base82,bench,stress82
from base82 import V81,V8,HOME
from bench import read,save
from hybrid import fingerprint
import adaptive,efficiency82,export82,utilization82
from check import require
from export82 import table,grade_mix

DEST=HOME/'班表示例'
SOURCE={'source':'synthetic'}
CASES=['T03','T04','J30','J100K']


def source(c):
    if c in ('T03','T04'):return stress82.evaluation('v81',c)
    return bench.dataset(c),read(V81/'runs/v81/cold'/c/'113.json.gz')


def stats(d,choice):
    u=utilization82.analyze(d,choice,assignment=SOURCE)
    require(u['status']=='ok' and u['difference']==0,u.get('errors'))
    work=grade_mix(d,choice)
    return dict(**{k:u.get(k) for k in ('direct','peak','workers','used','whole_pct','net_pct',
           'gross','net','overtime','net_direct','posted','difference','totals')},
        max_person=max(work.values()),secondary=sum(v for (_,t),v in work.items() if t=='secondary'),
        closest=sum(n==420 for (wid,t),n in work.items() if t=='all'))


def evidence(c,data,old,doc):
    main=doc['choices']['primary']
    rel=main['release']
    require(rel['status']=='verified' and main['status']=='ok' and doc['production_writes']==0,c)
    selected=main['selected']
    s=dict(case=c,orders=len(selected),all=main['bounds']['full']['count'],
        scope_sha=fingerprint(selected),base=stats(data,old['primary']),comparison={},resume=rel['resume'])
    for label in export82.MODES:
        if label not in rel:continue
        v=rel[label]
        q=v['result']
        d=data
        if 'plans' not in data:
            d=dict(data,workers=[w for w in data['workers'] if w['id'] in v['retained_ids']])
            require(fingerprint(d)==v['reduced_sha'],(c,'retained'))
        z=adaptive.score(adaptive.context(d),q['rows'],q['briefings'])
        require(z['rank']==q['rank'] and z['hours_checked'] and z['resume']==rel['resume']
                and sorted(z['selected'])==selected and z['people']==v['retained'],c)
        require(v['net_new']==v['release']-v['original_unused'] and v['removed']-v['added']==v['net_new'],c)
        if c in ('T03','T04'):
            require(v['proven'] and v['reduced_verified'] and z['overtime']==0 and v['added']==0,c)
            if label=='retimed':
                proof=v['stats']
                require(proof['below_minutes']<proof['work_minutes'],c)
        if label=='fixed':
            slot=lambda rows:sorted((x['order'],x['step'],x['begin'],x['finish']) for x in rows)
            require(slot(q['rows'])==slot(old['primary']['rows']),c)
        s['comparison'][label]=dict(**{k:v[k] for k in ('retained','removed','added','release','net_new','main',
                      'original_unused','people_lb','release_ceiling','proven')},utilization=stats(d,q))
    return s


def make(dest=DEST):
    rows=[]
    data={}
    dest.mkdir(parents=True,exist_ok=False)
    for c in CASES:
        folder=dest/c
        raw,r=source(c)
        before=fingerprint([raw,r])
        report=efficiency82.analyze(raw,r,assignment=SOURCE,release_seconds=45 if c.startswith('T') else 4)
        require(fingerprint([raw,r])==before,'source')
        summary=evidence(c,raw,r,report)
        export82.export(folder,raw,report)
        save(folder/'原输入.json',raw)
        save(folder/'投入设置.json',SOURCE)
        export82.export_csv(folder/'原案',raw,r['primary'],'company','time')
        data[c]=summary
        for label,v in summary['comparison'].items():
            rows.append([c,export82.MODES[label],summary['orders'],summary['all'],summary['base']['workers'],report['choices']['primary']['release']['roster'],
                  report['choices']['primary']['release']['outside_ids'],
                  summary['base']['used'],v['retained'],v['original_unused'],v['net_new'],v['release'],
                  v['release_ceiling'],v['proven'],v['utilization']['posted'],v['utilization']['overtime'],
                  v['utilization']['secondary'],summary['scope_sha']])
        print(c,report['seconds'],[(k,x['release'],x['proven']) for k,x in summary['comparison'].items()],flush=True)
    for c in ('T03','T04'):
        d,r=stress82.evaluation('v8',c)
        old=r['primary']
        current=source(c)[1]['primary']
        data[c]['archive_v8']=dict(stats(d,old),only_old=sorted(set(old['selected'])-set(current['selected'])),
              only_current=sorted(set(current['selected'])-set(old['selected'])))
    table(dest/'同单减员.csv','样本 方式 完成 全清单 原名册 测算人数 未计入释放 原施工 保留 原未派工 新增净释放 可释放合计 释放上限 达到上限 施工人分 加班人分 兼工种人分 已排清单摘要',rows)
    save(dest/'对比.json',data)


if __name__=='__main__':
    import argparse
    a=argparse.ArgumentParser()
    a.add_argument('--out',type=Path,required=True)
    p=a.parse_args()
    if any(p.out.resolve().is_relative_to(d) for d in (V8,V81,base82.V7)):a.error('旧引擎只读')
    bench.prepare()
    make(p.out)
