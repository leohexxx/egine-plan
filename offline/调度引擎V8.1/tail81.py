"""Move the tied terminal steps and their binding predecessors one tick earlier.

Only applied to a verified, ordinary company roster for the time objective.
Workers, briefing assignments, durations, segment boundaries within an operation
and the set of selected orders are never changed. All offers require a full
business recheck against the unmodified roster input.
"""
from collections import defaultdict
from time import perf_counter
import v81base
import hybrid


def _proposals(d, rows):
    """Build a local backward closure. Recheck external and personnel constraints later."""
    tick = d["tick"]
    windows, tasks, starts, finishes = {}, {}, {}, {}
    incoming, depends, tails = defaultdict(list), defaultdict(list), defaultdict(list)
    rows_by_step = defaultdict(list)
    for r in rows:
        k = (r["order"], r["step"])
        starts[k] = min(starts.get(k,r["begin"]),r["begin"])
        finishes[k] = max(finishes.get(k,r["finish"]),r["finish"])
        rows_by_step[k].append(r)
    for p in d["plans"]:
        head = p["begin"] + p["delivery"]
        for o in p["orders"]:
            oid = o["id"]
            for s in o["steps"]:
                k = (oid,s["id"])
                if k not in starts:
                    continue
                tasks[k] = s
                windows[k] = head
                incoming[oid,s["end"]].append(k)
                tails[p["plan"]].append(k)
            for link in o.get("requires",[]):
                depends[oid,link["at"]].append((link["order"],link["node"]))
    proposals = []
    for pid,steps in tails.items():
        end = max(finishes[k] for k in steps)
        terminal = [k for k in steps if finishes[k]==end]
        todo = terminal[:]
        moving = set(todo)
        slack = end
        feasible = True
        while todo:
            k = todo.pop()
            target = starts[k]-tick
            if target < windows[k]:
                feasible = False
                break
            entry = (k[0], tasks[k]["start"])
            slack = min(slack,target-windows[k])
            # Include every branch reaching the same node, including explicit
            # cross-order prerequisites. Do not move a single split segment.
            for node in [entry,*depends[entry]]:
                for pred in incoming[node]:
                    if pred in moving:
                        continue
                    if finishes[pred] > target:
                        moving.add(pred)
                        todo.append(pred)
                    else:
                        slack = min(slack,target-finishes[pred])
        if feasible:
            nrows = sum(len(rows_by_step[k]) for k in moving)
            proposals.append((len(terminal),nrows,-slack,str(pid),moving))
    return sorted(proposals,key=lambda x:x[:4])


def _shift(rows, moving, tick):
    return [dict(r,begin=r["begin"]-tick,finish=r["finish"]-tick)
            if (r["order"],r["step"]) in moving else r for r in rows]


def polish(d, primary, until, emit):
    """Use an absolute perf_counter deadline. A callback may veto the offer."""
    start = perf_counter()
    stats = dict(attempts=0,improvements=0,rejected=0,late=0,saved_minutes=0,
                 elapsed=0.,moves=[],status="skipped")
    if (start>=until or not primary or not d.get("plans") or
            not isinstance(d.get("tick"),int) or d["tick"]<=0 or
            d.get("resource_mode","off")!="off" or hybrid.memory_blocked(d)):
        return stats
    current = primary
    tick = d["tick"]
    # The callback performs a second recheck. Leave space for that pass too.
    reserve = max(.015,.00040*sum(len(p["orders"]) for p in d["plans"]))
    stats["status"] = "stalled"
    while perf_counter()+reserve < until:
        advanced = False
        for nt,nr,_,pid,moving in _proposals(d,current["rows"]):
            if perf_counter()+reserve >= until:
                stats["status"] = "budget"
                break
            before = perf_counter()
            rows = _shift(current["rows"],moving,tick)
            talks = current["briefings"]
            stats["attempts"] += 1
            try:
                candidate = hybrid.score(d,rows,talks,"time","company")
            except hybrid.ERR:
                stats["rejected"] += 1
                reserve = max(reserve,1.1*(perf_counter()-before))
                continue
            cost = perf_counter()-before
            reserve = max(reserve,2.1*cost)
            if (candidate["rank"][:2] != current["rank"][:2]
                    or candidate["rank"][2] >= current["rank"][2]):
                stats["rejected"] += 1
                continue
            if perf_counter()+1.05*cost >= until:
                stats["late"] += 1
                stats["status"] = "budget"
                break
            if emit(rows,talks,dict(phase="tail")) is False:
                stats["rejected"] += 1
                continue
            if perf_counter()>=until:
                stats["late"] += 1
                stats["status"] = "budget"
                break
            gain = current["rank"][2]-candidate["rank"][2]
            stats["saved_minutes"] += gain
            stats["improvements"] += 1
            if len(stats["moves"]) < 12:
                stats["moves"].append(dict(plan=pid,tied=nt,segments=nr,
                       orders=len({k[0] for k in moving}),minutes=gain))
            current = candidate
            advanced = True
            break
        if not advanced:
            break
    else:
        stats["status"] = "budget"
    if stats["improvements"]:
        stats["status"] = "improved"
    stats["elapsed"] = round(perf_counter()-start,6)
    return stats
