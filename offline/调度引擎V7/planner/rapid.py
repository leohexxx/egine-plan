"""GA decoder for indivisible operations. Worker eligibility is a bit set per role and time.

A chromosome has one selection key per order, one topological priority per step
and one tie-break rotation per order. Rotation stays within equal-cost,
equal-grade groups. Preferences cannot create eligibility. Times are minutes.
"""
from collections import defaultdict
from heapq import heappop, heappush
from .qualification import qualified
from .scoring import penalty


class MaskNetwork:
    def __init__(self,data):
        self.data=data
        self.orders={o["id"]:o for o in data["orders"]}
        self.steps={(o["id"],s["id"]):s for o in data["orders"] for s in o["steps"]}
        self.tick=q=data["tick"]
        self.first=(data["delivery"]+q-1)//q
        self.end=(data["window"]-data["restart"])//q
        self.oid={k:i for i,k in enumerate(self.orders)}
        self.sid={k:i+len(self.orders) for i,k in enumerate(self.steps)}
        self.tail=len(self.orders)+len(self.steps)
        self.length=self.tail+len(self.orders)
        self.workers={w["id"]:w for w in data["workers"] if not w.get("reserve")}
        self.names=sorted(self.workers)
        self.bit={w:1<<i for i,w in enumerate(self.names)}
        self.mutex=defaultdict(list)
        for a,b in data.get("mutex",[]):
            self.mutex[a].append(b)
            self.mutex[b].append(a)
        sources=defaultdict(set)
        incoming=defaultdict(set)
        self.ancestors=defaultdict(set)
        for (oid,sid),s in self.steps.items():
            incoming[oid,s["end"]].add((oid,sid))
        for oid,o in self.orders.items():
            for d in o.get("requires",[]):
                self.ancestors[oid].add(d["order"])
                sources[oid,d["at"]].update(incoming[d["order"],d["node"]])
        self.pred={}
        self.succ=defaultdict(list)
        for k,s in self.steps.items():
            n=k[0],s["start"]
            self.pred[k]=incoming[n]|sources[n]
            for p in self.pred[k]:
                self.succ[p].append(k)

        # Use a bit per worker, with all valid grades and intervals evaluated before GA.
        main=defaultdict(int)
        other=defaultdict(int)
        grade_masks=defaultdict(lambda: defaultdict(int))
        experience=defaultdict(int)
        team=defaultdict(int)
        known=0
        for name,w in self.workers.items():
            bit=self.bit[name]
            for trade,grade in w["trades"].items():
                grade_masks[trade][grade]|=bit
                if trade==w.get("main",trade):
                    main[trade]|=bit
                else:
                    other[trade]|=bit
            for st in w.get("history",[]):
                experience[st]|=bit
            if w.get("team_history") is not None:
                known|=bit
                for st in w["team_history"]:
                    team[st]|=bit
        eligible={}
        strata={}
        self.roles={}
        self.duration={}
        penalties=data.get("weights",{})
        for k,step in self.steps.items():
            duration=self.duration[k]=step["minutes"]//q
            std=self.orders[k[0]]["standard"]
            slots=[]
            for trade,count in step.get("crew",{}).items():
                level,minimum=step.get("grades",{}).get(trade,[0,0])
                if (std,trade) not in strata:
                    costs=defaultdict(int)
                    if "experience_weights" in data:
                        # 同一标准在本次计划唯一，按标准和岗位预编译与独立复核相同的罚分。
                        for name, person in self.workers.items():
                            if trade in person["trades"]:
                                cost = penalty(data,self.orders[k[0]],person,trade)
                                costs[cost] |= self.bit[name]
                    else:
                        for m,base in ((main[trade],0),(other[trade],penalties.get("secondary",1))):
                            costs[base]|=m&experience[std]
                            unfam=m&~experience[std]
                            base+=penalties.get("unfamiliar",2)
                            costs[base]|=unfam&(~known|team[std])
                            costs[base+penalties.get("team",1)]|=unfam&known&~team[std]
                    # Same deterministic tie-break as the short-shift SGS:
                    # match cost, higher grade in this trade, then worker ID.
                    by_grade=sorted(grade_masks[trade].items(),reverse=True)
                    strata[std,trade]=tuple(mask & grade_mask
                        for _,mask in sorted(costs.items()) if mask
                        for _,grade_mask in by_grade if mask & grade_mask)
                for ix in range(count):
                    cutoff=level if ix<minimum else 0
                    key=trade,cutoff,duration
                    if key not in eligible:
                        fit=[0]*self.end
                        total=0
                        for wid,w in self.workers.items():
                            if w["trades"].get(trade,-1)<cutoff:
                                continue
                            total+=1
                            for a,b in w["available"]:
                                for t in range(max(self.first,(a+q-1)//q),min(self.end,b//q)-duration+1):
                                    if qualified(w,trade,t*q,(t+duration)*q):
                                        fit[t]|=self.bit[wid]
                        eligible[key]=total,fit
                    total,fit=eligible[key]
                    slots.append((total,trade,fit,strata[std,trade]))
            self.roles[k]=sorted(slots,key=lambda x:x[0])

    def _match(self,slots,t,busy,rotate):
        # Augmenting paths are required even when every slot has a qualified candidate.
        owner={}
        taken=0
        mask=(1<<rotate)-1
        def place(i,seen):
            nonlocal taken
            _,_,coverage,prefer=slots[i]
            possible=coverage[t]&~busy
            free=possible&~taken
            if free:
                for pref in prefer:
                    group=free&pref
                    if group:
                        x=(group&~mask) or group
                        bit=x&-x
                        owner[bit]=i
                        taken|=bit
                        return True
            movable=possible&taken
            for pref in prefer:
                left=movable&pref
                while left:
                    x=(left&~mask) or left
                    bit=x&-x
                    left^=bit
                    if bit in seen:
                        continue
                    seen.add(bit)
                    if place(owner[bit],seen):
                        owner[bit]=i
                        return True
            return False
        for i in range(len(slots)):
            if not place(i,set()):
                return None
        crew=defaultdict(list)
        for bit,i in owner.items():
            crew[slots[i][1]].append(self.names[bit.bit_length()-1])
        return taken,dict(crew)

    def decode(self,genes,pinned=()):
        if len(genes)!=self.length:
            raise ValueError("染色体长度不符")
        selected=set()
        finish={}
        rows=list(pinned)
        q=self.tick
        busy=[0]*self.end
        active=defaultdict(int)
        for row in pinned:
            oid=row["order"]
            selected.add(oid)
            a,b=row["begin"]//q,row["finish"]//q
            finish[oid,row["step"]]=b
            mask=sum(self.bit[w] for ids in row["crew"].values() for w in ids)
            for i in range(a,b):
                busy[i]|=mask
            active[oid]|=((1<<(b-a))-1)<<a

        def insert(group):
            todo=list(group)
            while todo:
                for src in self.ancestors[todo.pop()]-selected-group:
                    group.add(src)
                    todo.append(src)
            degree,ready={},[]
            for oid in group:
                for s in self.orders[oid]["steps"]:
                    k=oid,s["id"]
                    degree[k]=sum(p not in finish for p in self.pred[k])
                    if not degree[k]:
                        heappush(ready,(genes[self.sid[k]],k))
            while ready:
                _,k=heappop(ready)
                oid,sid=k
                a=max((finish[p] for p in self.pred[k]),default=self.first)
                length=self.duration[k]
                slots=self.roles[k]
                rotate=int(genes[self.tail+self.oid[oid]]*len(self.names))
                interference=0
                for x in self.mutex[oid]:
                    interference|=active[x]
                for t in range(a,self.end-length+1):
                    stop=t+length
                    span=((1<<length)-1)<<t
                    if interference&span:
                        continue
                    occupied=0
                    for i in range(t,stop):
                        occupied|=busy[i]
                    if any(not (available[t]&~occupied) for _,_,available,_ in slots):
                        continue
                    matched=self._match(slots,t,occupied,rotate)
                    if matched is not None:
                        break
                else:
                    return False
                used,crew=matched
                for i in range(t,stop):
                    busy[i]|=used
                active[oid]|=span
                finish[k]=stop
                rows.append(dict(order=oid,step=sid,begin=t*q,finish=stop*q,crew=crew))
                del degree[k]
                for suc in self.succ[k]:
                    if suc in degree:
                        degree[suc]-=1
                        if not degree[suc]:
                            heappush(ready,(genes[self.sid[suc]],suc))
            if degree:
                return False
            selected.update(group)
            return True

        if not insert({o for o in self.orders if self.orders[o]["priority"]=="P0"}-selected):
            return None
        for oid in sorted(self.orders,key=lambda k:(self.orders[k]["priority"],genes[self.oid[k]])):
            if oid in selected:
                continue
            group={oid}
            count=len(rows)
            old=busy.copy()
            if not insert(group):
                busy=old
                for r in rows[count:]:
                    del finish[r["order"],r["step"]]
                del rows[count:]
                for g in group:
                    active.pop(g,None)
        return sorted(rows,key=lambda r:(r["begin"],r["order"],r["step"]))
