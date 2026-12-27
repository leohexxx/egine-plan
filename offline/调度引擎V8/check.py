"""Read-only acceptance. Re-evaluate stored schedules with V7 R4 independently of the search."""
from __future__ import annotations
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
import bench
import hybrid
from race import (ROOT, V7, OUT, E, OLD, CASES, PARENTS, file, cases, read, sha,
                  schedule, snapshots, data_for, digest)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def timing(r, c, s, t, signature):
    label=(c,s,r.get('tag',r.get("method")))
    require((r["case"],r["seed"],r['budget'],r['core'],r["input"])==
            (c,s,t,bench.CORE,signature), ("protocol",label))
    require(datetime.fromisoformat(r["start"]) <= datetime.fromisoformat(r["end"]),label)
    require(0<=r["cpu"] and 0<r['elapsed'] and math.isfinite(r['elapsed']),label)
    prev=None
    for a in r["trace"]:
        require(0<=a['at']<=t and (not prev or
                (prev['at']<=a['at'] and prev['rank']>a['rank'])),("submission",label))
        prev=a
    require(bool(r["verified"]) == bool(prev), ("status",label))


def check_plan(data, plan, event, kind):
    rows=plan["rows"]
    talks=plan["briefings"]
    if "sha" in event:
        require(digest(dict(rows=rows,briefings=talks))==event["sha"],kind)
    if "checksum" in event:
        require(hybrid.fingerprint([rows,talks])==event["checksum"],kind)
    actual=hybrid.score(data,rows,talks)
    require(actual["rank"]==event['rank'],("rank",kind,actual["rank"],event["rank"]))
    if "sha" in event:
        for k in ("count","people"):
            require(event[k]==actual[k],(kind,k))
        require(len(actual['required'])==event["required"],(kind,"required"))
        if "plans" in data:
            for k in ("transfer","overtime"):
                require(event[k]==actual[k],(kind,k))
    else:
        for k,v in actual.items():
            # Cast the same way as evidence JSON serialisation (tuples, integer keys).
            if k in plan and k not in ("rows","briefings"):
                require(digest(plan[k])==digest(v),("inconsistent output",kind,k))
        for k in ("count","people","finish","overtime","transfer"):
            require(event[k]==actual[k],(kind,k))
    return actual


def reference_audit():
    report=read(E/"report.json")
    spec=read(OUT/"reference/protocol.json")
    require(spec["runner"]==sha(ROOT/"reference.py") and spec['ref_sha']==sha(E/'report.json'),"reference source")
    require(spec["environment"]==report["environment"],"reference machine")
    expected=[[g['case'],m,g['seed'],g['budget']] for g in report['groups'] for m in g['winners']]
    require(expected==spec['tasks'] and len(expected)==69,"historical co-winners")
    require(len(list((OUT/"reference").glob("*/*.json.gz")))==len(expected),"reference count")
    signature={r["case"]:r["input"] for r in report["evidence"]}
    base={ (r["case"],r['method'],r["seed"]):r for r in report['evidence'] }
    verified=Counter()
    last=None
    for c,m,s,t in expected:
        if c!=last:
            raw=data_for(c)
            require(digest(raw)==signature[c],(c,"input"))
            d=hybrid.context(raw)
            last=c
        for name,p in (("historical",OLD/base[c,m,s]["file"]),
                       ("reference",bench.path_for(OUT/'reference',c,m,s))):
            r=read(p)
            timing(r,c,s,t,signature[c])
            require(r["method"]==m,p)
            require(all(sha(OLD/(k+".py"))==v for k,v in r["code"].items()),("algorithm source",p))
            if name=="historical":
                require(r['trace'][-1]["rank"]==base[c,m,s]['rank'],p)
            if not r["trace"]:
                require(r["best"] is None and r["first"] is None and name=="reference",p)
                verified["unknown"]+=1
                continue
            for key,n in (("first",0),("best",-1)):
                check_plan(d,r[key],r["trace"][n],(name,c,m,s,key))
                verified[name]+=1
    print("V7 R4 校验器复查历史和本次参照的首案、末案",dict(verified),flush=True)
    return verified


