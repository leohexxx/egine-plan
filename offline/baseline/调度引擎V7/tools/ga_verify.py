"""Independent read-back of every retained GA result and timed checkpoint."""
from collections import Counter,defaultdict
from statistics import median
import argparse
import csv
from .ga_control import SIZES,make
from .ga_study import read,dump,bind_parent,sample,FOLDER
from .ga_endurance import MARKS,JOBS
from planner.memory_ga import clean,validate,digest,save_record
from planner.verify import check_schedule
from planner.scoring import metrics,rank
from .compare import digest as old_digest


def expect(ok,why):
    if not ok:
        raise AssertionError(why)


def check_original():
    data=read(FOLDER/"control.json")
    expect(Counter((x["n"],x["evaluations"]) for x in data)==Counter(
        (n,b) for n in SIZES for b in (8,60)),"老版本控制组数量")
    for x in data:
        n=x["n"]
        d=make(n)
        rows=read(FOLDER/f"original-{n}-{x['evaluations']}.json")
        expect(x["sha"]==old_digest(d) and not check_schedule(d,rows),"控制组输入或排班")
        s=metrics(d,rows)
        expect(x["count"]==len(s["selected"]) and all(
            x[k]==v for k,v in s.items() if k not in ("selected","deferred")),"控制组指标")
    return data


def again(folder,tag,d,ref=None):
    r=read(folder/(tag+".json")) if ref is None else ref
    rows=read(folder/(tag+".json.gz"))
    expect(r["rows_digest"]==digest(rows),tag+" 排班版本异常")
    errors=validate(d,rows)
    expect(not errors,tag+" 复验失败 "+str(errors[:2]))
    m=metrics(d,rows)
    if ref is not None:
        expect(r["status"]=="verified" and r["rank"]==list(rank(m)) and
               r["count"]==len(m["selected"]) and r["people"]==m["people"],tag+" 检查点指标异常")
        return r,rows
    expect(r["origin"]==digest(d) and r["verified"] and r["count"]==len(m["selected"]) and
           all(r["score"][k]==m[k] for k in m if k not in ("selected","deferred")),tag+" 指标异常")
    if r["attempts"]:
        expect(list(rank(m))==r["improvements"][-1]["rank"],tag+" 最终成绩与轨迹不符")
        events=r["improvements"]
        for x,y in zip(events,events[1:]):
            expect(x["at"]<y["at"] and x["seconds"]<=y["seconds"] and x["rank"]>y["rank"],
                   tag+" 最佳值回退或时间倒置")
        expect(events[-1]["at"]<=r["attempts"] and r["first_seconds"]==events[0]["seconds"],tag+" 时间记录异常")
    return r,rows


def assignments(d,rows):
    mapping={o["id"]:(o["standard"],o.get("version")) for o in d["orders"]}
    parts=defaultdict(list)
    for r in rows:
        parts[mapping[r["order"]]].append((r["step"],r["begin"],r["finish"],
                                sorted((role,sorted(group)) for role,group in r["crew"].items())))
    return {k:sorted(v) for k,v in parts.items()}


def totals(rows,pairs):
    result=[]
    for sign in sorted(set((r["n"],r["change"]) for r in rows)):
        group=[r for r in rows if (r["n"],r["change"])==sign]
        def half(side):
            subset=[r for r in group if r["method"]==side]
            return {k:round(median(r[k] for r in subset),4)
                    for k in ("p1","p2","count","seconds","first","same_orders","matched","pinned","attempts")}
        subset=[p for p in pairs if (p["n"],p["change"])==sign]
        scores=Counter(p["verdict"] for p in subset)
        result.append(dict(n=sign[0],change=sign[1],pairs=len(subset),
                      wins=scores["warm"],ties=scores["tie"],losses=scores["cold"],
                      wins60=sum(p["v60"]=="warm" for p in subset),
                      cases_reaching=sum(p["warm_to_cold"] is not None for p in subset),
                      cold=half("cold"),warm=half("warm")))
    return result


def winner(cold,warm):
    return "warm" if warm<cold else "cold" if warm>cold else "tie"


