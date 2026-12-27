"""Bounded genetic search with checked, per-standard-project restart records.

Short single-location trials only. Frozen intervals are used for one initial
candidate; they never become hard constraints for the rest of the population.
"""
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
from random import Random
from time import perf_counter
from .inputs import normalize
from .intake import inspect_plan
from .qualification import qualified
from .rapid import MaskNetwork
from .scoring import metrics,rank
from .timeline import audit_rows
from .verify import check_schedule


VERSION="G1"


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                            separators=(",",":"),allow_nan=False).encode("utf8")).hexdigest()


def load_record(path):
    try:
        return json.loads(Path(path).read_text("utf-8-sig"))
    except (ValueError,FileNotFoundError):
        return {}


def save_record(path,record):
    if not record or not _intact(record):
        raise ValueError("缺少可保存的已核验记忆")
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+".part")
    temp.write_text(json.dumps(record,ensure_ascii=False,separators=(",",":"),allow_nan=False),encoding="utf8")
    temp.replace(path)


def _intact(record):
    try:
        return (isinstance(record,dict) and record.get("version")==VERSION
                and isinstance(record.get("score"),dict) and isinstance(record.get("rows"),list)
                and isinstance(record.get("items"),dict) and isinstance(record.get("scope"),list)
                and isinstance(record.get("snapshot"),str) and
                digest({k:v for k,v in record.items() if k!="checksum"})==record["checksum"])
    except (KeyError,TypeError,ValueError):
        return False


def clean(data):
    if "experience_weights" in data:
        raise ValueError("次数、天数权重仅适用于常规试排和抢修查询，不能按简化偏好运行记忆搜索")
    if not data.get("orders") or "plans" in data or data.get("required_remaining"):
        raise ValueError("记忆搜索限完整单计划，补排范围请使用原清单复核")
    if (data.get("now") is not None or data.get("actual_begin") is not None or
            data.get("stage","draft") not in ("draft","planning","preparing") or any(
        data.get(k) for k in ("events","published_rows","published_briefings","actual_rows",
                               "actual_briefings","briefings","started","completed",
                              "locked","executed","scanned","now","frozen","issued"))):
        raise ValueError("在施、已下发或含外部任务时请使用联合排程和现场核验")
    if any(data.get(k) for k in ("certificates","required_certificates","certificate_requirements")):
        raise ValueError("额外证书要求须先转换为岗位有效资格")
    pre=inspect_plan(data)
    if pre["errors"]:
        raise ValueError("先处理维标和搭接异常 "+str(pre["errors"][0]))
    plan=normalize(pre["data"])
    if not plan.get("rules") and (plan["window"]>=1440 or any(
              any(w.get(k) for k in ("normal","overtime","shifts","shift","rest_periods","busy_locations"))
              for w in plan["workers"])):
        raise ValueError("长窗口、班次和历史到场约束须先提供工时规则")
    if plan.get("support_pool") or any(w.get("simulated") for w in plan["workers"]):
        raise ValueError("模拟增援人员须经增援入口核验，不能混入常规排班")
    if len({o.get("equipment",plan.get("equipment")) for o in plan["orders"]})>1:
        raise ValueError("多地点调度请使用联合入口")
    for o in plan["orders"]:
        for r in [o,*o["steps"]]:
            if any(key in r and r[key]!=plan.get(key) for key in ("unit","plant","plan")):
                raise ValueError("工单机组、厂部及计划号必须与单一场景一致")
            if r.get("equipment",o.get("equipment",plan.get("equipment")))!=o.get("equipment",plan.get("equipment")):
                raise ValueError("多地点需使用联合排程")
            if r.get("actual_begin") is not None or r.get("stage") in ("issued","executing") or any(
                r.get(k) for k in ("executed","issued","actual_rows","scanned","actual_begin",
                                    "certificates","certificate","required_certificates","certificate_requirements")):
                raise ValueError("已下发、执行或有额外证书要求的任务无法按短班重排")
            if any(r.get(field) for field in
                   ("pre_completed","locked","started","completed","scanned","has_briefing","briefing")):
                raise ValueError("交底或有已完成、锁定工序的计划不能按短班从头重排")
            if "earliest" in r or "latest_finish" in r:
                raise ValueError("含工序独立窗口，须改用联合入口")
    if plan["window"]//plan["tick"]>2880:
        raise ValueError("短班时隙过多，请核对输入单位")
    return plan


