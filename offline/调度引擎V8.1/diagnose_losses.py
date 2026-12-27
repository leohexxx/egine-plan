"""Recompute V8's eight losses and probe the actual schedules. No search or online writes.

Default operation compares the derived facts against evidence/losses.json, read only.
Pass --write to refresh that single local file. This analysis must never be imported
as a feature or algorithm selector by the prospective V8.1 solver.
"""
from __future__ import annotations
from collections import defaultdict
from pathlib import Path
import argparse
import ast
import hashlib
import json
import os
import sys

HERE = Path(__file__).resolve().parent
V8 = HERE.parent / "调度引擎V8"
OUT = HERE / "evidence" / "losses.json"

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    if hasattr(os,"sched_getaffinity") and 2 not in os.sched_getaffinity(0):
        raise SystemExit("复盘限定逻辑核 2，当前进程没有该核权限。")
sys.path.insert(0,str(V8))
import bench
if __name__ == "__main__":
    bench.bind(2)
import hybrid
from race import data_for

TRIALS = V8/"trials"
WEIGHTS = dict(splits=20, replacements=20, loans=30, changes=60,
               matching=1, continuity=15, balance=1)
FIELDS = ["P1","P2","stop_minutes","soft_cost"]


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def file_record(path):
    return dict(path=path.relative_to(HERE.parent).as_posix(),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def simple(score):
    keys=("rank","count","people","resume","costs","overtime","transfer","deferred")
    return {k:score[k] for k in keys if k in score}


def score(d,solution):
    return hybrid.score(d,solution["rows"],solution["briefings"])


def verify_pair(d,signature,trial,key,ref):
    trace=trial["trace"]
    last=None
    ensure(trial["input"]==signature and trial["verified"],"input or verification")
    for e in trace:
        ensure(0<=e["at"]<=trial["budget"],"after deadline")
        if last:
            ensure(last["at"]<=e["at"] and last["rank"]>e["rank"],"trace order")
        last=e
    verified=[]
    for witness,event in ((trial["first"],trace[0]),(trial[key],trace[-1])):
        value=score(d,witness)
        ensure(value["hours_checked"] and value["rank"]==event["rank"],"failed scoring")
        ensure([value[k] for k in ("count","people")]==[event[k] for k in ("count","people")],"numbers")
        if ref:
            ensure(bench.digest(witness)==event["sha"],"reference checksum")
        else:
            ensure(bench.digest([witness["rows"],witness["briefings"]])==event["checksum"],"V8 checksum")
        verified.append(simple(value))
    return verified


def probe(d,v8,rows):
    """Hold all briefings unchanged. A rejected splice cannot prove global infeasibility."""
    try:
        s=hybrid.score(d,rows,v8["briefings"])
        return dict(accepted=True,rank=s["rank"],people=s["people"])
    except ValueError as e:
        try:
            msgs=ast.literal_eval(str(e))
        except (ValueError,SyntaxError):
            msgs=[str(e)]
        if not isinstance(msgs,list):
            msgs=[str(msgs)]
        return dict(accepted=False,reported_errors=sorted(map(str,msgs)))


def test_tail(d,v8,plan):
    """A one-tick trial on the tied tail inside each order. Intentionally keep other orders fixed."""
    tasks={o["id"]:{s["id"]:s for s in o["steps"]} for o in plan["orders"]}
    rows=[r for r in v8["rows"] if r["order"] in tasks]
    end=max(r["finish"] for r in rows)
    last=[r for r in rows if r["finish"]==end]
    moving={(r["order"],r["step"]) for r in last}
    tick=d["tick"]
    while True:
        n=len(moving)
        for r in rows:
            oid=r["order"]
            if (oid,r["step"]) not in moving:
                continue
            for p in rows:
                if (p["order"]==oid and tasks[oid][p["step"]]["end"]==tasks[oid][r["step"]]["start"]
                        and p["finish"]>r["begin"]-tick):
                    moving.add((oid,p["step"]))
        if len(moving)==n:
            break

    def attempt(shift):
        test=[dict(r,begin=r["begin"]-shift,finish=r["finish"]-shift)
              if (r["order"],r["step"]) in moving else r for r in v8["rows"]]
        return probe(d,v8,test)

    result=dict(tail=last,move=sorted(moving),minutes=tick,one_tick=attempt(tick))
    if result["one_tick"]["accepted"]:
        result["same_steps_two_ticks"]=attempt(2*tick)
    return result


def analyse(group):
    name,s=group["case"],group["seed"]
    m=group["leaders"][0]
    path_a=TRIALS/"cold"/name/f"{s}.json.gz"
    path_b=bench.path_for(TRIALS/"reference",name,m,s)
    a,b=bench.read(path_a),bench.read(path_b)
    raw=data_for(name)
    signature=bench.digest(raw)
    d=hybrid.context(raw)
    keys=("case","seed","budget","core","input")
    ensure(all(a[k]==b[k] for k in keys) and b["method"]==m,"unmatched trials")
    ensure(signature==group["input"] and a["core"]==bench.CORE and
           a["case"]==name and a["seed"]==s and a["budget"]==group["budget"],"wrong group")
    first_a,final_a=verify_pair(d,signature,a,"primary",False)
    first_b,final_b=verify_pair(d,signature,b,"best",True)
    ar,br=final_a["rank"],final_b["rank"]
    ensure(ar>br and ar==group["v8"]["rank"] and br==group["reference"]["rank"],"not a V8 loss")
    k=next(i for i in range(4) if ar[i]!=br[i])
    ensure(ar[k]>br[k],"wrong rank")
    # First time at which the reference already beats V8 on the deciding criterion.
    crossing=next(t for t in b["trace"] if t["rank"][:k+1]<ar[:k+1])
    document={key:a[key] for key in keys}
    document.update(method=m,files=[file_record(path_a),file_record(path_b)],
                    lost_on=FIELDS[k],margin=ar[k]-br[k],
                    same_first=a["first"]==b["first"],reference_crossing=crossing,
                    v8_first=first_a,reference_first=first_b,v8=final_a,reference=final_b,
                    trace={"v8":a["trace"],"reference":b["trace"]},
                    search={k:a["stats"][k] for k in ("phase_seconds","exact_log","exact","genetic",
                                  "crossovers","repairs","exact_calls","exact_improved") if k in a["stats"]})
    v8,ref=a["primary"],b["best"]
    orders={o["id"]:o for p in d.get("plans",[d]) for o in p["orders"]}
    va={r["order"] for r in v8["rows"]}
    vb={r["order"] for r in ref["rows"]}
    document.update(v8_only={oid:orders[oid]["priority"] for oid in sorted(va-vb)},
                    reference_only={oid:orders[oid]["priority"] for oid in sorted(vb-va)})
    probes={}
    document["probes"]=probes
    busy=defaultdict(list)
    for row in v8["rows"]:
        for crew in row["crew"].values():
            for wid in crew:
                busy[wid].append(row)
    for oid in sorted(vb-va):
        added=[r for r in ref["rows"] if r["order"]==oid]
        detail=probe(d,v8,v8["rows"]+added)
        detail["direct_work_clashes"]=[
            dict(worker=w,step=r["step"],begin=r["begin"],finish=r["finish"],
                 conflict=[x["order"],x["step"],x["begin"],x["finish"]])
            for r in added for ids in r["crew"].values() for w in ids for x in busy[w]
            if max(r["begin"],x["begin"])<min(r["finish"],x["finish"])]
        probes["copy_"+oid]=detail
    relevant=va^vb
    if "plans" in d:
        document["unit_deltas"]={p["plan"]:final_a["resume"][p["plan"]]-final_b["resume"][p["plan"]]
                                  for p in d["plans"]}
        ensure(sum(document["unit_deltas"].values())==ar[2]-br[2],"stop total")
        weights={**WEIGHTS,**d.get("soft_weights",{})}
        document["cost_contributions"]={x:(v-final_b["costs"][x])*weights.get(x,1)
                                         for x,v in final_a["costs"].items()}
        ensure(sum(document["cost_contributions"].values())==ar[3]-br[3],"soft costs")
        if k==2:
            for p in d["plans"]:
                pid=p["plan"]
                if document["unit_deltas"][pid]<=0:
                    continue
                plan_probe=test_tail(d,v8,p)
                probes["advance_"+pid]=plan_probe
                relevant.update(x["order"] for x in plan_probe["tail"])
        if k==3:
            # At equal throughput and duration, retain every changed crew or operation.
            left=defaultdict(list)
            right=defaultdict(list)
            for data,sol in ((left,v8),(right,ref)):
                for r in sol["rows"]:
                    data[r["order"]].append(r)
            relevant.update(k for k in va if left[k]!=right[k])
            for oid in sorted(relevant):
                for step in orders[oid]["steps"]:
                    sid=step["id"]
                    old=[r for r in left[oid] if r["step"]==sid]
                    new=[r for r in right[oid] if r["step"]==sid]
                    if len(old)>len(new):
                        probes[f"merge_{oid}_{sid}"]=probe(d,v8,[r for r in v8["rows"] if r not in old]+new)
        if any(p.get("key_unit") for p in d["plans"]):
            document["priority_units"]=[p["plan"] for p in d["plans"] if p.get("key_unit")]
            document["welding_grades"]={str(g):sum(w["trades"].get("焊工",0)>=g for w in d["workers"])
                                        for g in (2,3)}
    else:
        document["different_mutex"]=[pair for pair in raw.get("mutex",[]) if set(pair)&relevant]
    document["affected_orders"]=[orders[k] for k in sorted(relevant)]
    document["v8_details"]=[r for r in v8["rows"] if r["order"] in relevant]
    document["reference_details"]=[r for r in ref["rows"] if r["order"] in relevant]
    return document


def build():
    data=bench.read(V8/"evidence/comparison.json")
    pairs=[analyse(g) for g in data["groups"] if g["result"]=="负"]
    ensure(len(pairs)==len({(r["case"],r["seed"]) for r in pairs})==8,"missing losses")
    ensure(sum(r["same_first"] for r in pairs)==7,"initial rosters changed")
    return dict(comparison="V8 cold vs simultaneous-budget V7 R4 reruns of prior winners",
                ranking="[-P1,-P2,stop_minutes,soft_cost]",source=file_record(V8/"evidence/comparison.json"),
                probe="Recheck edited rows while retaining V8's roster input and all briefing assignments",
                losses=pairs)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--write",action="store_true",help="明确要求时才重建同目录 evidence/losses.json")
    args=p.parse_args()
    results=build()
    body=json.dumps(results,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n"
    if args.write:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(body.encode("utf-8"))
    ensure(bench.read(OUT)==json.loads(body),"loss report differs from source")
    for r in results["losses"]:
        print(r["case"],r["seed"],r["method"],r["lost_on"],r["margin"])
    print("PASS 8 组失分复盘，32 份首案及末案均通过复核")


if __name__=="__main__":
    main()
