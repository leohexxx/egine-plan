"""Measure how many additional single-skill workers yield a verified joint plan."""
from .ga_study import FOLDER,read,dump
from planner.dispatch import prepare
from planner.support_scale import search,replay as verify


OUT=FOLDER.parent/"support_probe"


def make():
    d=read(OUT.parent/"shared_probe/shortage.input.json")
    req=prepare(d)[3]
    for p in d["plans"]:
        p["orders"]=[o for o in p["orders"] if o["id"] in req]
    # Two distinct simulation IDs per calendar. All windows remain unchanged.
    d["support_pool"]=[dict(id=f"S{i:02d}",trades={"焊工":3},normal=[[a,b]],overtime=[[a-60,a],[b,b+90]])
        for i,(a,b) in enumerate([(420,1020),(540,1140),(780,1380),(780,1380)]*2)]
    return d


def _summary(d,r):
    if not verify(d,r)["ok"]:
        raise AssertionError("联合增援复核不通过")
    summary=dict(trials=len(r["trials"]),eligible=len(d["support_pool"]),regular=len(d["workers"]),
             seconds=r["seconds"],accepted=r["accepted"],orders=len(prepare(d)[0]),steps=len(prepare(d)[2]),
             plans=len(d["plans"]),optimality_proven=r["optimality_proven"],scope=r["scope_note"])
    for label in ("support","time","overtime"):
        q=r[label]
        st=q["support"]
        details={k:q[k] for k in ("added","by_trade","added_minutes","people","makespan","overtime","transfer")}
        details.update(rows=len(q["rows"]),briefings=len(q["briefings"]),
            multi_order=sum(len({p.get("order") for p in w["periods"] if p["kind"]=="work"})>1 for w in st.values()),
            multi_unit=sum(len({p.get("unit") for p in w["periods"] if p["kind"]=="work"})>1 for w in st.values()),
            support_components={k:sum(w[k] for w in st.values()) for k in ("work","transfer","wait","briefing")})
        summary[label]=details
    return summary


def generate():
    d=make()
    r=search(d,seconds=180,limit=176)
    report=_summary(d,r)
    dump(OUT/"input.json",d)
    dump(OUT/"solution.json",r)
    dump(OUT/"summary.json",report)


def replay():
    d=read(OUT/"input.json")
    r=read(OUT/"solution.json")
    data=_summary(d,r)
    if d!=make() or data!=read(OUT/"summary.json"):
        raise AssertionError("联合增援样例或汇总不一致")
    return data


if __name__=="__main__":
    generate()
    print(replay())