def _scope(data):
    return [data.get(k) for k in ("plant","unit","type")]


def _temporary(data):
    markers=("patches","temporary","decisions","temporary_decisions","temporary_exceptions",
             "approved_exception","temporary_exception","required_remaining","exceptions","exception")
    return any(data.get(k) for k in markers) or any(
        any(item.get(k) for k in markers) for o in data["orders"] for item in [o,*o["steps"]])


def stamps(data):
    names={o["id"]:o["standard"] for o in data["orders"]}
    adjacent=defaultdict(set)
    for a,b in data.get("mutex",[]):
        adjacent[a].add(names[b])
        adjacent[b].add(names[a])
    result={}
    for o in data["orders"]:
        oid=o["id"]
        normalized={k:v for k,v in o.items() if k not in ("id","requires")}
        links=sorted((names[d["order"]],d["at"],d["node"]) for d in o.get("requires",[]))
        result[oid]=digest([normalized,links,sorted(adjacent[oid])])
    return result


def _encode(net,genes,rows,signatures,score):
    d=net.data
    if not all(_scope(d)) or _temporary(d):
        return None
    items={}
    for oid,order in net.orders.items():
        items[order["standard"]]=dict(stamp=signatures[oid],order=oid,
            selection=genes[net.oid[oid]],rotation=genes[net.tail+net.oid[oid]],
            steps={s["id"]:genes[net.sid[oid,s["id"]]] for s in order["steps"]})
    record=dict(scope=_scope(d),version=VERSION,snapshot=digest(d),equipment=d.get("equipment"),
                items=items,rows=deepcopy(rows),score=score)
    record["checksum"]=digest(record)
    return record


def _restore(net,record,signatures):
    d=net.data
    info=dict(reason="未提供记忆",hit=False,matched=0,pinned=0,restored_steps=0,
              exact_reuse=False,used_for_search=False,winning_origin=None)
    if record is None:
        return info,None,[]
    if not _intact(record):
        info.update(reason="格式、版本或校验值无效")
        return info,None,[]
    if not all(_scope(d)) or record.get("scope")!=_scope(d) or _temporary(d):
        info.update(reason="机组类型不匹配、标识不全或有临时调整")
        return info,None,[]
    if ("equipment" in record and record["equipment"]!=d.get("equipment")) or (
            "equipment" not in record and record["snapshot"]!=digest(d)):
        info.update(reason="设备已变更或旧档缺设备标识")
        return info,None,[]
    base=[0.0]*net.length
    mapping={}
    for oid,o in net.orders.items():
        old=record["items"].get(o["standard"])
        if not old or old["stamp"]!=signatures[oid]:
            continue
        mapping[old["order"]]=oid
        base[net.oid[oid]]=old["selection"]
        base[net.tail+net.oid[oid]]=old["rotation"]
        for s in o["steps"]:
            base[net.sid[oid,s["id"]]]=old["steps"][s["id"]]
    if not mapping or any(type(v) not in (float,int) or not 0<=v<1 for v in base):
        info.update(reason="无兼容标准项目或基因无效")
        return info,None,[]
    grouped=defaultdict(list)
    invalid=set()
    for row in record["rows"]:
        oid=mapping.get(row["order"])
        if oid is None:
            continue
        a,b=row["begin"],row["finish"]
        if (a<d["delivery"] or b>d["window"]-d["restart"] or a%net.tick or b%net.tick):
            invalid.add(oid)
        for trade,ids in row["crew"].items():
            for wid in ids:
                w=net.workers.get(wid)
                if not w or not qualified(w,trade,a,b) or not any(x<=a and b<=y for x,y in w["available"]):
                    invalid.add(oid)
                elif trade in net.steps[oid,row["step"]].get("grades",{}):
                    level,n=net.steps[oid,row["step"]]["grades"][trade]
                    if sum(net.workers.get(i,{}).get("trades",{}).get(trade,-1)>=level for i in ids)<n:
                        invalid.add(oid)
        grouped[oid].append(dict(row,order=oid))
    valid=set(grouped)-invalid
    while True:
        bad={k for k in valid if not net.ancestors[k]<=valid}
        if not bad:
            break
        valid-=bad
    rows=[r for oid in sorted(valid) for r in grouped[oid]]
    # Verification of a subset only allows it to be a seed. P0 on the full input
    # is independently checked before the candidate can be accepted.
    subset=dict(d,orders=[o for o in d["orders"] if o["id"] in valid],
                mutex=[p for p in d.get("mutex",[]) if set(p)<=valid])
    if check_schedule(subset,rows,required=valid):
        valid=set()
        rows=[]
    info.update(hit=record["snapshot"]==digest(d),matched=len(mapping),pinned=len(valid),
                restored_steps=len(rows),reason="已按标准项目、版本、节点和当前可用人员筛选")
    return info,base,rows


