"""A continuous single-process time-budget experiment. No scheduled tasks."""
from datetime import datetime
from pathlib import Path
from time import perf_counter
import argparse
import json
from .ga_study import FOLDER, sample, dump, read, persist, bind_parent
from planner.memory_ga import solve, save_record, load_record, digest

MARKS=(60,300,600,1200)
JOBS=[("history",0,18031,False)]
for i,(change,seed) in enumerate([(10,131),(40,371),(10,631),(40,997)]):
    for warm in ((False,True) if i%2==0 else (True,False)):
        JOBS.append((f'c{change}-s{seed}-'+('warm' if warm else 'cold'),change,seed,warm))


def execute(folder="endurance",marks=MARKS):
    dest=FOLDER/folder
    dest.mkdir(exist_ok=True,parents=True)
    manifest=dict(size=1000,marks=list(marks),tasks=[list(j) for j in JOBS],
                  input_hash={str(c):digest(sample(1000,c)) for c in (0,10,40)})
    if (dest/"settings.json").exists() and read(dest/"settings.json")!=manifest:
        raise ValueError("请建立新的测试目录")
    dump(dest/"settings.json",manifest)
    for tag,change,seed,hot in JOBS:
        if (dest/(tag+"-marks.json")).exists():
            continue
        data=sample(1000,change)
        print(tag,datetime.now().isoformat(),flush=True)
        # Allow an interrupted experiment to resume from a checked earlier G1 file.
        if hot and "equipment" not in load_record(dest/"parent.json"):
            save_record(dest/"parent_checked.json",bind_parent(dest/"parent.json",sample(1000)))
        path=dest/"parent_checked.json" if (dest/"parent_checked.json").exists() else dest/"parent.json"
        start=perf_counter()
        state=load_record(path) if hot else None
        load_time=perf_counter()-start
        if hot and not state:
            raise ValueError("未找到历史记录")
        best=[]
        marks_data={}
        def checkpoint(to_time):
            for mark in marks:
                if mark not in marks_data and to_time>=mark:
                    old=next((x for x in reversed(best) if x[0]["seconds"]+load_time<=mark),None)
                    if old is None:
                        marks_data[mark]=dict(status="unknown")
                    else:
                        info,rows=old
                        marks_data[mark]=dict(info,status="verified",rows_digest=digest(rows))
                        dump(dest/f"{tag}-{mark}.json.gz",rows)
                    dump(dest/"state.json",dict(tag=tag,as_of=datetime.now().isoformat(),
                                                 checkpoints=marks_data))
        def improved(info,rows,score):
            checkpoint(info["seconds"]+load_time)
            best[:]=[(info,rows)]
        def progress(item):
            checkpoint(perf_counter()-start)
            dump(dest/"state.json",dict(tag=tag,as_of=datetime.now().isoformat(),
                    attempts=item["attempts"],elapsed=perf_counter()-start,
                    improvements=item["improvements"],checkpoints=marks_data))
        res=solve(data,record=state,seed=seed,evaluations=500000,seconds=marks[-1]-load_time,
                  trace_at=range(200,500001,200),callback=progress,on_improve=improved)
        checkpoint(marks[-1])
        res.update(change=change,record_read_seconds=load_time,search_budget=marks[-1])
        if tag=="history":
            save_record(dest/"parent.json",res["record"])
        if hot and not res["memory"]["used_for_search"]:
            raise ValueError("历史未进入搜索")
        persist(dest,tag,data,res)
        dump(dest/(tag+"-marks.json"),marks_data)
    dump(dest/"finished.json",dict(manifest,finished=datetime.now().isoformat()))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--quick",action="store_true",help="另建 quick 目录做冒烟检查")
    args=p.parse_args()
    execute("quick",(1,2)) if args.quick else execute()
