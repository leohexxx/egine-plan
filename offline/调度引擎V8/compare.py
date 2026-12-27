"""Pair results by (input, seed, budget), retaining ties and unconfirmed cases."""
from __future__ import annotations
import csv
from collections import Counter
from statistics import median
from bench import path_for,save
from race import ROOT,OUT,E,OLD,read,file,cases,schedule,sha,data_for,PARENTS
import check

DEST=ROOT/"evidence"


def result(tag,c,s):
    return read(file(tag,c,s))


def rank(r):
    return r['trace'][-1]['rank'] if r.get('trace') else None


def first(r):
    return r['trace'][0]['at'] if r.get('trace') else None


def best(r):
    return r['trace'][-1]['at'] if r.get('trace') else None


def hit(r,target):
    if target is not None:
        return next((z['at'] for z in r['trace'] if z['rank']<=target),None)


def ratio(x,y):
    if x is not None and y:
        return x/y


def mid(items):
    z=[v for v in items if v is not None]
    return median(z) if z else None


def verdict(a,b):
    if a is None or b is None:return "无对照"
    return "胜" if a<b else "负" if a>b else "平"


def tallies(rows,key="result"):
    ct=Counter(row[key] for row in rows)
    return [ct[k] for k in ("胜","平","负","无对照")]


def latencies(cold,warm):
    c,w=rank(cold),rank(warm)
    common=max(c,w) if c and w else None
    t0,t1=hit(cold,common),hit(warm,common)
    reached=hit(warm,c)
    return dict(initial_ratio=ratio(first(cold),first(warm)),
            target=common,cold_target=t0,warm_target=t1,ratio=ratio(t0,t1),
            cold_final_hit=reached,match_ratio=ratio(best(cold),reached),
            warm_first=first(warm),warm_best=best(warm),warm_total=warm['outer_seconds'],
            runtime_ratio=ratio(cold["outer_seconds"],warm["outer_seconds"]))


def paired(tag,c,s,t):
    typ='cold' if file('cold',c,s).exists() else 'controls'
    a,b=result(typ,c,s),result(tag,c,s)
    check.require((a["input"],a["budget"],a["seed"])==(b["input"],t,s),("unpaired",c,s))
    stats=b['stats']
    variant=("完全相同" if tag=="repeat" else "V7 档案迁移" if tag=="legacy"
             else "短班变更 10%" if c.endswith("N") else "短班变更 40%" if c.endswith("F")
             else "重点机组变化" if c=="J100K" else "联合工序变更")
    return dict(case=c,seed=s,tag=tag,control=typ,parent=b['parent'],budget=t,variant=variant,
            input=b["input"],base=rank(a),warm=rank(b),result=verdict(rank(b),rank(a)),
            identical=bool(a.get('primary') and b.get('primary') and
             all(a['primary'][k]==b['primary'][k] for k in ("rows","briefings"))),
            cold_first=first(a),cold_best=best(a),cold_total=a['outer_seconds'],
            matched=stats.get("memory_matched"),reused=stats.get("memory_reused",0),
            kept=stats.get("memory_final",stats.get("memory_reused") if tag=="repeat" else None),
            reason=stats.get("memory_status",stats.get("memory_reason",b.get("history"))),
            **latencies(a,b))


def pair_stats(ps):
    return dict(n=len(ps),tally=tallies(ps),identical=sum(x['identical'] for x in ps),
            matched=sum(x['cold_final_hit'] is not None for x in ps),
            faster=sum(x['ratio'] is not None and x['ratio']>1 for x in ps),
            first_faster=sum(x['initial_ratio'] is not None and x['initial_ratio']>1 for x in ps),
            **{key:mid(x[key] for x in ps) for key in ("cold_first","warm_first","cold_total","warm_total",
              "ratio","initial_ratio","match_ratio","runtime_ratio","reused","kept")})


def summary(r):
    z=r['trace'][-1] if r['trace'] else {}
    return dict(rank=rank(r), first=first(r),best=best(r),count=z.get("count"),people=z.get('people'),
                overtime=z.get('overtime'),transfer=z.get('transfer'),
                total=r.get("outer_seconds",r["elapsed"]),cpu=r["cpu"],over=max(0,r["elapsed"]-r['budget']),
                at60=checkpoint(r,60),at300=checkpoint(r,300))


def checkpoint(r,t):
    if t<=r['budget']:
        return next((a["rank"] for a in reversed(r["trace"]) if a['at']<=t),None)


