"""Shared V7 dispatch portfolio and full-roster sequence search. See 联合搜索.md."""
from collections import Counter, deque
from copy import deepcopy
from dataclasses import dataclass
from math import exp, isfinite
from random import Random
from time import perf_counter

import boot  # load the adjacent V7 planner before importing its modules
from planner.dispatch import dispatch, SearchDeadline
from planner.multistart import _profiles, _score
from planner.protection import _executing


METHODS = ("SGS", "GA", "SA", "TS", "ALNS", "GA_ALNS")
RULES = ("original", "grade_first", "scarcity_first", "labor_first")


def seed_cases(case, seed=113):
    """Independent inputs for four deterministic list schedules, including original order."""
    for label, trial, _ in _profiles(case, len(RULES), seed, case.get("scope","company")):
        trial.setdefault("briefing_strategy","release")
        yield label, trial


def _init_stats(stats):
    stats.update(attempts=0, valid=0, failures={})


def _failure(stats, reason):
    counts = stats["failures"]
    counts[reason] = counts.get(reason, 0) + 1
    return None


def recheck(case, rows, briefings):
    """Reject unresolved reviews even in personnel-only device check mode."""
    result = _score(case,case.get("objective","time"),case.get("scope","company"),rows,briefings)
    if not result.get("constraints_verified",True) or result.get("temporary_review"):
        raise ValueError("共享设备、外部条件或临时补交底尚待核实")
    return result


def summary(result):
    return dict(rank=list(result["rank"]),people=result["people"],time=result["stop_minutes"],
                overtime=result["costs"]["overtime"],transfer=result["costs"]["transfer"])


def _decode(case, trial, deadline, stats):
    """Only intervals from the candidate survive; score and feasibility use original data."""
    if perf_counter() >= deadline:
        return None
    stats["attempts"] += 1
    try:
        proposal = dispatch(trial, case.get("scope","company"), deadline=deadline)
    except SearchDeadline:
        return _failure(stats, "deadline")
    if perf_counter() >= deadline:
        return _failure(stats, "deadline")
    if proposal.get("status") != "feasible":
        return _failure(stats, proposal.get("status","unknown"))
    if (proposal.get("verified") is not True or proposal.get("ok") is not True or
            not proposal.get("constraints_verified",True) or proposal.get("temporary_review") or
            any(proposal.get(k) for k in ("warnings","errors","defects")) or
            proposal.get("timeline",{}).get("warnings")):
        return _failure(stats, "review")
    try:
        fresh = recheck(case,proposal["rows"],proposal["briefings"])
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        return _failure(stats, "rejected")
    if perf_counter() >= deadline:
        return _failure(stats, "deadline")
    if any(fresh[k]!=proposal.get(k) for k in ("selected","people","resume","deferred","required")):
        return _failure(stats, "mismatch")
    stats["valid"] += 1
    return fresh


def _seed_stream(case, seed, deadline, stats):
    _init_stats(stats)
    if perf_counter() >= deadline or _executing(case):
        return
    for name, trial in seed_cases(case, seed):
        if perf_counter() >= deadline:
            return
        result = _decode(case, trial, deadline, stats)
        yield name, trial, result
        if perf_counter() >= deadline or stats["failures"].get("invalid"):
            return


def seed_solutions(case, seed, deadline, stats=None):
    """Yield (label, verified V7 result). Pass a dict for attempts, valid and failures."""
    if stats is None:
        stats = {}
    for name, _, result in _seed_stream(case, seed, deadline, stats):
        if result is not None and perf_counter() < deadline:
            yield name, result


@dataclass(frozen=True)
class _Gene:
    # One independent permutation per plan, never indices into another plan or roster.
    queues: tuple
    preference: int = 0


@dataclass(frozen=True)
class _State:
    gene: _Gene
    rank: tuple
    blocked: frozenset


_BAD = (1, 0, 0, 0)  # all feasible scores start with -P1 <= 0
_STYLE = ("original", "main_trade", "history", "neutral")


