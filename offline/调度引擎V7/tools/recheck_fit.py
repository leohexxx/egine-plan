"""Regression after fixing observed examples. Kept separate from held-out data."""
from pathlib import Path
from .ga_oracle import OUT,enumerate_legal,placement
from .ga_study import read,dump
from .ga_verify import expect
from planner.memory_ga import solve,clean,validate
from planner.scoring import metrics,rank
from planner.polish import improve


def run():
    report=[]
    hits=priority=verified=0
    for p in sorted(OUT.glob("case-*.json")):
        obj=read(p)
        d=obj["plan"]
        clean_input=clean(d)
        answers=enumerate_legal(d)
        target=min(answers.values()) if answers else None
        r=solve(d,record=obj["history"],seed=obj["seed"],evaluations=48,diversify=True,retain=True)
        expect(r["verified"]==bool(answers),"能否找到方案发生变化 "+p.name)
        record=dict(case=p.name,feasible=bool(answers),optimum=target,budget=48)
        if answers:
            verified+=1
            y=improve(d,r)
            for source,result in (("diversified",r),("polished",y)):
                rows=result["rows"]
                score=answers[placement(rows)]
                expect(not validate(clean_input,rows) and metrics(clean_input,rows)==result["score"]
                    and rank(result["score"])==score and score>=target,"排班与穷举不一致")
                record[source]=score
            expect(record["polished"]<=record["diversified"],"微调导致目标恶化")
            hits+=record["diversified"]==target
            priority+=record["diversified"][:2]==target[:2]
            record["rows"]=y["rows"]
        report.append(record)
    out=dict(cases=len(report),verified=verified,diverse_hits=hits,priority_hits=priority,
        polished_hits=sum(bool(r["feasible"]) and r["polished"]==r["optimum"] for r in report))
    expect(out["cases"]==39 and out["verified"]==33 and out["polished_hits"]==33,"已知反例回归失败")
    dump(OUT.parent/"adapted.json",dict(out,outcomes=report))
    return out


if __name__=="__main__":
    print(run())
