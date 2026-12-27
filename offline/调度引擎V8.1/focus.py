"""Front-load deferred work in a scratch V7 construction. Score against the original plan."""
from math import isfinite
from time import perf_counter

import v81base
import joint_search
import joint_hybrid
import joint_exact
from planner.dispatch import Builder, SearchDeadline, prepare
from planner.intake import _reach
from planner.protection import _executing


def _batch(trial, targets, deadline):
    """Construct the required group and an extra dependency closure in the first pass.

    This scratch Builder is single-use. The input requirements and priorities are
    never written. At dispatch, all of the baseline mandatory orders stay present.
    """
    b = Builder(trial, "company", deadline=deadline)
    parents = {k: [r["order"] for r in o.get("requires", [])] for k, o in b.orders.items()}
    extra = _reach(targets, parents) - set(b.required)
    if not extra or extra - b.orders.keys() or b.defects:
        return None
    b.required = set(b.required) | extra
    # This is only the final queue tie-break; key_unit and deadlines still come first.
    for k in extra:
        b.sequence[k] -= len(b.sequence)
    return b.run()


def _targets(deferred, orders):
    """Try the whole short list, then prioritise P1 if its P2 neighbours crowd it out."""
    preferred = [k for k in deferred if orders[k]["priority"] == "P1"]
    if deferred:
        yield "all", deferred
    if preferred and len(preferred) != len(deferred):
        yield "P1", preferred
    if len(preferred) > 1:
        for k in preferred[:3]:
            yield "single_P1", [k]


def run(d, seed, until, emit, record=None, goal="time", scope="company"):
    """Called on a normalised joint case. No historical or external conditions are projected."""
    if type(seed) is not int or type(until) not in (int, float) or not isfinite(until):
        raise ValueError("须给出整数种子和有效截止时间")
    start = perf_counter()
    case = dict(d, objective=goal, scope=scope)
    if (record is not None or goal != "time" or scope != "company"
            or case.get("briefing_strategy") != "release" or _executing(case)
            or joint_hybrid._special(case) or "external_before" in case
            or not any(p.get("key_unit") for p in case["plans"])):
        return joint_hybrid.run(d, seed, until, emit, record, goal, scope)
    orders = {o["id"]: o for p in d["plans"] for o in p["orders"]}
    people = [w["id"] for w in d["workers"]]
    n = len(orders)
    left = max(0., until - start)
    deadline = until - min(.15 * left, max(.005, .00075 * n, .00020 * len(people)))
    detail = dict(status="unknown", memory_reused=0, memory_matched=0, memory_final=0,
                  memory_status="none", optimality_proven=False, first_seconds=None,
                  emitted=0, best_rank=None, crossovers=0, repairs=0, exact_calls=0,
                  exact_improved=0, exact=[], construction=[], phase_seconds={})
    joint_search._init_stats(detail)
    if start >= deadline:
        return detail
    if (len(people) != len(set(people)) or any(w.get("simulated") for w in d["workers"])
            or prepare(case)[4]):
        return dict(detail, status="review", message="请核查实名人员或缺陷委托单")
    best = None

    def offer(rows, talks, info):
        nonlocal best
        if perf_counter() >= deadline:
            return
        rank = list(info["rank"])
        improves = best is None or rank < best["rank"]
        if not improves and rank[:2] != best["rank"][:2]:
            return
        ok = emit(rows, talks, info)
        if ok is False:
            return
        detail["emitted"] += 1
        if detail["first_seconds"] is None:
            detail["first_seconds"] = perf_counter() - start
        if improves:
            best = dict(rows=rows, briefings=talks, rank=rank)
            detail.update(best_rank=rank, best_phase=info["phase"])

    def submit(q, phase, batch=()):
        entry = dict(phase=phase, batch=list(batch), score=None)
        detail["construction"].append(entry)
        if q is not None:
            entry.update(score=list(q["rank"]), deferred=list(q["deferred"]))
            offer(q["rows"], q["briefings"], dict(phase=phase, **joint_search.summary(q)))

    profiles = dict(joint_search.seed_cases(case, seed))
    first = None
    for label in ("grade_first", "scarcity_first", "original", "labor_first"):
        if perf_counter() >= deadline:
            break
        first = joint_search._decode(case, profiles[label], deadline, detail)
        submit(first, "initial_" + label)
        if first is not None:
            break

    if first and first["deferred"]:
        # Do not update the target set between orderings. Different tie breaks
        # can produce a better finish for the same selection of accepted orders.
        cutoff = min(deadline, perf_counter() + .42 * (deadline - perf_counter()))
        for level, selected in _targets(first["deferred"], orders):
            for label in ("grade_first", "scarcity_first"):
                if perf_counter() >= cutoff:
                    break
                detail["attempts"] += 1
                try:
                    proposal = _batch(profiles[label], selected, cutoff)
                except SearchDeadline:
                    joint_search._failure(detail, "deadline")
                    break
                fresh = None
                if proposal is not None and perf_counter() < cutoff:
                    try:
                        # Recompute closures, hours, priority counts, and full
                        # staffing on the original unpromoted plan.
                        fresh = joint_search.recheck(case, *proposal[:2])
                        detail["valid"] += 1
                    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                        joint_search._failure(detail, "rejected")
                else:
                    joint_search._failure(detail, "construction_failed")
                submit(fresh, "batch_" + level + "_" + label, selected)
            if (perf_counter() >= cutoff or
                    (best and len({r["order"] for r in best["rows"]}) == n)):
                break
    detail["phase_seconds"]["construct"] = perf_counter() - start

    # When all orders fit, favour critical-time and worker substitutions.
    # If work is still missing, also explore changes to the ordering itself.
    if best is None or len({r["order"] for r in best["rows"]}) < n:
        t = perf_counter()
        if t < deadline:
            end = t + (.50 if best else 1.) * (deadline - t)
            search = joint_search.run(case, "GA_ALNS", seed, end, offer,
                                      incumbent=best, round_limit=28)
            detail.update(crossovers=search["crossovers"], repairs=search["repairs"])
        detail["phase_seconds"]["GA_ALNS"] = perf_counter() - t

    for method, share in (("CP", .56), ("MIP", 1.)):
        t = perf_counter()
        if best is None or deadline - t < max(.045, .0008*n):
            break
        sub = joint_exact.run(case, method, seed, t + share*(deadline - t), offer, incumbent=best)
        detail["exact_calls"] += sub["solve_calls"]
        detail["exact_improved"] += sub["improvements"]
        detail["exact"].append({k: sub[k] for k in ("method","rounds","columns","solve_calls",
            "improvements","verified","rejected","statuses","solver_seconds","best_rank")})
        detail["phase_seconds"][method] = perf_counter() - t
    detail.update(status="verified" if best else "unknown", elapsed_seconds=perf_counter() - start)
    return detail
