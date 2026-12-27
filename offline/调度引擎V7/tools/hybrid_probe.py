"""One user-facing application of the enhanced options, compared against the first held-out variant."""
from .ga_study import FOLDER,read,dump,sample,bind_parent
from .ga_verify import expect,assignments
from planner.memory_ga import solve,clean,validate,digest,load_record,_intact
from planner.scoring import rank,metrics
from .retention_probe import unchanged

OUT=FOLDER/"hybrid"
SOURCE=FOLDER/"retention/1000-10-1"


def collect():
    copied=FOLDER.parent/"trials/hybrid"
    dump(OUT/"result.json.gz",read(copied/"input-memory.json"))
    dump(OUT/"input-memory.record.json",read(copied/"input-memory.record.json"))
    data=inspect()
    dump(OUT/"summary.json",data)
    return data


def inspect():
    parent=bind_parent(FOLDER/"paired/1000/parent.json",sample(1000))
    result=read(OUT/"result.json.gz")
    d=read(SOURCE/"input.json")
    old=clean(sample(1000))
    plan=clean(d)
    stages=result["comparison"]
    expect(d==sample(1000,10,1) and stages["history_applied"] and stages["total_attempts"]==2400,
           "双路方案输入或预算不符")
    scores={}
    bundle={}
    runs=stages["runs"]
    for label,x in [*runs.items(),("stable",runs["warm"]["stable"]),("final",result)]:
        rows=x["rows"]
        m=metrics(plan,rows)
        expect(x["verified"] and not validate(plan,rows) and x["score"]==m,"复跑排班错误")
        if label in ("cold","warm"):
            key="cold" if label=="cold" else "retain"
            expect(x["seed"]==1021 and x["attempts"]==1200 and rows==read(SOURCE/(key+".json.gz")),
                   "与留存样例不同")
        if label=="stable":
            expect(rows==read(SOURCE/"stable.json.gz")["rows"],"稳定备选不一致")
        scores[label]=rank(m)
        bundle[label]=dict(count=len(m["selected"]),same=unchanged(parent,rows,old,plan),
                     **{k:m[k] for k in ("p1","p2","people","resume","cost")})
    winner=min(("cold","warm"),key=scores.get)
    expect(winner==stages["winner"] and scores["final"]<=scores[winner] and
           result["polish"]["before"]==list(scores[winner]) and result["polish"]["after"]==list(scores["final"]),
           "选优前后主目标有误")
    replay=solve(d,record=load_record(OUT/"input-memory.record.json"),replay_only=True)
    expect(replay["memory"]["exact_reuse"] and replay["score"]==result["score"]
           and sorted(replay["rows"],key=digest)==sorted(result["rows"],key=digest),"新档案无法复验")
    return dict(stages=bundle,winner=winner,polish=result["polish"],fixed=runs["warm"]["stable"]["fixed"],
                eligible=runs["warm"]["memory"]["pinned"],seconds=stages["total_seconds"])


def replay():
    d=inspect()
    expect(read(OUT/"summary.json")==d,"双路复跑摘要不符")
    return d


if __name__=="__main__":
    print(collect())