def paired(size,folder="paired"):
    base=FOLDER/folder/str(size)
    meta=read(base/"setup.json")
    expect(meta==read(base/"complete.json"),"配对试验未结束")
    if folder=="paired":
        expect(meta["seeds"]==[113,227,409,619,863] and meta["changes"]==[10,40] and
               meta["evaluations"]==meta["training"]==1200,"试验规模变更")
    data={}
    for rate in [0]+meta["changes"]:
        src=read(base/f"input-{rate}.json")
        expect(src==sample(size,rate),"样例发生变化")
        data[rate]=clean(src)
    parent=bind_parent(base/"parent.json",data[0])
    training,old=again(base,"training",data[0])
    replay,repeated=again(base,"replay",data[0])
    expect(training["attempts"]==meta["training"] and training["seed"]==meta["training_seed"] and
           old==parent["rows"] and replay["memory"]["exact_reuse"] and not replay["attempts"] and
           sorted(old,key=digest)==sorted(repeated,key=digest),"原样记忆复核失败")
    save_record(base/"parent_checked.json",parent)
    previous=assignments(data[0],old)
    records=[]
    pairs=[]
    for change in meta["changes"]:
        d=data[change]
        for seed in meta["seeds"]:
            z={}
            for method in ("cold","warm"):
                name=f"c{change}-s{seed}-{method}"
                x,solution=again(base,name,d)
                mem=x["memory"]
                expect(x["method"]==method and x["attempts"]==x["budget"]==meta["evaluations"] and
                       x["seed"]==seed and x["change"]==change and x["population"]==meta["population"]
                       and x["crossovers"]==x["attempts"]-x["population"],name+" 配对预算不一致")
                expect(not mem["hit"] and not mem["exact_reuse"] and
                       mem["used_for_search"]==(method=="warm") and (mem["matched"]>0)==(method=="warm"),
                       name+" 记忆状态不一致")
                lag=x["record_read_seconds"]
                same=sum(previous.get(k)==v for k,v in assignments(d,solution).items())
                r=dict(n=size,change=change,seed=seed,method=method,attempts=x["attempts"],crossovers=x["crossovers"],
                       count=x["count"],p1=x["score"]["p1"],p2=x["score"]["p2"],resume=x["score"]["resume"],
                       cost=x["score"]["cost"],first=x["first_seconds"]+lag,seconds=x["seconds"]+lag,
                       matched=mem["matched"],pinned=mem["pinned"],same_orders=same,
                       first_repair=x["improvements"][0]["source"]=="repair",source=mem["winning_origin"])
                for mark in (8,60,240,600,1200):
                    milestone=next((v for v in reversed(x["improvements"]) if v["at"]<=mark),None)
                    target=milestone["rank"] if milestone else None
                    expect(target is not None and x["milestones"][str(mark)]["rank"]==target,
                           name+" 评价里程碑异常")
                    r[f"rank{mark}"]=target
                records.append(r)
                z[method]=(r,x["improvements"],lag)
            c,w=z["cold"][0],z["warm"][0]
            reached=next((a["seconds"]+z["warm"][2] for a in z["warm"][1] if a["rank"]<=c["rank1200"]),None)
            pairs.append(dict(n=size,change=change,seed=seed,verdict=winner(c["rank1200"],w["rank1200"]),
                              v60=winner(c["rank60"],w["rank60"]),warm_to_cold=reached,
                              delta_count=w["count"]-c["count"],delta_seconds=w["seconds"]-c["seconds"]))
    from time import perf_counter
    from planner.memory_ga import load_record,solve
    timings=[]
    for _ in range(3):
        start=perf_counter()
        exact=solve(read(base/"input-0.json"),record=load_record(base/"parent_checked.json"),replay_only=True)
        timings.append(perf_counter()-start)
        expect(exact["verified"] and exact["memory"]["exact_reuse"] and not exact["attempts"]
                and sorted(old,key=digest)==sorted(exact["rows"],key=digest),"实读记忆核验未通过")
    return dict(n=size,train=training["seconds"],replay=replay["seconds"],retained=training["count"],
                reload=median(timings),samples=timings,
                rows=records,pairs=pairs,groups=totals(records,pairs))


def endurance(folder="endurance",marks=MARKS):
    base=FOLDER/folder
    settings=read(base/"settings.json")
    complete=read(base/"finished.json")
    expect(all(complete[k]==v for k,v in settings.items()) and settings["marks"]==list(marks)
           and settings["tasks"]==[list(x) for x in JOBS],"长测项目发生变化")
    inputs={n:clean(sample(1000,n)) for n in (0,10,40)}
    expect({str(n):digest(sample(1000,n)) for n in inputs}==settings["input_hash"],"长测样例输入变化")
    parent=bind_parent(base/"parent.json",inputs[0])
    save_record(base/"parent_checked.json",parent)
    details=[]
    for name,rate,seed,warm in JOBS:
        r,rows=again(base,name,inputs[rate])
        expect(r["seed"]==seed and r["memory"]["used_for_search"]==warm and
               r["search_budget"]==marks[-1] and r["change"]==rate and
               (name!="history" or rows==parent["rows"]),name+" 长测条件不符")
        ck=read(base/(name+"-marks.json"))
        entry=dict(name=name,change=rate,seed=seed,warm=warm,attempts=r["attempts"],crossovers=r["crossovers"],
                   seconds=r["seconds"]+r["record_read_seconds"],checkpoints=[])
        for sec in marks:
            stored=ck[str(sec)]
            again(base,f"{name}-{sec}",inputs[rate],stored)
            prior=next(v for v in reversed(r["improvements"]) if
                       v["seconds"]+r["record_read_seconds"]<=sec)
            expect(all(stored[k]==v for k,v in prior.items()),name+" 限时目标记录错误")
            entry["checkpoints"].append(dict(limit=sec,count=stored["count"],people=stored["people"],
                                             rank=stored["rank"],at=stored["at"]))
        details.append(entry)
    return details


def table(path,rows):
    with path.open("w",encoding="utf-8-sig",newline="") as out:
        w=csv.DictWriter(out,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def audit():
    original=check_original()
    runs=[paired(n) for n in SIZES]
    records=[r for run in runs for r in run["rows"]]
    pairs=[r for run in runs for r in run["pairs"]]
    endurance_rows=endurance()
    summary=dict(original=original,repeat=[{k:r[k] for k in ("n","train","replay","retained","reload","samples")} for r in runs],
                 groups=totals(records,pairs),pairs=len(pairs),endurance=endurance_rows,
                 outcome=dict(Counter(p["verdict"] for p in pairs)),
                 short_outcome=dict(Counter(p["v60"] for p in pairs)),
                 repaired=sum(r["first_repair"] for r in records),
                 total_attempts=sum(x["evaluations"] for x in original)+sum(x["attempts"] for x in records)
                     +len(SIZES)*1200+sum(x["attempts"] for x in endurance_rows))
    dump(FOLDER/"summary.json",summary)
    table(FOLDER/"runs.csv",records)
    table(FOLDER/"pairs.csv",pairs)
    return summary


if __name__=="__main__":
    print(audit()["outcome"])
