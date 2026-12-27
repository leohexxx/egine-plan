"""Recompute every first and final schedule on the original inputs, without solver calls."""
import baseline
from bench import *
import csv
from statistics import median
from collections import defaultdict
from planner.memory_ga import clean
from oracle_challenge import audit as oracle_replay

def must(x,why):
    if not x:raise AssertionError(why)


def replay_one(r,d,task):
    name,method,seed,seconds=task
    key=f"{name}.{method}.{seed}"
    must((r['case'],r['method'],r['seed'],r['budget'])==task and r['core']==CORE,key+" 预算、核心或种子不匹配")
    must(r['input']==digest(d) and r['source']==CASES[name][0],key+" 输入不一致")
    modules={"boot","bench","joint_search" if "plans" in d else "short_search"}
    if method in ("CP","MIP","ALNS_CP","GA_CP","ALNS_MIP"):
        modules.add("joint_exact" if "plans" in d else "short_exact")
    must(set(r["code"])==modules,key+" 缺少方法版本")
    for k,v in r['code'].items():
        must(hashlib.sha256((ROOT/(k+'.py')).read_bytes()).hexdigest()==v,key+" 源码变更 "+k)
    stats=r["stats"]
    trace=r["trace"]
    joint="plans" in d
    must(joint==(r['family']=='joint'),key+" 模型类型不一致")
    must(r["verified"]==bool(trace) and bool(trace)==bool(r["first"])==bool(r["best"]),key+" 缺失班表")
    must(r["status"]==("verified" if trace else "no_witness") and len(trace)<=r['submitted'],key+" 状态")
    must(datetime.fromisoformat(r['start'])<=datetime.fromisoformat(r['end']),key+" 时钟逆行")
    must(0<=r['cpu'] and 0<=r['elapsed'],key)
    ref=d if joint else clean(d)
    if trace:
        for x,z in ((trace[0],r["first"]),(trace[-1],r["best"])):
            must(x['sha']==digest(z),key+" 方案校验值")
            s=score(ref,z['rows'],z['briefings'])
            must(all(x[k]==v for k,v in s.items()),key+" 分数与原始明细不符")
        must(all(0<=x['at']<=min(seconds,r['elapsed']) for x in trace),key+" 超时方案")
        must(all(x['at']<=y['at'] and x['rank']>y['rank'] for x,y in zip(trace,trace[1:])),key+" 最佳值未改善")
        if stats.get('best_rank') is not None:
            must(stats['best_rank']==trace[-1]['rank'],key+" 提交与最终得分不一致")
    if stats.get("optimality_proven"):
        must(bool(trace) and not joint and not stats.get("fallback_only") and stats.get("scope")=="global"
             and stats["mode"]=="exact" and abs(stats['gap'])<1.e-7,key+" 最优性标识不可靠")
    if joint and method in ("CP","MIP","ALNS_CP"):
        must(stats.get("solver_threads")==1 and not stats.get("optimality_proven"),key+" 受限候选组合与全局模型混淆")
    z=trace[-1] if trace else {}
    rank=z.get("rank",[None]*4)
    first=trace[0] if trace else {}
    before=(rank[0] is not None)
    order_count=sum(len(p["orders"]) for p in d["plans"]) if joint else len(d["orders"])
    p0=sum(o["priority"]=="P0" for p in (d["plans"] if joint else [d]) for o in p["orders"])
    if before:must(z["count"]==p0-rank[0]-rank[1] and z["count"]>=z["required"],key+" 必做或数量")
    def origin(item):
        fields=item.get("meta",{})
        return fields.get("source") or fields.get("phase") or fields.get("seed_source") or fields.get("method")
    construction_only=bool(trace) and (
        (stats.get("seed_source")=="SGS_current_input" and len(trace)==1 and bool(first["meta"].get("fallback_only")))
        or (joint and method in ("CP","MIP","ALNS_CP") and not stats.get("improvements")))
    def within(limit):
        item=next((x for x in reversed(trace) if x["at"]<=limit),None)
        if item is not None:return [item["count"],*item["rank"]]
    return dict(case=name,method=method,seed=seed,seconds=seconds,family=r["family"],orders=order_count,
        at60=within(60) if seconds>=60 else None,at300=within(300) if seconds>=300 else None,
        samples=[[x["at"],x["count"],x["rank"]] for x in trace],
        attempts=stats.get("attempts"),search_attempts=stats.get("search_attempts"),
        exact_gain=stats.get("improvements") if joint and method in ("CP","MIP","ALNS_CP") else stats.get("local_improved"),
        proved3=bool(stats.get("first_three_proven")),
        workers=len(d["workers"]),ok=bool(trace),required=z.get("required"),rank=rank if before else None,
        p0=p0 if before else None,p1=-rank[0] if before else None,p2=-rank[1] if before else None,
        count=z.get("count"),finish=rank[2],cost=rank[3],people=z.get("people"),
        transfer=z.get("transfer"),overtime=z.get("overtime"),
        first_at=first.get("at"),first_n=first.get("count"),best_at=z.get("at"),
        elapsed=r["elapsed"],cpu=r["cpu"],improvements=max(0,len(trace)-1),
        verified_optimal=bool(stats.get("optimality_proven")),
        fallback=construction_only,first_source=origin(first),last_source=origin(z),
        seed_only=bool(before and ((joint and method not in ("MIP","ALNS_CP","CP") and
                                    not stats.get("search_improvements")) or construction_only)),
        status=stats.get("status","checked" if before else "unknown"),
        mode=stats.get("mode","columns" if joint and method in ("MIP","CP","ALNS_CP") else method),
        variables=stats.get("variables"),bound=stats.get("bound"),gap=stats.get("gap"),
        calls=stats.get('solve_calls',stats.get('local_calls',int(stats.get('raw_status') is not None))),
        crossovers=stats.get("crossovers"),repairs=stats.get("repairs"),
        solver_status=stats.get("raw_status",stats.get("local_status",stats.get("statuses"))),
        late=r["late"],input=r["input"],file=path_for(OUT,name,method,seed).relative_to(ROOT).as_posix())


