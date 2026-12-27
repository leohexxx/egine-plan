"""Reproducible paired transfer experiment. Execute from V7 via python -m tools.ga_study."""
import argparse
import gzip
import json
from pathlib import Path
import platform
from random import Random
from time import perf_counter
import sys
from .ga_control import make,FOLDER
from planner.memory_ga import solve,load_record,save_record,clean,validate,digest,_intact
from planner.scoring import rank,metrics


def sample(n,change=0,variation=0):
    d=dict(make(n),plant="合成一厂",unit=f"机组{n}",type="短班8h",equipment="共同作业面",
           start_minute=480,allow_night=False,rules=dict(max_work=480,rolling=720,rest=480,
           night=[[0,360],[1320,1440]],transfer=[10,30,60]))
    for o in d["orders"]:
        o.update(version="v1")
    if change:
        rng=Random(n*100+change+variation*1000000)
        d["plan"]+=f"-NEXT-{change}"
        rename={o["id"]:f'NEXT-{i:04}' for i,o in enumerate(d["orders"])}
        for o in d["orders"]:
            o["id"]=rename[o["id"]]
            for link in o.get("requires",[]):
                link["order"]=rename[link["order"]]
        d["mutex"]=[[rename[x],rename[y]] for x,y in d["mutex"]]
        changed=rng.sample(d["orders"],n*change//100)
        for i,o in enumerate(changed):
            if i%2:
                o["standard"]="NEW-"+o["standard"]
            else:
                o["version"]="v2"
            s=o["steps"][i%5]
            s["minutes"]+=30 if s["minutes"]==30 else -30
        for i,w in enumerate(rng.sample(d["workers"],n*change//200)):
            if i%2:
                w["id"]="R-"+w["id"]
                w["history"]=[]
            else:
                w["unavailable"]=[[120,180]]
        rng.shuffle(d["orders"])
        rng.shuffle(d["workers"])
    return d


def dump(file,data):
    file.parent.mkdir(parents=True,exist_ok=True)
    value=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    temp=file.with_suffix(file.suffix+".part")
    if file.suffix==".gz":
        temp.write_bytes(gzip.compress(value.encode(),compresslevel=3,mtime=0))
    else:
        temp.write_text(value,encoding="utf8")
    temp.replace(file)


def read(file):
    return json.loads(gzip.decompress(file.read_bytes()) if file.suffix==".gz" else file.read_bytes())


def bind_parent(file,data):
    """Older experimental files lack a top-level equipment key. Restore only from
    the verified identical input snapshot, never from the new target."""
    record=load_record(file)
    plan=clean(data)
    if (not _intact(record) or record["snapshot"]!=digest(plan) or
            validate(plan,record["rows"]) or metrics(plan,record["rows"])!=record["score"]):
        raise ValueError("训练记忆与训练场景不一致")
    if "equipment" not in record:
        record["equipment"]=plan.get("equipment")
        record["checksum"]=digest({k:v for k,v in record.items() if k!="checksum"})
    return record


def persist(dest,title,data,out):
    plan=clean(data)
    if not out["verified"] or validate(plan,out["rows"]) or metrics(plan,out["rows"])!=out["score"]:
        raise AssertionError(title+" failed independent replay")
    r={k:v for k,v in out.items() if k not in ("score","rows","record")}
    r["score"]={k:v for k,v in out["score"].items() if k not in ("selected","deferred")}
    r.update(count=len(out["score"]["selected"]),name=title,rows_digest=digest(out["rows"]))
    dump(dest/(title+".json.gz"),out["rows"])
    dump(dest/(title+".json"),r)
    print(title,"checked",out["attempts"],"seconds",round(out["seconds"],3),
          "best",rank(out["score"]),"selected",r["count"],flush=True)
    return r


def study(n,folder,evaluations,seeds,changes,training):
    dest=FOLDER/folder/str(n)
    dest.mkdir(parents=True,exist_ok=True)
    root=sample(n)
    meta=dict(size=n,steps=n*5,workers=n,platform=platform.platform(),python=sys.version,
              seed_count=len(seeds),seeds=seeds,changes=changes,evaluations=evaluations,
              training=training,training_seed=7513,population=24)
    config=dest/"setup.json"
    if config.exists() and read(config)!=meta:
        raise ValueError("不同试验配置请另设 --folder")
    for change in [0]+changes:
        target=dest/f"input-{change}.json"
        if target.exists() and read(target)!=sample(n,change):
            raise ValueError("同名试验输入已改变，请另选目录")
    for change in [0]+changes:
        dump(dest/f"input-{change}.json",sample(n,change))
    dump(config,meta)
    record=dest/"parent.json"
    if not record.exists():
        train=solve(root,seed=meta["training_seed"],evaluations=training)
        persist(dest,"training",root,train)
        save_record(record,train["record"])
    memory=bind_parent(record,root)
    replay=solve(root,record=memory,replay_only=True)
    if replay["status"]!="revalidated":
        raise AssertionError("same-input memory was not revalidated")
    persist(dest,"replay",root,replay)
    # Each pair sees the same new input, evaluation limit, population and RNG seed.
    # Alternate run order. Only an earlier independent plan can seed a warm trial.
    for j,seed in enumerate(seeds):
        for ix,change in enumerate(changes):
            data=sample(n,change)
            for method in (("cold","warm") if (j+ix)%2==0 else ("warm","cold")):
                name=f"c{change}-s{seed}-{method}"
                if (dest/(name+".json")).exists():
                    done=read(dest/(name+".json"))
                    rows=read(dest/(name+".json.gz"))
                    if (done["origin"]!=digest(clean(data)) or done["seed"]!=seed or
                            done["attempts"]!=evaluations or done["rows_digest"]!=digest(rows)
                            or done["memory"]["used_for_search"]!=(method=="warm")
                            or validate(clean(data),rows)):
                        raise ValueError("旧运行记录未通过复核，请另选目录")
                    continue
                started=perf_counter()
                state=load_record(record) if method=="warm" else None
                if state is not None:
                    if state.get("snapshot")!=memory["snapshot"] or not _intact(state):
                        raise ValueError("历史记录异常")
                    state=memory
                read_time=perf_counter()-started
                def log(row):
                    dump(dest/"progress.json",dict(name=name,attempts=row["attempts"],
                         improvements=row["improvements"],milestones=row["milestones"]))
                res=solve(data,record=state,seed=seed,evaluations=evaluations,
                          trace_at=sorted(set([8,60,240,600]+list(range(1200,evaluations,600)))),callback=log)
                if res["memory"]["used_for_search"]!=(method=="warm"):
                    raise ValueError("历史组未实际使用记忆")
                res.update(method=method,change=change,record_read_seconds=read_time)
                persist(dest,name,data,res)
    dump(dest/"complete.json",meta)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("size",type=int,choices=[150,500,1000])
    p.add_argument("--folder",default="paired")
    p.add_argument("--seeds",type=int,nargs="+",default=[113,227,409])
    p.add_argument("--changes",type=int,nargs="+",default=[10,40])
    p.add_argument("--training",type=int,default=1200)
    p.add_argument("--evaluations",type=int,default=1200)
    args=p.parse_args()
    if not args.folder.isidentifier() or any(not 0<i<100 for i in args.changes):
        p.error("需指定有效的试验名称和 1 至 99 的变动百分比")
    study(args.size,args.folder,args.evaluations,args.seeds,args.changes,args.training)
