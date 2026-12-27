"""Additional acceptance of the two legacy 60/300-second staffed-day gates."""
from __future__ import annotations
from contextlib import redirect_stdout
import io,sys
from time import perf_counter,process_time
from bench import ROOT,V7,read,save,prepare,stamp,digest,CORE
from race import OUT,sha,hybrid
from check import require
from tools.full_review import hours_case
from tools.timed import search

T=(60,300)
CASES=("T03","T04")
D=OUT/"hours"


def run(c,engine):
    d=hours_case(c)
    start=stamp()
    last={}
    def accept(t,rows):
        for x in T:
            if t<=x:last[str(x)]=dict(seconds=t,rows=rows)
    cpu=process_time()
    before=perf_counter()
    if engine=="V7":
        with redirect_stdout(io.StringIO()):
            out=search(d,T,seed=113,on_verified=lambda t,rows,score:accept(t,rows))
        first=out['progress'][0]['seconds'] if out["progress"] else None
    else:
        out=hybrid.solve(d,seconds=max(T),seed=113,keep_memory=False,
                   progress=lambda e,rows,briefs:accept(e['at'],rows))
        first=out.get("first_at")
        require(not out.get('solver_error'),"V8 optimisation failure")
    elapsed=perf_counter()-before
    cpu=process_time()-cpu
    require(d==hours_case(c),c)
    report=dict(case=c,engine=engine,input=digest(d),seed=113,core=CORE,started=start,
              ended=stamp(),cpu=cpu,elapsed=elapsed,first=first,checks=last)
    for x in last.values():
        q=hybrid.score(hybrid.context(d),x["rows"],[])
        x.update(count=q["count"],rank=q["rank"],people=q["people"],required=len(q["required"]))
    save(D/(c+engine+".json.gz"),report)


def signature():
    return dict(source=sha(ROOT/"hours.py"),v7={k:sha(V7/("tools/"+k+".py")) for k in ("timed","full_review")},
                main_protocol=sha(OUT/"protocol.json"),limits=list(T),cases=list(CASES))


def verify():
    require(read(D/'protocol.json')==signature(),"hours protocol")
    rows=[]
    for c in CASES:
        d=hours_case(c)
        for eng in ('V7','V8'):
            a=read(D/(c+eng+".json.gz"))
            require([a["case"],a["engine"],a["input"],a["seed"],a["core"]]==[c,eng,digest(d),113,CORE],c)
            for t in T:
                z=a["checks"][str(t)]
                require(0<a['first']<=z["seconds"]<=t,(c,eng,t))
                score=hybrid.score(hybrid.context(d),z["rows"],[])
                require(score["hours_checked"] and all(z[k]==score[k] for k in ("people","rank","count"))
                         and z['required']==len(score['required']), (c,eng,t))
                rows.append(dict(case=c,engine=eng,budget=t,first=a["first"],
                         **{k:v for k,v in z.items() if k!="rows"}))
    return rows


def main():
    import short_hybrid
    env=prepare()
    require(env==read(OUT/'protocol.json')["env"],"machine")
    path=D/"protocol.json"
    if path.exists():require(read(path)==signature(),"configuration changed")
    else:save(path,signature())
    for c in CASES:
        for eng in (('V7','V8') if c=='T03' else ('V8','V7')):
            if not (D/(c+eng+".json.gz")).exists():
                if (ROOT/'PAUSE').exists():raise SystemExit("暂停")
                print(stamp(),c,eng,'START',flush=True)
                run(c,eng)
                print(stamp(),c,eng,'DONE',flush=True)
    summary=verify()
    save(ROOT/"evidence/hours.json",summary)
    print(summary)


if __name__=="__main__":
    if "--verify" in sys.argv:
        require(verify()==read(ROOT/"evidence/hours.json"),"checkpoint file differs")
        print("PASS T03 T04 V7/V8 x 60/300")
    else:main()