def outcomes(rows):
    grouped=defaultdict(list)
    bymethod=defaultdict(list)
    for x in rows:
        grouped[x["case"],x["seed"]].append(x)
        bymethod[x["family"],x["method"]].append(x)
    groups=[]
    for (name,seed),rr in grouped.items():
        methods=MAIN if rr[0]["family"]=="joint" else SHORT
        must(sorted(x["method"] for x in rr)==sorted(methods),"算法未成组")
        must(len(set(x["input"] for x in rr))==1 and len(set(x["seconds"] for x in rr))==1,"预算或输入不一致")
        ranked=sorted([x for x in rr if x["ok"]],key=lambda x:(x["rank"],x["best_at"]))
        best=ranked[0] if ranked else None
        exact=[x for x in ranked if x["verified_optimal"]]
        must(all(x["rank"]==best["rank"] for x in exact),"发现优于最优证明的矛盾结果")
        winners=[]
        base=next(x for x in rr if x["method"]=="GA")
        for x in rr:
            for n,title in [(2,"top_scope"),(3,"top_finish"),(4,"top")]:
                x[title]=x["ok"] and x["rank"][:n]==best["rank"][:n]
            x["versus_ga"]="both_missed" if not x["ok"] and not base["ok"] else (
                "loss" if not x["ok"] else "win" if not base["ok"] or x["rank"]<base["rank"]
                else "tie" if x["rank"]==base["rank"] else "loss")
            if x["top"]:winners.append(x["method"])
        groups.append(dict(case=name,seed=seed,budget=rr[0]["seconds"],winners=winners,
             optimal=bool(exact),valid=len(ranked),methods=len(rr),best=best["rank"] if best else None,
             selected=best["count"] if best else None))
    stats=[]
    for (family,method),rr in bymethod.items():
        passed=[x for x in rr if x['ok']]
        w=Counter(x["versus_ga"] for x in rr)
        stats.append(dict(family=family,method=method,n=len(rr),verified=len(passed),
            scope=sum(r["top_scope"] for r in rr),finish=sum(r["top_finish"] for r in rr),
            top=sum(r["top"] for r in rr),proved=sum(r["verified_optimal"] for r in rr),
            fallback=sum(r["fallback"] for r in rr),wins=w["win"],ties=w["tie"],losses=w["loss"],
            none=w["both_missed"],first=median(r["first_at"] for r in passed) if passed else None))
    return groups,stats

def write_table(path,rows,fields):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(fields.values())
        for r in rows:
            out.writerow([r[k] for k in fields])


