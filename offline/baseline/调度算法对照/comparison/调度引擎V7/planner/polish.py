"""Move operations within existing slack to improve fit, retaining the selected orders."""
from collections import defaultdict
from time import perf_counter
from .memory_ga import clean,validate,digest,_intact
from .scoring import metrics,penalty,rank
from .rapid import MaskNetwork


def improve(data,result,seconds=5):
    """One pass, optional. Roll back the whole pass if individual timeline checks fail."""
    start=perf_counter()
    if not result["verified"] or not result.get("rows"):
        return result
    d=clean(data)
    if (validate(d,result["rows"]) or metrics(d,result["rows"])!=result["score"] or
            digest(d)!=result["origin"]):
        raise ValueError("仅可微调同一输入下复核通过的结果")
    if result.get("record") and (not _intact(result["record"]) or
            result["record"]["snapshot"]!=digest(d) or result["record"]["score"]!=result["score"]):
        raise ValueError("来源记忆核验失败")
    net=MaskNetwork(d)
    q=net.tick
    old=result["score"]
    rows={(r["order"],r["step"]):r for r in result["rows"]}
    finish=(old["resume"]-d["restart"])//q
    busy=[0]*net.end
    by_order=defaultdict(list)

    def mark(r,add):
        mask=sum(net.bit[wid] for ids in r["crew"].values() for wid in ids)
        for i in range(r["begin"]//q,r["finish"]//q):
            if add:
                busy[i]|=mask
            else:
                busy[i]&=~mask

    def value(oid,crew):
        return sum(penalty(d,net.orders[oid],net.workers[w],trade) for trade,
                   ids in crew.items() for w in ids)

    for key,r in rows.items():
        mark(r,True)
        by_order[key[0]].append(key)
    moves=tried=0
    for key,r in sorted(rows.items(),key=lambda kv:(-value(kv[0][0],kv[1]["crew"]),kv[0])):
        if perf_counter()-start>=seconds:
            break
        oid=key[0]
        best=value(oid,r["crew"])
        if best<=0:
            continue
        candidate=r
        mark(r,False)
        earliest=max((rows[p]["finish"]//q for p in net.pred[key]),default=net.first)
        last=min((rows[p]["begin"]//q for p in net.succ[key] if p in rows),default=finish)
        duration=net.duration[key]
        for t in sorted(range(earliest,last-duration+1),key=lambda t:abs(t-r["begin"]//q)):
            a,b=t*q,(t+duration)*q
            if any(a<rows[s]["finish"] and rows[s]["begin"]<b
                   for other in net.mutex[oid] for s in by_order[other]):
                continue
            occupied=0
            for i in range(t,t+duration):
                occupied|=busy[i]
            tried+=1
            match=net._match(net.roles[key],t,occupied,0)
            if match:
                cost=value(oid,match[1])
                if cost<best:
                    best=cost
                    candidate=dict(r,begin=a,finish=b,crew=match[1])
                    if best==0:
                        break
        rows[key]=candidate
        mark(candidate,True)
        moves+=int(r!=candidate)
    proposed=sorted(rows.values(),key=lambda r:(r["begin"],r["order"],r["step"]))
    errors=validate(d,proposed)
    score=metrics(d,proposed)
    take=(not errors and score["selected"]==old["selected"] and rank(score)<rank(old))
    note=dict(before=list(rank(old)),after=list(rank(score if take else old)),tried=tried,
              accepted=take,moved=moves if take else 0,seconds=perf_counter()-start,errors=errors[:3])
    out=dict(result,polish=note)
    if take:
        out.update(rows=proposed,score=score)
        if out.get("record"):
            record=dict(out["record"],rows=proposed,score=score)
            del record["checksum"]
            record["checksum"]=digest(record)
            out["record"]=record
    return out