def check_memory(r,c,s,d):
    tag=r["tag"]
    parent=c if tag=="repeat" else PARENTS[c] if tag in ("change","legacy") else None
    require(parent==r["parent"],("parent",c,s))
    if parent:
        path=file("memory",parent,s) if tag!="legacy" else V7/"results/ga/paired"/parent[1:]/"parent.json"
        require(sha(path)==r["history_sha"],("history source",c,s))
        if tag=="legacy":
            content=hybrid.import_v7(data_for(parent),read(path))
        else:
            content=read(path)
            require(read(file("cold",parent,s))["end"]<=r["start"],("history chronology",c,s))
        ancestor,state=hybrid.read_memory(content,d,"company")
        require(ancestor and state==("same" if tag=='repeat' else "changed"),("archive signature",c,s,state))
        if tag=="repeat":
            cold=read(file("cold",c,s))
            require(r["history"]=="replayed",("exact state",c,s,r["history"]))
            for choice in ("primary","balanced"):
                for k in ("rows","briefings","rank"):
                    require(r[choice][k]==cold[choice][k],("changed replay",c,s,choice,k))
        else:
            require(r["history"]=="changed",("mutation state",c,s,r["history"]))
    else:
        require(not r['history_sha'] and r['history']=='cold',("history leakage",c,s))
    if tag=="cold" and r["verified"]:
        item,state=hybrid.read_memory(file("memory",c,s),d,"company")
        require(state=="same" and item["raw"]==r["input"],("memory",c,s,state))
        for k in ("rows","briefings","rank"):
            require(item[k]==r["primary"][k],("archive mismatch",c,s,k))


def verify_v8():
    spec=read(OUT/'protocol.json')
    ref=read(OUT/'reference/protocol.json')
    require(spec["env"]==ref["environment"] and spec["engine"]==ref["source"],"R4 or machine mismatch")
    for k,v in snapshots().items():
        require(v==spec[k],("snapshot",k))
    require([list(x) for x in schedule()]==spec["tasks"] and len(spec["tasks"])==107,"V8 task list")
    n=Counter()
    last=None
    finish=max(read(p)["end"] for p in (OUT/"reference").glob("*/*.json.gz"))
    for tag,c,s,t in schedule():
        if c!=last:
            d=hybrid.context(data_for(c))
            last=c
        r=read(file(tag,c,s))
        require(r['tag']==tag and not r.get("solver_error") and r["start"]>=finish,("serial",tag,c,s))
        finish=r["end"]
        require(r["objective"]=="time" and r["scope"]=="company" and r["automatic_release"] is False,
                ("comparison",tag,c,s))
        timing(r,c,s,t,spec["inputs"][c])
        require(r['model_input']==hybrid.fingerprint(d),("engine input",tag,c,s))
        check_memory(r,c,s,d)
        n[tag]+=1
        if not r["verified"]:
            require(not r["business_verified"] and not r.get("primary"),("unknown",c,s))
            n["unknown"]+=1
            continue
        for key,event in (("first",r["trace"][0]),("primary",r["trace"][-1]),("balanced",r["balanced"])):
            a=check_plan(d,r[key],event,(tag,c,s,key))
            require(a['hours_checked']==r['business_verified'],("hours",tag,c,s))
            n["verified_plans"]+=1
        require(r["first_at"]==r['trace'][0]['at'] and r["best_at"]==r['trace'][-1]['at'],("clock",c,s))
        pa,ba=r["primary"]["rank"],r["balanced"]["rank"]
        require(pa<=ba and pa[:2]==ba[:2] and ba[2]<=pa[2]+r["tolerance"] and ba[3]<=pa[3],("tolerance",c,s))
        require(r["balanced"]["at"]+r["read_seconds"]<=t,("balanced deadline",c,s))
        n["full_hours" if r["business_verified"] else "model_only"]+=1
    print("V8 主方案、平衡方案、首案、时限与历史源复验",dict(n),flush=True)
    return n


def main():
    reference_audit()
    verify_v8()
    print("PASS")

if __name__=="__main__":
    main()