def check_sources(proto):
    f=V7/"results/manifest.sha256"
    must(hashlib.sha256(f.read_bytes()).hexdigest()==proto["engine_manifest"],"V7 清单变化")
    modules={"boot","bench","short_search","short_exact","joint_exact","joint_search","oracle_challenge"}
    must(set(proto["source_sha256"])==modules,"缺少源码版本")
    for k,v in proto["source_sha256"].items():
        must(hashlib.sha256((ROOT/(k+".py")).read_bytes()).hexdigest()==v,k+" 文件变化")
    files={}
    for line in f.read_text(encoding="utf-8-sig").splitlines():
        sha,name=line.split("  ",1)
        p=(V7/name).resolve()
        must(p.is_relative_to(V7) and name not in files,"V7 清单路径")
        must(hashlib.sha256(p.read_bytes()).hexdigest()==sha,"V7 复验时文件变化 "+name)
        files[name]=sha
    must(set(x[0] for x in CASES.values()).issubset(files),"输入不在 V7 清单")
    return files

def replay():
    proto=read(OUT/"protocol.json")
    sources=check_sources(proto)
    must(proto["tasks"]==[list(t) for t in suite()],"协议发生变化")
    must(proto["environment"]["core"]==CORE and all(n==1 for tag,n in proto["environment"]["blas"]),"线程设置")
    expect={path_for(OUT,*t[:3]) for t in suite()}
    actual={p for c in CASES for p in (OUT/c).glob("*.json.gz")}
    must(len(expect)==len(suite()) and expect==actual,"缺少试验或存在多余试验")
    data={k:dataset(k) for k in CASES}
    runs=[]
    clock=[]
    for i,task in enumerate(suite()):
        name,method,seed,t=task
        path=path_for(OUT,name,method,seed)
        r=read(path)
        clock.append((r["start"],r["end"]))
        runs.append(replay_one(r,data[name],task))
    clock.sort()
    must(all(b<=c for (a,b),(c,d) in zip(clock,clock[1:])),"审查到同时运行的试验")
    groups,stats=outcomes(runs)
    tiny=oracle_replay()
    report=dict(environment=proto["environment"],start=clock[0][0],end=clock[-1][1],
       files_checked=len(sources),total=len(runs),verified=sum(r["ok"] for r in runs),groups=groups,summary=stats,
       evidence=runs,oracle=tiny,elapsed=sum(r["elapsed"] for r in runs),
       overrun=sum(r["elapsed"]>r["seconds"]+.05 for r in runs))
    save(OUT/"report.json",report)
    write_table(ROOT/"逐次实测.csv",runs,dict(case="样例",family="模型",orders="委托单",workers="在册",
        seed="种子",method="方法",mode="模型方式",seconds="秒数上限",ok="有合格解",p0="P0",
        required="必做含前置",p1="P1",p2="P2",count="总入选",finish="复机或停机合计分钟",cost="末级罚分",
        people="实名人数",transfer="转场人分钟",overtime="加班人分钟",first_at="首解秒",first_n="首解入选",
        best_at="最佳提交秒",elapsed="进程内耗时秒",cpu="CPU秒",improvements="首解后提升次数",status="状态",
        verified_optimal="全模型证明",fallback="仅保留种子",solver_status="后端状态",variables="变量数",
        bound="界",gap="相对间隙",calls="求解器调用",crossovers="交叉次数",repairs="破坏修复次数",
        first_source="首解来源",last_source="末解来源",seed_only="联合仅规则或直接模型仅初案",
        attempts="构造尝试",search_attempts="联合搜索阶段构造尝试",exact_gain="局部求解改善次数",proved3="求解器证明前三目标",
        at60="60秒时结果[总数,-P1,-P2,分钟,罚分]",at300="300秒时结果[总数,-P1,-P2,分钟,罚分]",
        late="迟交剔除",top_scope="入选两级最佳",top_finish="前三目标最佳",top="完整目标最佳",
        versus_ga="相对GA",input="输入指纹",file="证据文件"))
    write_table(ROOT/"方法汇总.csv",stats,dict(family="模型",method="方法",n="组数",verified="有合格解",
        scope="项目范围最佳",finish="含复机最佳",top="完整目标最佳含并列",proved="证明全局最优",
        fallback="只保留构造解",wins="胜GA",ties="平GA",losses="负GA",none="双方都未交解",first="合格样例首解中位秒"))
    return report


if __name__=="__main__":
    result=replay()
    print("回放完成",result["total"],result["verified"])
    for r in result["summary"]:print(r)
