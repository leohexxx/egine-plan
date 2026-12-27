"""隔离运行内置验收及含工时 T03、T04。示例 python -B -m tools.full_review --out outputs/验收01"""
from __future__ import annotations
from datetime import datetime
import hashlib
import json
from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inventory(root):
    return {p.relative_to(root).as_posix():digest(p) for folder in
            ("planner","tools","tests","examples","data","run.py","requirements.txt","docs")
            for p in ([root/folder] if (root/folder).is_file() else (root/folder).rglob("*"))
            if p.is_file() and p.suffix in {".py",".json",".xlsx",".txt",".mjs",".md"}
            and not p.name.startswith("~$") and p.name not in ("V7逐项核查.md","原22项逐条复核.md")}


def environment():
    return dict(date=datetime.now().astimezone().isoformat(), platform=platform.platform(),
                processor=platform.processor(),logical_cpu=os.cpu_count(),python=platform.python_version(),
                threads={k:os.environ.get(k) for k in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS")})


def hours_case(case):
    """同一班次、同一作业区。明确日历和规则，无跨厂转场及额外许可。"""
    if case not in ("T03","T04"):
        raise ValueError("仅支持 T03、T04 的合成对照")
    d=json.loads((ROOT/"examples"/(case+".json")).read_bytes())
    d.update(plant="合成厂",unit=case,equipment="共用作业区",start_minute=480,
             allow_night=False,strict_overtime=True,overtime=[],
             rules=dict(max_work=480,rest=480,rolling=480,transfer=[15,30,60],
                        night=[[0,360],[1320,1440]],handover=30))
    for p in d["workers"]:
        p.update(normal=[[0,480]],overtime=[])
    return d


def verify(plan, candidate):
    from planner.timeline import audit_rows
    from planner.verify import check_schedule
    from planner.intake import inspect_plan
    from planner.scoring import metrics
    from planner.inputs import normalize
    rows=candidate["rows"]
    required=inspect_plan(plan)["required"]
    errors=check_schedule(plan,rows,required=required)
    clock=audit_rows(plan,rows)
    recomputed=metrics(normalize(plan),rows)
    if (errors or not clock["ok"] or not clock["checked"] or clock["warnings"]
            or recomputed!=candidate["score"] or set(required)-set(recomputed["selected"])):
        raise ValueError("工时或原清单复核失败 "+str((errors+clock["errors"]+clock["warnings"])[:3]))
    return dict(selected=len(recomputed["selected"]),required=len(required),errors=0,
                checked=True,totals=clock["totals"],workers=len(clock["workers"]))


def save(path,data):
    with path.open("x",encoding="utf8") as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False)


def timed(case,out,budgets=(60,300),seed=113):
    from tools.timed import search
    d=hours_case(case)
    out.mkdir(exist_ok=False,parents=True)
    start=environment()
    save(out/"input.json",d)
    best={}
    def remember(seconds,rows,score):
        for t in budgets:
            if seconds<=t:
                best[t]=dict(seconds=seconds,rows=rows,score=score)
    report=search(d,list(budgets),seed,on_verified=remember)
    entry=dict(environment=start,case=case,seed=seed,budgets=list(budgets),
               source=digest(ROOT/"tools/timed.py"),input_sha256=digest(out/"input.json"),
               scope="合成日班，08–16 时，共用作业区，无加班，不代表现场排班",
               seconds=report["seconds"],attempts=report["attempts"],checks={},
               first=report["progress"][0]["seconds"] if best else None)
    for t in budgets:
        if t not in best:
            entry["checks"][str(t)]=dict(status="unknown")
            continue
        file=out/f"witness-{t}.json"
        save(file,best[t])
        stats=verify(d,json.loads(file.read_bytes()))
        entry["checks"][str(t)]=dict(stats,status="passed",seconds=best[t]["seconds"],
                                     file=file.name,sha256=digest(file))
    save(out/"timing.json",entry)
    return entry


def review(source,out,*,hours=True):
    """把源码和固定样本复制到全新目录，绝不覆盖正在运行的验收产物。"""
    source,out=source.resolve(),out.resolve()
    if out==source or (out.is_relative_to(source) and not out.is_relative_to(source/"outputs")):
        raise ValueError("使用独立输出目录或 outputs 下的新子目录")
    out.mkdir(parents=True,exist_ok=False)
    manifest=inventory(source)
    dst=out/"v7"
    shutil.copytree(source,dst,ignore=shutil.ignore_patterns("outputs","__pycache__",".git",".pytest_cache","*.part","~$*"))
    if inventory(dst)!=manifest:
        raise RuntimeError("复制期间源码或输入发生变化")
    env=dict(os.environ,OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",PYTHONUTF8="1")
    command=[sys.executable,"-B","-X","utf8"]
    with (out/"run.log").open("x",encoding="utf8") as log:
        subprocess.run(command+["run.py","--accept"],cwd=dst,check=True,env=env,stdout=log,stderr=subprocess.STDOUT)
        if hours:
            for key in ("T03","T04"):
                subprocess.run(command+["-m","tools.full_review","--hours",key,"--out",str(out/key)],
                               cwd=dst,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    data=json.loads((dst/"results/acceptance.json").read_bytes())
    if data["status"]!="passed" or inventory(dst)!=manifest:
        raise RuntimeError("验收未通过或验收副本输入发生了变化")
    report=dict(environment=environment(),files=manifest,source_still_equal=inventory(source)==manifest,
                tests=data["tests"],coverage=data["coverage"],matrix=digest(dst/"results/逐项核查.csv"),
                hours={k:json.loads((out/k/"timing.json").read_bytes()) for k in ("T03","T04")} if hours else {},
                scope="执行软件回归、七套样例与大样本回放。可附加两套工时重跑。现场接口、全公司实绩和业务签收待核。")
    save(out/"review.json",report)
    return report


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--hours",choices=["T03","T04"],help="仅重跑单个含工时合成案例")
    parser.add_argument("--replay-only",action="store_true",help="验收并回放，不另跑两个 300 秒搜索")
    args=parser.parse_args()
    if args.hours:
        print(timed(args.hours,args.out))
    else:
        result=review(ROOT,args.out,hours=not args.replay_only)
        print(result["tests"],result["coverage"],args.out/"review.json")
