"""Time-boxed anytime search. Save only independently feasible incumbents."""
import argparse
import json
from pathlib import Path
from time import perf_counter
import random
from planner.intake import inspect_plan
from planner.heuristics import _Network
from planner.inputs import normalize
from planner.verify import check_schedule
from planner.scoring import metrics, rank
from tools.scale_probe import generate, CASES


def search(data, budgets, seed=113, *, on_verified=None):
    before = perf_counter()
    plan = normalize(data)
    check = inspect_plan(plan)
    if check["errors"]:
        raise ValueError(check["errors"])
    network = _Network(plan)
    n = len(network.orders) + len(network.steps)
    w = len(network.workers)
    rng = random.Random(seed)
    best = winner = genes = None
    progress = []
    attempts = checked = 0
    while perf_counter() - before < max(budgets):
        if not attempts:
            trial = [0.] * (n+w)
        elif attempts % 4 in (1,2) or genes is None:
            trial = [rng.random() for _ in range(n)]
            trial += ([rng.random() for _ in range(w)] if attempts % 4 == 2 else [0.] * w)
        else:
            trial = genes.copy()
            for _ in range(rng.choice((1,n//80+1,n//12+1))):
                trial[rng.randrange(n)] = rng.random()
            if attempts % 4 == 0:
                trial[n:] = [0.]*w
        _, rows = network.decode(trial)
        attempts += 1
        if rows is None:
            continue
        score = metrics(plan,rows)
        if best is not None and rank(score)>=rank(best):
            continue
        errors = check_schedule(plan,rows,required=check["required"])
        if errors:
            raise RuntimeError(errors[:3])
        if data.get("rules"):
            from planner.timeline import audit_rows
            audit = audit_rows(data, rows)
            if not audit["ok"] or audit["warnings"]:
                continue
        elapsed = perf_counter()-before
        if elapsed>max(budgets):
            break
        best, winner, genes = score, rows, trial
        checked += 1
        progress.append(dict(seconds=elapsed,attempt=attempts,verified=True,
                             **{k:v for k,v in best.items() if k not in ("selected","deferred")}))
        if on_verified is not None:
            on_verified(elapsed, rows, score)
        print(plan["plan"],progress[-1],flush=True)
    return dict(plan=plan["plan"],seed=seed, attempts=attempts, verified_improvements=checked,
                progress=progress, seconds=perf_counter()-before, best=best, rows=winner,
                checkpoints={str(t): next((v for v in reversed(progress) if v["seconds"]<=t),
                                         {"status":"unknown"}) for t in budgets})


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("case", choices=["T03","T04"])
    arg.add_argument("--seconds",nargs="+",type=int,default=[60,300])
    args=arg.parse_args()
    data,_=generate(*next(k for k in CASES if k[0]==args.case))
    result=search(data,args.seconds)
    out=Path(__file__).resolve().parents[1]/"results"/"timed"
    out.mkdir(exist_ok=True,parents=True)
    (out/(args.case+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=1),encoding="utf8")
    print(result["checkpoints"])
