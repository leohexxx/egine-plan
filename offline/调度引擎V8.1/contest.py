"""Same-machine comparison with a frozen parent memory for changed-input trials."""
from __future__ import annotations
from time import perf_counter,process_time
from pathlib import Path
import argparse,gc,sys,random
import v81base
from v81base import HOME,V8
import bench,race,hybrid
from bench import prepare,read,save,stamp,digest,V7,CORE
from race import data_for,sha,PARENTS
from check import require

E=HOME/'evidence'
RUNS=HOME/'runs'
ORIGINAL=read(V8/'trials/protocol.json')
HOLD=[('hold','H-early',907,4),('hold','H-key',907,25),('hold','H-shift',907,12)]
NEW=('v81base','adaptive','backfill','focus','compact','tail81','policy81','wide81','loadplan')
LABELS=('v8','v81')


def entries():
    return list(race.schedule())+HOLD


def material(c):
    if not c.startswith('H-'):return data_for(c)
    if c=='H-early':
        # Give the second crew half an hour less for restoration.
        d=data_for('J30')
        d['plans'][1]['window']-=d['tick']
    elif c=='H-key':
        d=data_for('J100')
        d["plans"][1]["key_unit"]=True
    elif c=='H-shift':
        d=data_for("S150")
        for w in random.Random(907).sample(d['workers'],8):
            w['available']=[[0,180],[240,480]]
    else:raise KeyError(c)
    return d


def file(v,tag,c,s):
    return RUNS/v/tag/c/(str(s)+'.json.gz')


def history_path(v,tag,c,s):
    if tag=='repeat':return file(v,'archive',c,s)
    if tag=='change':return race.file('memory',PARENTS[c],s)
    if tag=='legacy':return V7/'results/ga/paired'/PARENTS[c][1:]/'parent.json'
    return None


def protocol(v):
    plan=dict(version=v,runner=sha(HOME/'contest.py'),original=sha(V8/'trials/protocol.json'),
              original_commit="b1b8dce7ccc3857a5af1c28be400754408bbc694",environment=ORIGINAL["env"],
              tasks=[list(k) for k in entries()],inputs={c:digest(material(c)) for c in
                dict.fromkeys(c for _,c,_,_ in entries())},
              history={f"{k}/{c}/{s}":sha(history_path(v,k,c,s)) for k,c,s,t in entries()
                if k in ('change','legacy')},source={'v81base':sha(HOME/'v81base.py')})
    if v=='v81':
        plan['source'].update({n:sha(HOME/(n+'.py')) for n in NEW})
    return plan


def freeze(v):
    env=prepare()
    require(env==ORIGINAL['env'],("环境不一致",env))
    snap=race.snapshots()
    for k,y in snap.items():require(ORIGINAL[k]==y,k)
    plan=protocol(v)
    require(all(plan["inputs"][k]==v for k,v in ORIGINAL['inputs'].items()),'input')
    p=RUNS/v/"protocol.json"
    if p.exists():require(plan==read(p),"不能把不同输入或实现混写入上一轮")
    else:save(p,plan)
    return plan


def run_one(v,task,spec,solver):
    tag,c,s,t=task
    p=file(v,tag,c,s)
    if p.exists():
        old=read(p)
        require((old["input"],old["tag"],old["seed"],old["budget"],old["version"])==
                (spec["inputs"][c],tag,s,t,v),p)
        return
    first=None
    def remember(event,rows,talks):
        nonlocal first
        if first is None:first=dict(rows=rows,briefings=talks)
    d=material(c)
    path=history_path(v,tag,c,s)
    require(digest(d)==spec['inputs'][c],"input mismatch")
    gc.collect()
    print('START',stamp(),v,tag,c,s,t,flush=True)
    start=stamp()
    cpu=process_time()
    then=perf_counter()
    history=dict(v7_data=material(PARENTS[c]),v7_record=read(path)) if tag=="legacy" else path
    z=solver(d,seed=s,seconds=max(1e-6,t-(perf_counter()-then)),history=history,progress=remember)
    offset=t-z["budget"]
    for a in z["trace"]:a["at"]+=offset
    for k in ("first_at","best_at"):
        if z.get(k) is not None:z[k]+=offset
    z.update(budget=t,read_seconds=offset)
    elapsed,used=perf_counter()-then,process_time()-cpu
    end=stamp()
    require(not z.get("solver_error"),z.get("solver_error"))
    require(digest(d)==spec["inputs"][c],"input mutated")
    require(not z["trace"] or z["trace"][-1]["at"]<=t,"late")
    z.update(case=c,tag=tag,version=v,core=CORE,outer_seconds=elapsed,cpu=used,start=start,end=end,first=first,
             history_sha=sha(path) if path else None)
    archive=z.pop('memory',None)
    if tag=='cold' and archive:
        tm=perf_counter()
        save(file(v,"archive",c,s),archive)
        z["write_seconds"]=perf_counter()-tm
    save(p,z)
    print("DONE",tag,c,s,round(elapsed,2),z.get('decision',{}).get('route',z["history"]),
          z.get("primary",{}).get("rank"),flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("version",choices=LABELS)
    v=parser.parse_args().version
    import short_hybrid,joint_hybrid,short_exact,joint_exact
    if v=='v81':
        import adaptive
        solver=adaptive.solve
    else:solver=hybrid.solve
    spec=freeze(v)
    for task in entries():
        if (HOME/'PAUSE').exists():raise SystemExit("暂停")
        run_one(v,task,spec,solver)
    require(protocol(v)==spec,"版本在计算中变动")
    print(v,'COMPLETED',len(entries()),flush=True)


if __name__=='__main__':main()
