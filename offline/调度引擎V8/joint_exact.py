"""Restricted column selection for V7. No modifications to the adjacent planner."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from random import Random
from time import perf_counter
import warnings

import boot
from ortools.sat.python import cp_model
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix
import joint_search
from planner.dispatch import prepare
from planner.calendar_policy import authorized_overtime
from planner.protection import _locked_steps, partial_locks, _executing
from planner.qualification import certified, qualified
from planner.scoring import penalty
from planner.timeline import audit_timeline


def _signature(rows):
    return tuple(sorted((r["step"], r["begin"], r["finish"],
                         tuple(sorted((t,tuple(sorted(ws))) for t,ws in r["crew"].items())))
                        for r in rows))


def _overlap(rows, other):
    return any(x["begin"] < y["finish"] and y["begin"] < x["finish"]
               for x in rows for y in other)


def _replace(rows, old, new):
    return [dict(r, crew={t:[new if w==old else w for w in ids] for t,ids in r["crew"].items()})
            for r in rows]


def _shift(rows, offset, step=None):
    return [dict(r, begin=r["begin"]-offset, finish=r["finish"]-offset)
            if step is None or step==r["step"] else r for r in rows]


def _by_order(rows):
    bags = defaultdict(list)
    for r in rows:
        bags[r["order"]].append(r)
    return bags


@dataclass
class Column:
    oid: str
    rows: list
    actors: set
    delta: int
    kind: str
    primary: int = 0


class Neighbourhood:
    """One individually screened edit per column. Unselected orders retain the incumbent."""
    def __init__(self, data, origin, rng, stats, until):
        self.case, self.origin, self.rng, self.stats, self.until = data, origin, rng, stats, until
        self.orders,self.plans,self.steps,_,_,pred,self.mutex = prepare(data)
        self.pred = pred
        self.bags = _by_order(origin["rows"])
        self.staff = {w["id"]:w for w in data["workers"] if not w.get("reserve") and not w.get("simulated")}
        self.mode = data.get("objective","time")
        self.scope = data.get("scope","company")
        self.locked = {oid for oid,_ in (*_locked_steps(data),*partial_locks(data))}
        self.tick = data["tick"]
        self.incoming, self.outgoing = defaultdict(set), defaultdict(set)
        for key, deps in pred.items():
            for dep in deps:
                self.incoming[key[0]].add((dep,key))
                self.outgoing[dep[0]].add((dep,key))
        self.originals = {o:_signature(rows) for o,rows in self.bags.items()}
        self.starts, self.ends = {}, {}
        for r in origin["rows"]:
            k = r["order"], r["step"]
            self.starts[k] = min(self.starts.get(k,r["begin"]), r["begin"])
            self.ends[k] = max(self.ends.get(k,r["finish"]), r["finish"])
        self.end_by_order = {o:max(r["finish"] for r in rows) for o,rows in self.bags.items()}
        self.groups = {o:(self.plans[o]["plan"],order["team"])
                       for o,order in self.orders.items() if order.get("briefing")}
        self.briefings = {(b["plan"],b["team"]):b for b in origin["briefings"]}
        self.fixed = defaultdict(list)
        for r in data.get("events",[]):
            self.fixed[r["worker"]].append(r)
        self.by_worker, self.old_steps = defaultdict(dict), {}
        self.eligible = defaultdict(list)
        for w,person in self.staff.items():
            for trade in person["trades"]:
                self.eligible[trade].append(w)
        for o,rows in self.bags.items():
            self.old_steps[o] = self._events(o,rows)
            for w,events in self.old_steps[o].items():
                self.by_worker[w][o] = events
        self.old_cost, self.cache, self.seen = {}, {}, set()
        self.columns = []
        self.weights = dict(loans=30, matching=1, continuity=15, splits=20, replacements=20) | data.get("soft_weights",{})

    def _events(self, oid, rows):
        plan, order = self.plans[oid], self.orders[oid]
        events, prev = defaultdict(list), {}
        site = dict(order=oid, unit=plan["unit"], plant=plan["plant"], equipment=order["equipment"],
                    allow_night=plan.get("allow_night",False), kind="work")
        if "overtime" in plan:
            site["overtime"] = plan["overtime"]
        for row in sorted(rows,key=lambda x:x["begin"]):
            sid = row["step"]
            crew = {w:t for t,workers in row["crew"].items() for w in workers}
            for w,trade in crew.items():
                event = dict(site, worker=w, step=sid, trade=trade, begin=row["begin"],
                    finish=row["finish"], handover=sid in prev and w not in prev[sid])
                if self.case.get("strict_overtime"):
                    event["overtime"]=authorized_overtime(plan,order,self.steps[oid,sid])
                events[w].append(event)
            prev[sid] = crew
        return dict(events)

    def _brief(self, group, wid):
        b = self.briefings[group]
        p = self.plan_index[group[0]]
        row = dict(worker=wid, kind="briefing", order=f"交底-{group[0]}-{group[1]}", step="交底",
                   begin=b["begin"], finish=b["finish"], plant=p["plant"], unit=p["unit"],
                   equipment="*", allow_night=p.get("allow_night",False))
        if "overtime" in p:
            row["overtime"]=p["overtime"]
        return row

    def _cost(self, wid, events, totals):
        weight = self.weights
        person = self.staff[wid]
        pairs = {(r["order"],r["trade"]) for r in events}
        borrow = any(self.orders[o].get("company") != person.get("company") for o,_ in pairs)
        match = sum((r["finish"]-r["begin"])*penalty(self.case,self.orders[r["order"]],person,r["trade"])
                    for r in events)
        return (weight["matching"]*match + weight["continuity"]*len(pairs) + weight["loans"]*borrow
                + totals["wait"]*weight.get("standby",1)
                + sum(totals[k]*weight.get(k,1) for k in ("overtime","transfer")))

    def _audit(self, oid, wid, events):
        """Rebuild this person's complete duty with this order replaced, including shared briefings."""
        key = (oid,wid,tuple((r["step"],r["begin"],r["finish"],r["trade"],r["handover"]) for r in events))
        if key in self.cache:
            return self.cache[key]
        self.cache[key] = None
        person = self.staff[wid]
        base = self.by_worker[wid]
        work = [r for o,bag in base.items() if o!=oid for r in bag] + events
        groups = {self.groups[r["order"]] for r in work if r["order"] in self.groups}
        if any(g not in self.briefings for g in groups):
            return None
        duty = work + self.fixed[wid] + [self._brief(g,wid) for g in sorted(groups)]
        ordered = sorted(duty,key=lambda r:r["begin"])
        if any(a["finish"]>b["begin"] for a,b in zip(ordered,ordered[1:])):
            return None
        if events and self.scope=="unit" and person.get("company")!=self.orders[oid].get("company"):
            return None
        if not all(qualified(person,r["trade"],r["begin"],r["finish"]) and
                   certified(person,self.steps[oid,r["step"]].get("certificates",{}).get(r["trade"],[]),
                             r["begin"],r["finish"]) for r in events):
            return None
        self.stats["person_checks"] += 1
        report = audit_timeline(dict(workers=[person], events=duty, rules=self.case["rules"]))
        if not report["ok"] or report["warnings"]:
            return None
        if wid not in self.old_cost:
            old = [r for bag in base.values() for r in bag]
            self.old_cost[wid] = self._cost(wid, old, self.origin["timeline"]["workers"][wid]["totals"])
        cost = self._cost(wid,work,report["totals"]) - self.old_cost[wid]
        primary = 0
        if self.mode=="people":
            primary = int(bool(work))-int(bool(base))
        elif self.mode=="overtime":
            primary = report["totals"]["overtime"]-self.origin["timeline"]["workers"][wid]["totals"]["overtime"]
        self.cache[key] = (primary,cost)
        return self.cache[key]

    def _geometry(self, oid, rows):
        p = self.plans[oid]
        group = self.groups.get(oid)
        starts, ends = {}, {}
        for r in rows:
            k = oid,r["step"]
            step = self.steps[k]
            a,b = r["begin"],r["finish"]
            if (a < max(p["begin"]+p["delivery"],step.get("earliest",a))
                    or b > min(p["begin"]+p["window"]-p["restart"],step.get("latest_finish",b))
                    or (group and r["crew"] and (group not in self.briefings
                       or self.briefings[group]["finish"]>a
                       or self.briefings[group]["finish"]-self.briefings[group]["begin"]!=self.orders[oid]["briefing"]))):
                return False
            starts[k] = min(starts.get(k,a),a)
            ends[k] = max(ends.get(k,b),b)
        for src,dst in self.incoming[oid] | self.outgoing[oid]:
            stop = ends.get(src,self.ends.get(src))
            start = starts.get(dst,self.starts.get(dst))
            if start is not None and (stop is None or stop > start):
                return False
        return not any(_overlap(rows,self.bags.get(other,())) for other in self.mutex[oid])

    def _choices(self, oid, events, used, limit):
        """Candidate replacements must cover every affected trade and its mandatory grade."""
        first = events[0]["trade"]
        pool = self.eligible[first]
        if self.scope=="unit":
            pool = [w for w in pool if self.staff[w].get("company")==self.orders[oid].get("company")]
        sample = self.rng.sample(pool, min(len(pool),max(20,limit*3)))
        def fits(w):
            trades = self.staff[w]["trades"]
            for r in events:
                t = r["trade"]
                level = self.steps[oid,r["step"]].get("grades",{}).get(t,[0,0])[0]
                if trades.get(t,-1)<level:
                    return False
            return w not in used
        def rank(w):
            member = self.staff[w]
            return (penalty(self.case,self.orders[oid],member,first),
                    member.get("company")!=self.orders[oid].get("company"), len(self.by_worker[w]))
        return sorted((w for w in sample if fits(w)), key=rank)[:limit]

    def _offer(self, oid, rows, kind, repair=False):
        if perf_counter()>=self.until or not self._geometry(oid,rows):
            return
        before = self.old_steps.get(oid,{})
        routes = self._events(oid,rows)
        if repair:
            used = set(routes)
            for w,work in list(routes.items()):
                if work==before.get(w) or self._audit(oid,w,work) is not None:
                    continue
                for new in self._choices(oid,work,used,12):
                    changed = [dict(r,worker=new) for r in work]
                    if self._audit(oid,new,changed) is not None:
                        rows = _replace(rows,w,new)
                        used.add(new)
                        break
                else:
                    return
            routes = self._events(oid,rows)
        token = oid,_signature(rows)
        if token in self.seen or self.originals.get(oid)==token[1]:
            return
        self.seen.add(token)
        changed = {w for w in routes.keys()|before.keys() if routes.get(w)!=before.get(w)}
        primary = delta = 0
        for w in sorted(changed):
            cost = self._audit(oid,w,routes.get(w,[]))
            if cost is None:
                return
            primary += cost[0]
            delta += cost[1]
        self.columns.append(Column(oid,rows,changed,int(round(delta)),kind,primary))

    def _crew(self, oid, probes):
        rows = self.bags[oid]
        routes = self.old_steps[oid]
        ids = list(routes)
        self.rng.shuffle(ids)
        for wid in ids[:probes]:
            events = routes[wid]
            choices = self._choices(oid, events, set(routes), 10)
            if not choices or self._audit(oid,wid,[]) is None:
                continue
            trials = []
            for w in choices:
                changed = [dict(r,worker=w) for r in events]
                if perf_counter() >= self.until:
                    return
                delta = self._audit(oid,w,changed)
                if delta is not None:
                    trials.append((delta,w))
                if len(trials)>=3:
                    break
            if trials:
                self._offer(oid,_replace(rows,wid,min(trials)[1]),"crew")

    def _insert(self, oid, close, until):
        """Retain all other orders. Repack a missing or late order against their exact calendars."""
        group, p = self.groups.get(oid), self.plans[oid]
        if group and group not in self.briefings:
            return
        ready = max(p["begin"]+p["delivery"],self.briefings[group]["finish"] if group else p["begin"])
        close = min(close,p["begin"]+p["window"]-p["restart"])
        steps = [(oid,s["id"]) for s in self.orders[oid]["steps"]]
        rows,ends = [],{}
        # Newly packed options consist of complete, unbroken steps; seed intervals
        # retain their original permitted interruptions and staff changes.
        while steps:
            k = next((k for k in steps if all(
                src in ends if src[0]==oid else src in self.ends for src in self.pred[k])),None)
            if k is None or perf_counter()>=until:
                return
            steps.remove(k)
            s = self.steps[k]
            start = max([ready,s.get("earliest",ready)]+[
                ends[src] if src[0]==oid else self.ends[src] for src in self.pred[k]])
            start = -(-start//self.tick)*self.tick
            roles = []
            for trade,count in s["crew"].items():
                grade,n = s.get("grades",{}).get(trade,[0,0])
                for i in range(count):
                    level = grade if i<n else 0
                    eligible = [w for w in self.eligible[trade] if self.staff[w]["trades"][trade]>=level]
                    if not eligible:
                        return
                    self.rng.shuffle(eligible)
                    prior = self.old_steps.get(oid,{})
                    group_workers = self.briefings[group]["workers"] if group else ()
                    eligible.sort(key=lambda w:(w not in prior,w not in group_workers,
                        self.staff[w].get("company")!=self.orders[oid].get("company"),len(self.by_worker[w])))
                    roles.append((trade,eligible))
            roles.sort(key=lambda item:len(item[1]))
            latest = min(close,s.get("latest_finish",close))-s["minutes"]
            routes = self._events(oid,rows)
            for a in range(start,latest+1,self.tick):
                if perf_counter()>=until:
                    return
                b = a+s["minutes"]
                row = dict(order=oid,step=k[1],begin=a,finish=b,crew={})
                if any(_overlap([row],self.bags.get(peer,())) for peer in self.mutex[oid]):
                    continue
                used = set()
                for trade,pool in roles:
                    for w in pool:
                        if w in used:
                            continue
                        if perf_counter()>=until:
                            return
                        event = self._events(oid,[dict(row,crew={trade:[w]})])[w]
                        if self._audit(oid,w,routes.get(w,[])+event) is not None:
                            row["crew"].setdefault(trade,[]).append(w)
                            used.add(w)
                            break
                    else:
                        break
                else:
                    rows.append(row)
                    ends[k]=b
                    break
            else:
                return
        self._offer(oid,rows,"insert" if oid not in self.bags else "repack")

    def build(self, alternatives, operator, limit):
        self.plan_index = {p["plan"]:p for p in self.case["plans"]}
        candidates = [oid for oid in self.bags if oid not in self.locked]
        self.rng.shuffle(candidates)
        def slack(oid):
            plan = self.plans[oid]
            return self.origin["resume"][plan["plan"]]-plan["restart"]-self.end_by_order[oid]
        if operator in ("critical","all"):
            candidates.sort(key=slack)
        elif operator=="borrowed":
            loans = Counter(r["order"] for r in self.origin["borrowed"])
            candidates.sort(key=lambda oid:-loans[oid])
        elif operator=="team":
            pivot = self.rng.choice(candidates) if candidates else None
            if pivot is not None:
                candidates.sort(key=lambda oid: self.groups.get(oid)!=self.groups.get(pivot))
        active = set(candidates[:limit])
        late = sorted(active,key=lambda oid:(slack(oid),oid))
        missing = sorted((oid for oid in self.orders if oid not in self.bags and oid not in self.locked),
                         key=lambda oid:(self.orders[oid]["priority"],self.rng.random()))
        # A fraction of this round goes to adding omitted orders and compressing
        # critical paths. Keep time for crew alternatives and an actual integer solve.
        stop = perf_counter()+max(0.,min(1.8,.36*(self.until-perf_counter())))
        for oid in missing[:4]+late[:(8 if len(candidates)<250 else 5)]:
            if perf_counter()>=stop:
                break
            latest = self.end_by_order.get(oid)
            self._insert(oid,latest-self.tick if latest is not None else
                         self.plans[oid]["begin"]+self.plans[oid]["window"],stop)
        for other in alternatives:
            for oid,rows in other.items():
                if perf_counter()>=self.until:
                    return
                if (oid not in self.locked and (oid in active or oid not in self.bags)
                        and _signature(rows)!=self.originals.get(oid)):
                    self._offer(oid,rows,"seed")
        for oid in candidates[:limit]:
            if perf_counter()>=self.until:
                break
            rows = self.bags[oid]
            if slack(oid) <= 3*self.tick or operator in ("critical","random"):
                for duration in (1,2,3) if slack(oid)==0 else (1,):
                    self._offer(oid,_shift(rows,duration*self.tick),"earlier",True)
                last = max(rows,key=lambda r:r["finish"])["step"]
                self._offer(oid,_shift(rows,self.tick,last),"step",True)
            n = 4 if len(candidates)<200 else 2
            self._crew(oid,n if operator!="critical" else 1)

    def merge(self, indices):
        chosen = {self.columns[i].oid:self.columns[i].rows for i in indices}
        rows = [r for bag in (self.bags | chosen).values() for r in bag]
        covered = defaultdict(set)
        for r in rows:
            g = self.groups.get(r["order"])
            if g:
                for ids in r["crew"].values():
                    covered[g].update(ids)
        briefings = [dict(b,workers=sorted(covered[g])) for g,b in self.briefings.items() if covered[g]]
        return rows,briefings

def _model(nb):
    """Same binary columns and same inequalities for CP-SAT and MILP."""
    columns = nb.columns
    actors, per_order = defaultdict(list), defaultdict(list)
    for i,c in enumerate(columns):
        per_order[c.oid].append(i)
        for w in c.actors:
            actors[w].append(i)
    weight = 1+sum(abs(c.delta) for c in columns)
    variation = (sum(p["window"] for p in nb.case["plans"]) if nb.mode=="time"
                 else sum(abs(c.primary) for c in columns))
    scope2 = (1+variation)*weight
    scope1 = (1+sum(oid not in nb.bags and nb.orders[oid]["priority"]=="P2"
                    for oid in per_order))*scope2
    objective, lo, hi, restrictions = [], [], [], []
    for c in columns:
        bonus = 0
        if c.oid not in nb.bags:
            bonus = {"P1":scope1,"P2":scope2}.get(nb.orders[c.oid]["priority"],0)
        objective.append(c.delta+weight*c.primary-bonus)
        lo.append(0)
        hi.append(1)
    # One column per order and at most one edit per affected personal timeline.
    for groups in (actors,per_order):
        for indices in groups.values():
            if len(indices)>1:
                restrictions.append(({i:1 for i in indices}, 1))
    for oid,indices in per_order.items():
        for other in sorted(nb.mutex[oid]):
            if other<=oid:
                continue
            for i in indices:
                for j in per_order.get(other,[]):
                    if _overlap(columns[i].rows,columns[j].rows):
                        restrictions.append(({i:1,j:1},1))
        for src,dst in sorted(nb.incoming[oid]):
            if src[0]==oid:
                continue
            for i in indices:
                start = min(r["begin"] for r in columns[i].rows if r["step"]==dst[1])
                for j in per_order.get(src[0],[]):
                    if max(r["finish"] for r in columns[j].rows if r["step"]==src[1])>start:
                        restrictions.append(({i:1,j:1},1))
    # One completion variable per plan. A fixed restart offset is immaterial for ranking.
    ends = {}
    for p in nb.case["plans"]:
        ends[p["plan"]] = len(objective)
        objective.append(weight if nb.mode=="time" else 0)
        lo.append(p["begin"]+p["delivery"])
        hi.append(p["begin"]+p["window"]-p["restart"])
    for oid in dict.fromkeys([*nb.bags,*per_order]):
        y = ends[nb.plans[oid]["plan"]]
        base = nb.end_by_order.get(oid,lo[y])
        coef = {y:-1}
        for i in per_order.get(oid,()):
            diff = max(r["finish"] for r in columns[i].rows)-base
            if diff:
                coef[i] = diff
        if len(coef)==1:
            lo[y] = max(lo[y],base)
        else:
            restrictions.append((coef,-base))
    return objective,lo,hi,restrictions


def _solve(model, n, method, seed, until):
    costs,lo,hi,restrictions = model
    if method=="MIP":
        ii,jj,vv,rhs = [],[],[],[]
        for i,(row,b) in enumerate(restrictions):
            rhs.append(b)
            for j,x in row.items():
                ii.append(i)
                jj.append(j)
                vv.append(x)
        matrix = coo_matrix((vv,(ii,jj)),shape=(len(rhs),len(costs)),dtype=float).tocsc()
        remaining = until-perf_counter()
        if remaining<=0:
            return "skipped",None
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore",message="Unrecognized options detected.*threads.*",category=RuntimeWarning)
            result = milp(costs, integrality=1, bounds=Bounds(lo,hi),
                          constraints=LinearConstraint(matrix,-float("inf"),rhs),
                          options={"threads":1,"mip_rel_gap":0.0,"time_limit":remaining})
        status = {0:"optimal",1:"limit",2:"infeasible",3:"unbounded",4:"error"}.get(result.status,"unknown")
        if (result.status not in (0,1) or result.x is None or
                any(not abs(x-round(x))<1e-5 for x in result.x[:n])):
            return status,None
        return status,[i for i,x in enumerate(result.x[:n]) if x>.5]
    model_cp = cp_model.CpModel()
    x = [model_cp.new_bool_var("") if i<n else model_cp.new_int_var(a,b,"")
         for i,(a,b) in enumerate(zip(lo,hi))]
    for row,b in restrictions:
        model_cp.add(sum(val*x[i] for i,val in row.items())<=b)
    model_cp.minimize(cp_model.LinearExpr.weighted_sum(x,costs))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = seed%2147483647
    solver.parameters.max_time_in_seconds = max(0.,until-perf_counter())
    if solver.parameters.max_time_in_seconds<=0:
        return "skipped",None
    result = solver.solve(model_cp)
    status = solver.status_name(result).lower()
    if result not in (cp_model.OPTIMAL,cp_model.FEASIBLE):
        return status,None
    return status,[i for i in range(n) if solver.value(x[i])]


def _refine(nb, method, seed, until, stats):
    """A rejected set of columns gets an exact no-good and a fresh solve."""
    if not nb.columns or perf_counter()>=until:
        return None
    model = _model(nb)
    n = len(nb.columns)
    for retry in range(4):
        if perf_counter()>=until:
            break
        start = perf_counter()
        status,idx = _solve(model,n,method,seed+retry,min(until,start+2.5))
        if status=="skipped":
            break
        stats["solve_calls"]+=1
        stats["solver_seconds"]+=perf_counter()-start
        stats["statuses"][status]+=1
        if not idx or perf_counter()>=until:
            break
        stats["combinations"]+=1
        stats["max_combined"]=max(stats["max_combined"],len(idx))
        rows,brief = nb.merge(idx)
        try:
            result = joint_search.recheck(nb.case,rows,brief)
        except (ValueError,KeyError,IndexError,TypeError,AttributeError):
            stats["rejected"]+=1
        else:
            stats["verified"]+=1
            if result["rank"]<nb.origin["rank"]:
                return result,idx
        selected = set(idx)
        # Eliminate this exact binary vector, including its zeros.
        model[3].append(({j:1 if j in selected else -1 for j in range(n)},len(idx)-1))
        stats["cuts"]+=1
    return None


def run(case, method, seed, deadline, emit, *, incumbent=None, round_limit=None):
    if method not in ("CP","MIP","ALNS_CP"):
        raise ValueError("method must be CP, MIP or ALNS_CP")
    start = perf_counter()
    rng = Random(seed)
    stats = dict(method=method,backend="scipy.milp" if method=="MIP" else "ortools.cp_sat",
                 solver_threads=1, attempts=0, valid=0, solve_calls=0, solver_seconds=0.,
                 columns=0,person_checks=0,combinations=0,verified=0,rejected=0,cuts=0,max_combined=0,
                 statuses=Counter(),column_types=Counter(),operators=Counter(),rounds=0,
                 improvements=0,emitted=0,first_seconds=None,best_rank=None,optimality_proven=False)
    n = sum(len(p["orders"]) for p in case["plans"])
    generators, seeds, winner = {}, [], None

    def publish(candidate, source, **details):
        nonlocal winner
        if perf_counter()>=deadline or (winner is not None and candidate["rank"]>=winner["rank"]):
            return False
        winner=candidate
        if stats["first_seconds"] is None:
            stats["first_seconds"]=round(perf_counter()-start,6)
        stats["best_rank"]=candidate["rank"]
        stats["emitted"]+=1
        emit(candidate["rows"],candidate["briefings"],dict(method=method,source=source,phase=method,
             **joint_search.summary(candidate),attempts=generators.get("attempts",0),solves=stats["solve_calls"],
             optimality_proven=False,**details))
        return True

    joint_search._init_stats(generators)
    if _executing(case) or perf_counter()>=deadline:
        return dict(stats,status="executing" if _executing(case) else "deadline")
    if incumbent is not None:
        # Never trust rank or verification flags from an external solver or history.
        winner = joint_search.recheck(case,incumbent["rows"],incumbent["briefings"])
        stats.update(inherited=True,best_rank=list(winner["rank"]))
    else:
        for name,result in joint_search.seed_solutions(case,seed,deadline,generators):
            publish(result,name)
            seeds.append((name,_by_order(result["rows"])))
            if n>=250 or len(seeds)>=2 or perf_counter()-start > .25*(deadline-start):
                break
    stats.update(generators)
    if winner is None:
        return dict(stats,status="no_initial_solution")
    stats["initial_rank"]=winner["rank"]
    operators = ["critical","borrowed","team","random"]
    weights = [1.]*len(operators)
    stagnation=0
    next_rule = [] if incumbent is not None else [r for r in ("scarcity_first","grade_first","labor_first")
                 if r not in joint_search.RULES[:generators["attempts"]]]
    # Reserve enough time for a complete dispatch. On large cases run an integer
    # neighbourhood first and then try scarcity_first while a full budget remains.
    decode_estimate = (perf_counter()-start)/max(1,generators["attempts"])
    next_try=2
    reroot=None
    stats["restart_rules"]=[]
    stats["inserted"]=0
    stats["initial_orders"]=len(winner["selected"])
    for iteration in range(50000 if round_limit is None else round_limit):
        remain = deadline-perf_counter()
        if remain<max(.035,n*.00065):
            break
        refresh=iteration==0
        if (next_rule and iteration>=next_try and (iteration==2 or stagnation>=2
                or iteration>=next_try+5) and remain>max(.25,1.35*decode_estimate)):
            name=next_rule.pop(0)
            before=perf_counter()
            trial=next(c for rule,c in joint_search.seed_cases(case,seed) if rule==name)
            fresh=joint_search._decode(case,trial,deadline,generators)
            stats["restart_rules"].append(name)
            decode_estimate=max(decode_estimate,perf_counter()-before)
            next_try=iteration+3
            stats.update(generators)
            if fresh is not None:
                accepted=publish(fresh,name)
                seeds.append((name,_by_order(fresh["rows"])))
                refresh=True
                reroot=None if accepted else fresh
            remain=deadline-perf_counter()
            if remain<max(.035,n*.00065):
                break
        if method=="ALNS_CP":
            op = iteration if iteration<len(operators) else rng.choices(range(len(weights)),weights)[0]
            label=operators[op]
            count=min(n, max(8, min(175, n//3 + 4*stagnation)))
        else:
            label="all"
            count=n
        stats["rounds"]+=1
        stats["operators"][label]+=1
        baseline=reroot if reroot is not None else winner
        reroot=None
        nb = Neighbourhood(case,baseline,rng,stats,perf_counter()+.55*remain)
        nb.build([bags for _,bags in seeds] if refresh else [],label,count)
        stats["columns"]+=len(nb.columns)
        stats["column_types"].update(c.kind for c in nb.columns)
        improved=False
        proposal=_refine(nb,method,seed+iteration,deadline,stats)
        if proposal is not None:
            candidate,selected=proposal
            improved=publish(candidate,"restricted_columns",operator=label,round=iteration+1,
                             combined=len(selected),columns=len(nb.columns),
                             moves=dict(Counter(nb.columns[i].kind for i in selected)))
            if improved:
                stats["inserted"]+=len(candidate["selected"])-len(baseline["selected"])
        stats["improvements"]+=int(improved)
        stagnation=0 if improved else stagnation+1
        if method=="ALNS_CP":
            reward=5 if improved else .25
            weights[op]=.75*weights[op]+.25*reward
        if stagnation>=6 and (incumbent is not None or not nb.columns) and not next_rule:
            break
    stats["final_orders"]=len(winner["selected"])
    stats["solver_seconds"]=round(stats["solver_seconds"],6)
    if method=="ALNS_CP":
        stats["operator_weights"]={k:round(v,3) for k,v in zip(operators,weights)}
    return dict(stats,status="verified_improvement" if stats["improvements"] else "seed_only")