def main_group(g):
    c,s,t=g["case"],g["seed"],g["budget"]
    r=result("cold",c,s)
    data=data_for(c)
    plans=data.get("plans",[data])
    counts=Counter(o['priority'] for p in plans for o in p["orders"])
    contenders={m:read(path_for(OUT/'reference',c,m,s)) for m in g["winners"]}
    valid={m:v for m,v in contenders.items() if rank(v)}
    top=min(valid.values(),key=lambda k:(rank(k),best(k)),default=None)
    ref=rank(top) if top else None
    q=r.get("primary",{})
    top_ties=[m for m,a in valid.items() if rank(a)==ref]
    return dict(case=c,seed=s,budget=t,input=r["input"],plans=len(plans),
        orders=sum(counts.values()),p0=counts["P0"],p1=counts["P1"],p2=counts["P2"],
        workers=len(data["workers"]),previous=g["winners"],old=g["best"],old_result=verdict(rank(r),g['best']),
        leaders=top_ties,reference=summary(top) if top else {},result=verdict(rank(r),ref),
        business=r["business_verified"],balanced=r.get('balanced',{}).get("rank"),
        duplicate=r.get("duplicate"),tolerance=r.get('tolerance'),state=r["status"],
        methods={m:summary(v) for m,v in contenders.items()},v8=summary(r),
        exact=r["stats"].get('exact_calls'),exact_improved=r["stats"].get('exact_improved'),
        crossovers=r["stats"].get('crossovers'),repairs=r["stats"].get('repairs'),
        proven=r.get('optimality_proven'),upper=r["stats"].get("p1_upper_bound"),
        reuse=paired("repeat",c,s,t),write=r.get("write_seconds"),bytes=r.get("memory_size"),
        first_source=r["trace"][0]["source"] if r["trace"] else None,source=q.get("source"))


def table(name,rows):
    with (DEST/name).open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        for row in rows:
            w.writerow([" / ".join(map(str,x)) if isinstance(x,list) else round(x,7)
                        if isinstance(x,float) else x for x in row])


def export(groups,pairs,all_runs):
    rows=[["场景","种子","秒限","单数","可用人数","原优胜算法","原最高分","第四轮复跑领先","复跑最高分",
           "V8 主方案","V8 平衡方案","比原最高分","比复跑","首案秒","主案命中秒","返回秒","去重人数","加班人分","转场人分",
           "V8 交叉尝试","破坏修复","整数调用","整数提升","主案来源","工时已核","输入SHA256"]]
    for g in groups:
        z=g["v8"]
        rows.append([g["case"],g["seed"],g["budget"],g["orders"],g["workers"],g["previous"],g["old"],
                g["leaders"],g["reference"].get("rank"),z["rank"],g["balanced"],g["old_result"],g["result"],
                z["first"],z["best"],z["total"],z["people"],z["overtime"],z["transfer"],
                g["crossovers"],g["repairs"],g["exact"],g["exact_improved"],g["source"],g["business"],g["input"]])
    table("同条件对照.csv",rows)
    table("记忆复用.csv",[["类别","历史场景","场景","种子","秒限","冷启最终","复用最终","复用相对冷启","工序人员一致",
        "初始保留","结束保留","冷启首案秒","复用首案秒","首案倍数","共同可达目标","冷启达标秒","复用达标秒",
        "共同达标倍数","复用追平冷启最终秒","追平倍数","冷启返回秒","复用返回秒","整次返回倍数","输入SHA256"]]+[
        [p[k] for k in ("variant","parent","case","seed","budget","base","warm","result","identical","reused","kept",
        "cold_first","warm_first","initial_ratio","target","cold_target","warm_target","ratio","cold_final_hit",
        "match_ratio","cold_total","warm_total","runtime_ratio","input")] for p in pairs])
    ks="tag case seed method budget first best total cpu over rank at60 at300 count people status file hash".split()
    table("逐次试验.csv",[["类别","场景","种子","算法","秒限","首案秒","末次改善秒","总秒","CPU秒","超时收尾秒","排名",
                   "60秒排名","300秒排名","单数","施工去重人数","状态","明细文件","文件SHA256"]]+
                   [[r[k] for k in ks] for r in all_runs])


def build():
    old=read(E/"report.json")
    groups=[main_group(g) for g in old["groups"]]
    pairs=[g['reuse'] for g in groups]+[paired(*t) for t in schedule() if t[0] in ("change","legacy")]
    stats={k:pair_stats([p for p in pairs if p["variant"]==k or p["tag"]==k])
           for k in dict.fromkeys([p['variant'] for p in pairs]+["repeat","change","legacy"])}
    spec=read(OUT/"protocol.json")
    all_runs=[]
    for row in read(OUT/"reference/protocol.json")['tasks']+spec["tasks"]:
        if row[0] in {"cold","change","legacy","repeat","controls"}:
            tag,c,s,t=row
            m="V8"
            p=file(tag,c,s)
        else:
            c,m,s,t=row
            tag="reference"
            p=path_for(OUT/"reference",c,m,s)
        trial=read(p)
        all_runs.append(dict(tag=tag,case=c,method=m,seed=s,budget=t,file=p.relative_to(ROOT).as_posix(),
                       hash=sha(p),status=trial["status"],start=trial['start'],end=trial['end'],**summary(trial)))
    report=dict(machine=spec["env"],groups=groups,pairs=pairs,stats=stats,result=tallies(groups),
                historical=tallies(groups,"old_result"),runs=all_runs)
    save(DEST/"comparison.json",report)
    export(groups,pairs,all_runs)
    print("新参照 / 旧最高分",report["result"],report["historical"])
    for k,r in stats.items():print(k,r)
    return report


if __name__=="__main__":
    check.main()
    build()
