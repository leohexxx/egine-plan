"""Fresh changes held out from strategy development, with all branches on one processor."""
from statistics import median
from collections import Counter
from time import perf_counter
from .ga_study import FOLDER, sample, dump, read, bind_parent, persist
from .ga_verify import again,assignments,expect,winner,table
from planner.memory_ga import solve, clean, digest, validate, load_record
from planner.scoring import metrics,rank

OUT=FOLDER/"retention"
SEEDS=(1021,2297,3011,4657,5653)
ARMS=("cold","warm","retain")
BUDGET=1200


def jobs():
    for i,seed in enumerate(SEEDS):
        for size in (500,1000):
            for rate in (10,40):
                j=(i+int(size==1000)+int(rate==40))%3
                yield size,rate,seed,i+1,ARMS[j:]+ARMS[:j]


def inputs(n,rate,variant):
    raw=sample(n,rate,variant)
    folder=OUT/f"{n}-{rate}-{variant}"
    return raw,folder


def generate():
    OUT.mkdir(parents=True,exist_ok=True)
    for n,rate,seed,v,branches in jobs():
        raw,dest=inputs(n,rate,v)
        base=FOLDER/f"paired/{n}/parent.json"
        parent=bind_parent(base,sample(n))
        if (dest/"input.json").exists():
            expect(read(dest/"input.json")==raw,"试验输入已更改")
        else:
            dump(dest/"input.json",raw)
        for arm in branches:
            if (dest/(arm+".json")).exists():
                previous,_=again(dest,arm,clean(raw))
                expect(previous["seed"]==seed and previous["attempts"]==BUDGET,"预算或种子已变")
                continue
            print(n,rate,seed,arm,flush=True)
            dump(OUT/"state.json",dict(size=n,rate=rate,seed=seed,variant=v,arm=arm))
            start=perf_counter()
            state=load_record(base) if arm!="cold" else None
            if state is not None:
                expect(state["snapshot"]==parent["snapshot"],"原记忆已变")
                state=parent
            read_seconds=perf_counter()-start
            r=solve(raw,record=state,seed=seed,evaluations=BUDGET,retain=arm=="retain",diversify=True)
            expect(r["verified"] and r["memory"]["used_for_search"]==(arm!="cold"),"运行或记忆失败")
            alt=r.pop("stable",None)
            if alt:
                d=clean(raw)
                expect(not validate(d,alt["rows"]) and alt["score"]==metrics(d,alt["rows"]),"稳定候选未通过")
                dump(dest/"stable.json.gz",alt)
            r.update(has_stable=bool(alt),record_read_seconds=read_seconds,branch=arm,variant=v,
                     order=list(branches),parent_checksum=parent["checksum"] if state else None)
            persist(dest,arm,raw,r)
    dump(OUT/"finished.json",dict(groups=sum(1 for _ in jobs()),evaluations=BUDGET,seeds=list(SEEDS)))


def unchanged(parent,rows,src,d):
    old=assignments(src,parent["rows"])
    return sum(old.get(k)==v for k,v in assignments(d,rows).items())


def replay():
    done=read(OUT/"finished.json")
    expect(done==dict(groups=20,evaluations=BUDGET,seeds=list(SEEDS)),"复用补测不完整")
    results=[]
    parents={n:bind_parent(FOLDER/f"paired/{n}/parent.json",sample(n)) for n in (500,1000)}
    sources={n:clean(sample(n)) for n in parents}
    for n,rate,seed,v,branches in jobs():
        raw,dest=inputs(n,rate,v)
        expect(read(dest/"input.json")==raw,"外推样本不一致")
        d=clean(raw)
        base=parents[n]
        item=dict(orders=n,change=rate,variant=v,seed=seed)
        for arm in ARMS:
            r,rows=again(dest,arm,d)
            st=r["strategies"]
            expect(r["seed"]==seed and r["budget"]==r["attempts"]==BUDGET and r["variant"]==v and
                   r["branch"]==arm and r["order"]==list(branches) and r["population"]==24 and
                   r["memory"]["used_for_search"]==(arm!="cold") and r["crossovers"]==BUDGET-24 and
                   r["parent_checksum"]==(base["checksum"] if arm!="cold" else None) and st["diversify"]
                   and st["retain"]==(arm=="retain"),"补测条件不完整")
            item[arm]=list(rank(r["score"]))
            item[arm+"_count"]=r["count"]
            item[arm+"_p1"]=r["score"]["p1"]
            item[arm+"_p2"]=r["score"]["p2"]
            item[arm+"_seconds"]=round(r["seconds"]+r["record_read_seconds"],4)
            item[arm+"_same"]=unchanged(base,rows,sources[n],d)
            if arm=="retain":
                item.update(eligible=r["memory"]["pinned"],fixed=0,stable_same=0,stable_count=None,
                            stable_p1=None,stable_p2=None,stable_rank=None,stable_at=None)
                if r["has_stable"]:
                    alt=read(dest/"stable.json.gz")
                    y=alt["rows"]
                    m=metrics(d,y)
                    same=unchanged(base,y,sources[n],d)
                    expect(alt["verified"] and not validate(d,y) and alt["score"]==m and
                        list(rank(m))==alt["rank"] and alt["rank"]>=item["retain"] and
                        alt["fixed"] in st["layers"] and 0<alt["fixed"]<=same and
                        1<=alt["at"]<=BUDGET and alt["priority_gap"]=={k:r["score"][k]-m[k] for k in ("p1","p2")},
                        "保留量或备选排班不符合本次输入")
                    item.update(fixed=alt["fixed"],stable_same=same,stable_count=len(m["selected"]),
                                stable_p1=m["p1"],stable_p2=m["p2"],stable_rank=list(rank(m)),stable_at=alt["at"])
        item["warm_vs_cold"]=winner(item["cold"],item["warm"])
        item["retain_vs_cold"]=winner(item["cold"],item["retain"])
        item["retain_vs_warm"]=winner(item["warm"],item["retain"])
        results.append(item)
    groups=[]
    for n in (500,1000):
        for rate in (10,40):
            rr=[r for r in results if (r["orders"],r["change"])==(n,rate)]
            ok=[r for r in rr if r["fixed"]]
            groups.append(dict(n=n,rate=rate,groups=len(rr),stable=len(ok),
                outcomes={k:dict(Counter(r[k] for r in rr)) for k in
                       ("warm_vs_cold","retain_vs_cold","retain_vs_warm")},
                med={k:median(r[k] for r in rr if r[k]!=None) if any(r[k]!=None for r in rr) else None
                    for k in ("eligible","fixed","stable_same","stable_count","stable_p1","stable_p2",
                         *(a+"_"+b for a in ARMS for b in ("count","p1","p2","seconds","same"))) }))
    summary=dict(groups=groups,total=len(results),runs=len(results)*len(ARMS),budget=BUDGET,
                 outcomes={k:dict(Counter(r[k] for r in results)) for k in
                    ("warm_vs_cold","retain_vs_cold","retain_vs_warm")},
                 stable=sum(r["fixed"]>0 for r in results),
                 stable_priority_loss=sum(r["stable_p1"] is not None and r["stable_p1"]<r["retain_p1"]
                                          for r in results),
                 faster=sum(r["retain_seconds"]<r["cold_seconds"] for r in results),
                 median_saved_seconds=round(median(r["cold_seconds"]-r["retain_seconds"] for r in results),4))
    table(OUT/"runs.csv",results)
    dump(OUT/"summary.json",summary)
    return summary


if __name__=="__main__":
    generate()
    print(replay(),flush=True)
