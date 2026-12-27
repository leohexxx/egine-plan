"""Rescore existing schedules in a fresh interpreter using the separately recorded second V7."""
import boot,sys,hashlib,json
from pathlib import Path
new=boot.ROOT/"comparison"/boot.V7.name
if not (new/"planner").exists():raise RuntimeError("缺少对照时的后续 V7 文件")
sys.path.insert(0,str(new))
from bench import read,digest,save,score,dataset,OUT,suite,path_for,bind,CASES
from collections import Counter
from planner.memory_ga import clean
from planner import multistart
import csv

def main():
    assert Path(multistart.__file__).resolve().is_relative_to(new)
    baseline=boot.ROOT/'frozen'/boot.V7.name
    if baseline.exists():
        import bench
        bench.V7=baseline
    bind(2)
    sha={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted((new/"planner").glob("*.py"))}
    data={k:dataset(k) for k in CASES}
    result=[]
    for task in suite():
        name,method,seed,_=task
        record=read(path_for(OUT,name,method,seed))
        assert digest(data[name])==record['input']
        for key,index in [('first',0),('best',-1)]:
            if not record[key]:continue
            sol=record[key]
            expected=record["trace"][index]
            assert digest(sol)==expected['sha']
            row=dict(case=name,method=method,seed=seed,point=key,valid=False,rank=expected["rank"],new_rank=None,
                     same=False,reason="")
            try:
                d=data[name] if "plans" in data[name] else clean(data[name])
                s=score(d,sol["rows"],sol["briefings"])
                row.update(valid=True,new_rank=s["rank"],same=all(s[k]==expected[k] for k in s),
                           reason=','.join(k for k in s if s[k]!=expected[k]))
            except Exception as exc:
                row["reason"]=type(exc).__name__+' '+str(exc)[:300]
            result.append(row)
    for point in ["first","best"]:
        z=[r for r in result if r["point"]==point]
        print(point,len(z),sum(r["valid"] for r in z),sum(r["same"] for r in z),
            Counter(r['case'] for r in z if not r["same"]),flush=True)
        print([r['reason'] for r in z if not r['same']][:2],flush=True)
    with (boot.ROOT/'版本复核.csv').open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(['清单','方法','种子','首解或末解','后续版本合格','原分数','复验分数','所有指标完全一致','差异原因'])
        w.writerows([list(r.values()) for r in result])
    save(boot.ROOT/"对照版本指纹.json",sha)

if __name__=="__main__":main()
