"""Exhaustive independent truth for tiny plans, plus an infeasible joint control."""
from time import perf_counter
from collections import Counter
from bench import V7,OUT,SHORT,MAIN,read,save,prepare,digest,score
from planner.memory_ga import clean
from tools.ga_oracle import enumerate_legal,placement
import short_search,short_exact,joint_search,joint_exact

def must(ok,why):
    if not ok: raise AssertionError(why)


def audit(make=False):
    results={k:Counter() for k in SHORT}
    count=0
    witness=OUT/'oracle'/'tiny.json.gz'
    saved={} if make else read(witness)
    feasible=infeasible=0
    for p in sorted((V7/'results/ga/oracle').glob('case-*.json')):
        obj=read(p)
        raw=obj["plan"]
        d=clean(raw)
        legal=enumerate_legal(raw)
        optimum=min(legal.values()) if legal else None
        count+=len(legal)
        feasible+=bool(legal)
        infeasible+=not bool(legal)
        for method in SHORT:
            tag=p.name+'/'+method
            if make:
                proposals=[]
                def capture(rows,b,meta):
                    elapsed=perf_counter()-start
                    if elapsed<=.12:proposals.append((elapsed,rows))
                start=perf_counter()
                st=short_search.run(d,method,obj["seed"],start+.12,capture)
                best=min(proposals,key=lambda a:legal[placement(a[1])]) if proposals else None
                saved[tag]=dict(input=digest(raw),seed=obj["seed"],status=st.get("status"),
                        proved=st.get("optimality_proven",False),
                        proposal=best)
            r=saved[tag]
            must(r["input"]==digest(raw) and r["seed"]==obj["seed"],tag)
            t=results[method]
            t['cases']+=1
            if r["proposal"] is None:
                if optimum is not None:t["missed_feasible"]+=1
                else:t["no_false_witness"]+=1
                if r["status"]=="infeasible":
                    must(not legal,tag+" false infeasible")
                    t['proved_infeasible']+=1
                continue
            elapsed,rows=r["proposal"]
            must(0<=elapsed<=.12 and legal and placement(rows) in legal,tag+" illegal solution")
            z=score(d,rows,[])
            k=legal[placement(rows)]
            must(list(k)==z['rank'] and k>=optimum,tag+" rank")
            if r['proved']:must(k==optimum,tag+" false proof")
            t["feasible"]+=1
            t["matched"]+=int(k==optimum)
            t["priority"]+=int(k[:2]==optimum[:2])
    must((feasible,infeasible,count,len(saved))==(33,6,50431,39*len(SHORT)),"oracle sample coverage")
    if make:save(witness,saved)
    shortage=read(V7/'results/shared_probe/shortage.input.json')
    shortage['briefing_strategy']='release'
    joint={}
    for m in MAIN:
        f=OUT/"oracle"/(m+".json")
        if make:
            proposed=[]
            call=joint_exact.run if m in ("CP","MIP","ALNS_CP") else joint_search.run
            start=perf_counter()
            stats=call(shortage,m,113,start+2,lambda *z:proposed.append(z))
            save(f,dict(input=digest(shortage),method=m,reported=len(proposed),stats=stats))
        r=read(f)
        must(r["method"]==m and r["input"]==digest(shortage) and r["reported"]==0,"joint shortage false positive")
        joint[m]=r["reported"]
    summary=dict(feasible=feasible,infeasible=infeasible,legal=count,budget=.12,runs=len(saved),results=results,
                 shortage=joint,shortage_budget=2)
    if make: save(OUT/"oracle/summary.json",summary)
    else:must(summary==read(OUT/"oracle/summary.json"),"oracle summary")
    return summary

if __name__=="__main__":
    import sys
    prepare()
    print(audit("--generate" in sys.argv))