def validate(d,rows):
    errors=check_schedule(d,rows)
    if not errors and d.get("rules"):
        a=audit_rows(d,rows)
        errors+=a["errors"]+a["warnings"]
    return errors


def solve(data, *, record=None, seed=113, evaluations=600, seconds=None,
          population=24, replay_only=False, trace_at=(8,60,240,600), callback=None,
          on_improve=None, retain=False, diversify=False):
    """One steady-state GA call. A budget counts decoding attempts, not generations."""
    if type(evaluations) is not int or evaluations<1 or type(population) is not int or population<4:
        raise ValueError("评估次数至少 1，种群至少 4")
    if seconds is not None and (not math.isfinite(seconds) or seconds<=0):
        raise ValueError("时间预算须为正")
    begin=perf_counter()
    d=clean(data)
    net=MaskNetwork(d)
    signatures=stamps(d)
    try:
        memory,warm,kept=_restore(net,record,signatures)
    except (KeyError,ValueError,IndexError,TypeError,AttributeError):
        memory,warm,kept=_restore(net,{},signatures)
    result=dict(status="unknown",seed=seed,budget=evaluations,limit=seconds,population=population,
                origin=digest(d),memory=memory,verified=False,optimality_proven=False,
                setup_seconds=perf_counter()-begin,checks=0,attempts=0,crossovers=0,
                milestones={},improvements=[],first_seconds=None,
                hours="复核启用" if d.get("rules") else "未提供个人工时规则")
    if replay_only and memory["hit"] and warm is not None:
        issues=validate(d,kept)
        if not issues and metrics(d,kept)==record["score"] and (
                seconds is None or perf_counter()-begin<=seconds):
            memory.update(exact_reuse=True,winning_origin="replay")
            result.update(status="revalidated",verified=True,rows=kept,checks=1,
                          score=metrics(d,kept),seconds=perf_counter()-begin,record=record)
            result["first_seconds"]=result["seconds"]
            return result
    layers=[]
    if retain and kept:
        from .reuse import retention_sets
        layers=retention_sets(net,kept)
    decoders=[net]
    if diversify:
        from .reuse import diversified
        decoders=[net,diversified(net,"specialist"),net,diversified(net,"explore")]
    if retain or diversify:
        result["strategies"]=dict(retain=retain,diversify=diversify,
            layers=[len(x[0]) for x in layers],repairs=0,repairs_decoded=0,winning_fixed=0)
    rng=Random(seed)
    elite=[]
    champion=best=None
    length=net.length
    def select():
        return min(rng.choices(elite,k=3),key=lambda e:e[0])
    for i in range(evaluations):
        if seconds is not None and perf_counter()-begin>=seconds:
            break
        pinned=()
        if i<population or len(elite)<2:
            genes=[0.0]*length if i==0 else [rng.random() for _ in range(length)]
            if i%3==1:
                # Compact assignment and rotated assignments coexist in the initial population.
                genes[net.tail:]=[0.0]*len(net.orders)
            label="sgs" if i==0 else "random"
            if warm is not None and i in (0,1):
                genes=warm.copy()
                pinned=kept if i==0 else ()
                label="repair" if pinned else "history"
                memory["used_for_search"]=True
            elif warm is not None and i==2:
                genes=[0.0]*length
                label="sgs"
        else:
            f=select()
            g=select()
            genes=[u if rng.random()<0.7 else v for u,v in zip(f[1],g[1])]
            for _ in range(max(1,length//rng.choice([20,60,200]))):
                genes[rng.randrange(length)]=rng.random()
            if i%5==0:
                genes[net.tail:]=[0.0]*len(net.orders)
            label="cross"
            result["crossovers"]+=1
        fixed=memory["pinned"] if pinned else 0
        if layers and (i<len(layers) or i%3==0):
            layer=layers[i if i<len(layers) else (i//3)%len(layers)]
            fixed,pinned=len(layer[0]),layer[1]
            if i<len(layers):
                genes=warm.copy()
            label="repair"
            result["strategies"]["repairs"]+=1
        rows=decoders[i%len(decoders)].decode(genes,pinned)
        result["attempts"]+=1
        if rows is not None:
            if layers and pinned:
                result["strategies"]["repairs_decoded"]+=1
            score=metrics(d,rows)
            key=rank(score)
            if best is None or key<best or (layers and pinned and
                    (not result.get("stable") or (-fixed,key)<(-result["stable"]["fixed"],tuple(result["stable"]["rank"])))):
                errors=validate(d,rows)
                result["checks"]+=1
                if errors:
                    result["last_rejection"]=errors[:4]
                    if not check_schedule(d,rows):
                        continue
                    raise ValueError("候选排程违反硬约束 "+str(errors[:2]))
                t=perf_counter()-begin
                if seconds is not None and t>seconds:
                    break
                if layers and pinned:
                    alt=result.get("stable")
                    if not alt or (-fixed,key)<(-alt["fixed"],tuple(alt["rank"])):
                        result["stable"]=dict(fixed=fixed,rank=list(key),at=i+1,score=score,rows=rows,verified=True)
            if best is None or key<best:
                if "strategies" in result:
                    result["strategies"]["winning_fixed"]=fixed
                best=key
                champion=genes.copy()
                memory["winning_origin"]=label
                result.update(status="feasible",verified=True,score=score,rows=rows)
                if result["first_seconds"] is None:
                    result["first_seconds"]=t
                result["improvements"].append(dict(at=i+1,seconds=t,source=label,
                     count=len(score["selected"]),rank=list(key),people=score["people"]))
                if on_improve is not None:
                    on_improve(result["improvements"][-1],rows,score)
            elite.append((key,genes))
            elite.sort(key=lambda e:e[0])
            del elite[population:]
        if i+1 in trace_at or i+1==evaluations:
            result["milestones"][str(i+1)]=dict(seconds=perf_counter()-begin,rank=list(best) if best else None)
            if callback is not None:
                callback(result)
    if "stable" in result:
        stable=result["stable"]
        stable["priority_gap"]={k:result["score"][k]-stable["score"][k] for k in ("p1","p2")}
    if champion is not None:
        result["record"]=_encode(net,champion,result["rows"],signatures,result["score"])
    result["seconds"]=perf_counter()-begin
    return result


def compare(data, *, record, seed=113, evaluations=600, seconds=None, retain=False, diversify=False):
    """Run both starts separately with the same per-search budget. Fail closed."""
    start=perf_counter()
    d=clean(data)
    trials={}
    choices=[]
    for name,state in (("cold",None),("warm",record)):
        r=solve(data,record=state,seed=seed,evaluations=evaluations,seconds=seconds,
                retain=retain and name=="warm",diversify=diversify)
        if r["verified"]:
            # Recompute from the proposed rows before ranking either branch.
            if validate(d,r["rows"]) or metrics(d,r["rows"])!=r["score"]:
                raise ValueError("双路复验未通过 "+name)
            choices.append((rank(r["score"]),name,r))
        trials[name]=r
    if choices:
        _,name,top=min(choices,key=lambda c:(c[0],c[1]))
    else:
        name,top=None,trials["cold"]
    side={k:{field:v for field,v in r.items() if field!="record"} for k,r in trials.items()}
    return dict(top,comparison=dict(winner=name,budget_per_run=evaluations,seconds_per_run=seconds,
                total_seconds=perf_counter()-start,total_attempts=sum(r["attempts"] for r in trials.values()),
                tie=len(choices)==2 and choices[0][0]==choices[1][0],
                history_applied=trials["warm"]["memory"]["used_for_search"],
                policy="必做全满足后，依次比较优先数、可延期数、复机时间、匹配罚分。平局用从头排。",
                runs=side))
