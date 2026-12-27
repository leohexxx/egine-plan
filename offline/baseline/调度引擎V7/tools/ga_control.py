"""Original V7 GA. Same samples and seed, measured as fresh calls."""
from pathlib import Path
from time import perf_counter
import json
from tools.scale_probe import generate
from tools.compare import digest
from planner.heuristics import heuristic
from planner.scoring import metrics
from planner.verify import check_schedule


ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/"results"/"ga"
SIZES={150:20260103,500:270500,1000:271000}
def make(n):
    return generate('T03' if n==150 else f'G{n}',n,n,SIZES[n])[0]


def original():
    FOLDER.mkdir(parents=True,exist_ok=True)
    results=[]
    for budget in (8,60):
        for n in SIZES:
            plan=make(n)
            start=perf_counter()
            rows=heuristic(plan,genetic=True,evaluations=budget,seed=113)
            elapsed=perf_counter()-start
            errors=check_schedule(plan,rows)
            if errors:
                raise RuntimeError(errors[:2])
            m=metrics(plan,rows)
            r=dict(n=n,seed=113,evaluations=budget,seconds=elapsed,sha=digest(plan),
                   count=len(m['selected']), **{k:v for k,v in m.items() if k not in ('selected','deferred')})
            print(r,flush=True)
            results.append(r)
            (FOLDER/f"original-{n}-{budget}.json").write_text(json.dumps(rows,ensure_ascii=False),encoding="utf8")
            (FOLDER/"control.json").write_text(json.dumps(results,indent=2),encoding="utf8")


if __name__=="__main__":
    original()