def _state(gene, result, case):
    if result is None:
        return _State(gene, _BAD, frozenset())
    # Compact feedback: last work on each machine and unselected work orders.
    pressure = set(result["deferred"])
    end = {o["id"]:result["resume"][p["plan"]]-p["restart"]
           for p in case["plans"] for o in p["orders"]}
    for row in result["rows"]:
        if row["finish"]==end[row["order"]]:
            pressure.add(row["order"])
    return _State(gene, tuple(result["rank"]), frozenset(pressure))


def _encode(case):
    return _Gene(tuple(tuple(o["id"] for o in p["orders"]) for p in case["plans"]))


def _materialize(case, gene):
    trial = deepcopy(case)
    trial.setdefault("briefing_strategy","release")
    if len(gene.queues) != len(trial["plans"]):
        raise ValueError("计划数变更")
    for p, queue in zip(trial["plans"],gene.queues):
        index = {o["id"]:o for o in p["orders"]}
        if len(p["orders"])!=len(queue) or set(queue)!=index.keys():
            raise ValueError("工单次序不再是原计划内的完整排列")
        p["orders"] = [index[oid] for oid in queue]
    # These are decoder tie-breaks only. _score always receives case, including its
    # original preference and soft weights. No trade, history or availability is edited.
    if gene.preference and "experience_weights" not in case:
        secondary, unfamiliar, team = [(1,2,1),(6,1,1),(1,6,2),(0,0,0)][gene.preference]
        trial["weights"] = dict(case.get("weights",{}),secondary=secondary,
                                unfamiliar=unfamiliar,team=team)
    return trial


def _replace(gene, index, queue):
    return _Gene(gene.queues[:index]+(tuple(queue),)+gene.queues[index+1:],gene.preference)


def _crossover(a,b,rng):
    """Order-preserving one-point crossover on each nonidentical sublist."""
    children = []
    for x,y in zip(a.queues,b.queues):
        if x == y or len(x)<2:
            children.append(x)
            continue
        cut = rng.randrange(1,len(x))
        used = set(x[:cut])
        children.append(x[:cut]+tuple(k for k in y if k not in used))
    return _Gene(tuple(children),rng.choice([a.preference,b.preference]))


def _move(gene, rng):
    """Return an altered list and the reversible move attribute used by tabu search."""
    choices = [i for i,q in enumerate(gene.queues) if len(q)>=2]
    if not choices or rng.random()<0.15:
        new = (gene.preference+rng.randint(1,3))%4
        return _Gene(gene.queues,new), ("staff_tie", *sorted((gene.preference,new)))
    index = rng.choice(choices)
    q = list(gene.queues[index])
    left,right = rng.sample(range(len(q)),2)
    action = rng.choice(("swap","insert","reverse"))
    key = (action, index, *sorted((q[left],q[right])))
    if action=="swap":
        q[left],q[right] = q[right],q[left]
    elif action=="insert":
        key = (action,index,q[left])
        q.insert(right,q.pop(left))
    else:
        i,j = sorted((left,right))
        q[i:j+1] = reversed(q[i:j+1])
    return _replace(gene,index,q),key


def _thermal(old,new,rng,iteration):
    """Accept some feasible worsening moves; a feasible incumbent never yields to failure."""
    if new<=old:
        return True
    if new==_BAD:
        return False
    first = next(i for i,(a,b) in enumerate(zip(old,new)) if a!=b)
    units = (0.25,0.5,max(30,old[2]*0.03),max(1,old[3]*0.03))
    temperature = 1.5 * 0.94**(iteration%48)
    return rng.random() < exp(-(new[first]-old[first])/(units[first]*temperature))


class _Neighborhood:
    """Adaptive removal and reinsertion in a complete priority list; SGS still checks all nodes."""

    def __init__(self, data):
        self.destroy = dict(block=1., random=1., same_team=1., pressure=1.)
        self.repair = dict(scatter=1., priority=1., connected=1.)
        self.by_id = {o["id"]:o for p in data["plans"] for o in p["orders"]}
        self.pre = {k:{d["order"] for d in o.get("requires",[])} for k,o in self.by_id.items()}
        self.post = {k:set() for k in self.by_id}
        self.urgency = {}
        for k,o in self.by_id.items():
            for src in self.pre[k]:
                if src in self.post:
                    self.post[src].add(k)
            grades = [v[0] for s in o["steps"] for v in s.get("grades",{}).values()]
            self.urgency[k] = (o.get("priority","P2"),-max(grades,default=0),
                               -sum(s.get("minutes",0) for s in o["steps"]))

    def propose(self, gene, blocked, rng):
        d = rng.choices(list(self.destroy),weights=list(self.destroy.values()))[0]
        r = rng.choices(list(self.repair),weights=list(self.repair.values()))[0]
        choices = [i for i,q in enumerate(gene.queues) if len(q)>=2]
        if not choices:
            return _move(gene,rng)[0], None
        if d=="pressure":
            choices = [i for i in choices if blocked.intersection(gene.queues[i])] or choices
        index = rng.choice(choices)
        q = gene.queues[index]
        n = min(len(q)-1,max(2,round(len(q)*rng.uniform(0.07,0.28))))
        if d=="block":
            left = rng.randrange(len(q)-n+1)
            removed = list(q[left:left+n])
        else:
            removed = list(q)
            rng.shuffle(removed)
            if d=="same_team":
                team = self.by_id[rng.choice(q)].get("team")
                removed.sort(key=lambda k:self.by_id[k].get("team")!=team)
            elif d=="pressure":
                removed.sort(key=lambda k:(k not in blocked,self.urgency[k]))
            removed = removed[:n]
        skip = set(removed)
        rest = [k for k in q if k not in skip]
        if r=="priority":
            # Insert in reverse order within a prefix so the most urgent gets first choice.
            removed.sort(key=self.urgency.get,reverse=True)
            for k in removed:
                rest.insert(rng.randrange(1+len(rest)//4),k)
        else:
            rng.shuffle(removed)
            for k in removed:
                lo,hi = 0,len(rest)
                if r=="connected":
                    # Cross-order node links are not necessarily finish-to-start. Only
                    # bias the list here; exact node readiness belongs to dispatch.
                    for j,other in enumerate(rest):
                        if other in self.pre[k]:
                            lo = j+1
                        if other in self.post[k]:
                            hi = min(j,hi)
                    if lo>hi:
                        lo,hi = 0,len(rest)
                rest.insert(rng.randint(lo,hi),k)
        return _replace(gene,index,rest),(d,r)

    def reward(self, pair, value):
        if pair:
            for name,group in zip(pair,(self.destroy,self.repair)):
                group[name] = max(0.1,0.8*group[name]+0.2*value)


def _breed(pool, rng):
    """Steady-state tournament with one random immigrant when the seed pool is identical."""
    def tournament(group):
        return min(rng.sample(group,min(3,len(group))),key=lambda s:s.rank)
    parent = tournament(pool)
    other = [s for s in pool if s.gene.queues!=parent.gene.queues]
    left = parent.gene
    right = tournament(other).gene if other else left
    if not other:
        candidates = [i for i,q in enumerate(left.queues) if len(q)>1]
        if candidates:
            i = rng.choice(candidates)
            q = list(left.queues[i])
            rng.shuffle(q)
            if tuple(q)==left.queues[i]:
                q[0],q[1] = q[1],q[0]
            right = _replace(left,i,q)
    crossed = left.queues!=right.queues
    child = _crossover(left,right,rng) if crossed else left
    operators = []
    if crossed:
        operators.append("crossover")
        if not other:
            operators.append("immigrant_parent")
        if child.queues not in (left.queues,right.queues):
            operators.append("mixed_child")
    if child in (left,right) or rng.random()<0.65:
        child,key = _move(child,rng)
        operators.extend(("mutation",key[0]))
    return child,operators,parent


def _fresh(original, rng):
    qs = []
    for seq in original.queues:
        q = list(seq)
        rng.shuffle(q)
        qs.append(tuple(q))
    return _Gene(tuple(qs),rng.randrange(len(_STYLE)))


def _reserve(times,deadline):
    # Avoid a doomed pass even though dispatch now checks the deadline internally.
    left = deadline-perf_counter()
    if left<=0:
        return "deadline"
    if times and left < 0.88*min(times):
        return "insufficient_time"
    return None


def run(case, method, seed, deadline, emit, *, incumbent=None, round_limit=None,
        alternatives=False, construction_order=None):
    """Search until a perf_counter deadline. Send only strict verified improvements."""
    if method not in METHODS:
        raise ValueError(f"未知方法 {method}")
    if type(seed) is not int or not isfinite(deadline):
        raise ValueError("需提供整数随机种子和有限的绝对截止时间")
    started = perf_counter()
    rng = Random(seed)
    stats = {}
    _init_stats(stats)
    ops, win_ops = Counter(), Counter()
    pool, seen, times = [],set(),deque(maxlen=4)
    overall = None
    first, last = None,None
    rounds, skipped, stale = 0,0,0
    accepted, improved, seed_wins = 0,0,0
    adaptive = None
    stop = "executing" if _executing(case) else _reserve(times,deadline)

    def observe(gene, proposal, names, phase, cost):
        nonlocal overall, first, last, improved
        seen.add(gene)
        ops.update(names)
        item = _state(gene,proposal,case)
        if proposal is None:
            return item,False
        times.append(cost)
        wins = overall is None or item.rank<overall.rank
        if not wins and not alternatives:
            return item,False
        metadata = dict(method=method,seed=seed,phase=phase,attempt=stats["attempts"],
                        operators=names,dispatch_preference=_STYLE[gene.preference],
                        **summary(proposal))
        now = perf_counter()
        if now>=deadline:
            return item,False
        emit(proposal["rows"],proposal["briefings"],metadata)
        if not wins:
            return item,False
        if first is None:
            first = round(now-started,6)
        last = round(now-started,6)
        improved += 1
        overall = item
        win_ops.update(names)
        return item,True

    if not stop and incumbent is not None:
        # The inherited roster itself is feasible; its order list is only a genetic
        # starting point. Never treat an arbitrary chromosome as a complete schedule.
        prior = recheck(case,incumbent["rows"],incumbent["briefings"])
        first_work = {}
        for r in prior["rows"]:
            k = r["order"]
            first_work[k] = min(r["begin"],first_work.get(k,r["begin"]))
        gene = construction_order or _Gene(tuple(
            tuple(sorted(q,key=lambda k:first_work.get(k,float("inf")))) for q in _encode(case).queues))
        overall = _state(gene,prior,case)
        pool.append(overall)
        seen.add(gene)
        stats["inherited"] = True
    elif not stop:
        previous = perf_counter()
        for rule,trial,proposal in _seed_stream(case,seed,deadline,stats):
            cost = perf_counter()-previous
            item,won = observe(_encode(trial),proposal,[rule],"seed",cost)
            pool.append(item)
            seed_wins += int(won)
            stop = _reserve(times,deadline)
            if stop or stats["failures"].get("invalid"):
                stop = stop or "invalid"
                break
            if len(pool)>=3 or (len(pool)>=2 and overall is not None):
                break
            previous=perf_counter()

    seed_rank = list(overall.rank) if overall else None
    seed_attempts,seed_valid = stats["attempts"],stats["valid"]
    if not pool:
        stop = stop or "no_trials"
    if not stop:
        cur = min(pool,key=lambda s:s.rank)
        original = pool[0].gene
        if method in ("ALNS","GA_ALNS"):
            adaptive = _Neighborhood(case)
        if method=="SGS":
            rules = iter(seed_cases(case,seed))
            for _ in pool:
                next(rules)
    tabu, candidates = {},[]
    while not stop:
        if round_limit is not None and rounds>=round_limit:
            stop="round_limit"
            break
        stop = _reserve(times,deadline)
        if stop:
            break
        if stale>=32:
            stop = "no_novel_candidate"
            break
        names, pair, move, trial = [],None,None,None
        if method=="SGS":
            entry = next(rules,None)
            if entry:
                label,trial = entry
                gene = _encode(trial)
                names = [label]
            else:
                gene = _fresh(original,rng)
                names = ["random_restart"]
        elif method in ("SA","TS"):
            gene,move = _move(cur.gene,rng)
            names = ["neighbor",move[0]]
        else:
            if method in ("GA","GA_ALNS"):
                gene,names,parent = _breed(pool,rng)
            else:
                parent,gene = cur,cur.gene
            if adaptive:
                gene,pair = adaptive.propose(gene,parent.blocked,rng)
                if pair:
                    names.extend(("destroy","remove_"+pair[0],"repair","insert_"+pair[1]))
                else:
                    names.extend(("neighbor","staff_tie"))

        if gene in seen:
            stale += 1
            skipped += 1
            continue
        stale = 0
        start = perf_counter()
        if trial is None:
            trial = _materialize(case,gene)
        if perf_counter()>=deadline:
            stop="deadline"
            break
        before = stats["attempts"]
        proposal = _decode(case,trial,deadline,stats)
        if stats["attempts"]==before:
            stop="deadline"
            break
        item, won = observe(gene,proposal,names,"search",perf_counter()-start)
        rounds += 1
        if method=="SGS":
            accepted += int(proposal is not None)
        elif method=="TS":
            # Aspiration: a tabu move can enter the neighborhood only if it beat
            # the best previously verified solution, not merely the current list.
            if not won and tabu.get(move,0)>rounds:
                ops["tabu_blocked"] += 1
            elif item.rank!=_BAD or cur.rank==_BAD:
                candidates.append((item,move))
            if rounds%4==0 or _reserve(times,deadline):
                if candidates:
                    cur,attribute = min(candidates,key=lambda v:v[0].rank)
                    tabu[attribute] = rounds+rng.randint(7,15)
                    accepted += int(cur.rank!=_BAD)
                    candidates.clear()
                tabu = {a:v for a,v in tabu.items() if v>rounds}
        elif method in ("GA","GA_ALNS"):
            # At most twelve compact states. Never keep full timelines in the breeding pool.
            pool.append(item)
            pool.sort(key=lambda state:state.rank)
            del pool[12:]
            survived = item in pool and item.rank!=_BAD
            accepted += int(survived)
            if adaptive:
                value = 10 if won else 4 if item.rank<parent.rank else 1 if survived else 0
                adaptive.reward(pair,value)
        else:
            better = item.rank<cur.rank
            take = _thermal(cur.rank,item.rank,rng,rounds)
            if take:
                cur = item
                accepted += int(item.rank!=_BAD)
            if adaptive:
                adaptive.reward(pair,10 if won else 4 if better else 1 if take and item.rank!=_BAD else 0)

    stats.update(method=method,seed=seed,iterations=rounds,seed_attempts=seed_attempts,
                 seed_valid=seed_valid,seed_rank=seed_rank,search_attempts=stats["attempts"]-seed_attempts,
                 search_valid=stats["valid"]-seed_valid,accepted=accepted,improvements=improved,
                 search_improvements=improved-seed_wins,duplicates=skipped,operators=dict(ops),
                 improvement_operators=dict(win_ops),crossovers=ops["crossover"],
                 mixed_children=ops["mixed_child"],mutations=ops["mutation"],neighbors=ops["neighbor"],
                 repairs=ops["repair"],best_rank=list(overall.rank) if overall else None,
                 first_seconds=first,last_improvement_seconds=last,stop=stop,
                 optimality_proven=False,elapsed_seconds=round(perf_counter()-started,6))
    if adaptive:
        stats["weights"] = {key:{k:round(v,4) for k,v in values.items()}
                            for key,values in (("destroy",adaptive.destroy),("repair",adaptive.repair))}
    return stats
