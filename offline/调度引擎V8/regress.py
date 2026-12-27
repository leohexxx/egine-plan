"""Run V8 integration tests and join test identities to the inherited, audited rules."""
from __future__ import annotations
import csv, hashlib, inspect, re, json, argparse, unittest
from collections import defaultdict
from time import perf_counter
from pathlib import Path
from bench import ROOT, V7, read, save, stamp, bind
from race import sha
from check import require
from audit.run_audit import inventory

OUT=ROOT/"evidence"
MATRIX=OUT/"业务约束逐条验收.csv"
TESTS=OUT/"regression.json"

# Additional cross references are only pointers to related V8 tests, not a
# replacement for the specific V7 business assertions linked in audit/rules.csv.
EXTRA={
 "all_jobs_fixed":"22 23a 50",
 "profile_changed":"17 99",
 "different_scope":"99",
 "retarget_reuse":"30 50 99",
 "weighted_tolerance_does_not_trade_projects":"23b 112",
 "missing_rules_not_business_ready":"25 28 111",
 "time_permissions_override_cache":"29 31 99",
 "input_guard":"111",
 "legacy_v7":"99",
 "temporary_link_no_rights":"11 13",
 "reject_simulated_staff":"61",
 "partial_input":"111",
 "overtime_and_headcount_distinct_from_time":"30 50",
 "night_projection_releases_obsolete_times":"31 99",
 "prior_duty_conflicts_with_hours_without_direct_overlap":"25 28 66",
 "qualification_busy_absence_and_reserve_rechecked":"17 93 95",
 "degree_and_level_neutral_keep_hard_masks":"21 108",
 "affected_prerequisite_releases_dependents":"7 104",
 "disjoint_mutex_bound_and_large_seed":"23b 106",
 "memory_rename_permutation_and_scope":"2b 99",
 "dirty_closure_covers_dependency_mutex_and_team_briefing":"7 53 106",
 "history_renumbers_and_moves_plan":"91 99",
 "unit_scope_cannot_borrow":"96",
 "authorized_overtime_intersection_and_certificate_validity":"20 24 29",
 "temporary_arrival_is_charged_once_or_held_for_review":"37 41 56",
 "shared_equipment_does_not_pass_on_personnel_alone":"49",
 "pending_or_stale_external_confirmation_blocks_emission":"83",
 "execution_locked_and_overdue_calls":"100",
 "weighted_history_not_coalesced_as_boolean":"18 78",
}


def check_source():
    e=read(ROOT/'audit/evidence.json')
    s=e['stats']
    content=json.dumps(inventory(V7),sort_keys=True,separators=(",",":")).encode()
    require(hashlib.sha256(content).hexdigest()==s["source_sha256"],"V7 R4 differs from audited tree")
    require(s["tests"]==565 and s["acceptance_exit_code"]==0 and s["probe_pairs"]==11,"V7 suite")
    rules=e["rules"]
    expected=[str(i)+x for i in range(1,114) for x in ("ab" if i in (2,15,23) else [""])]
    require([r["id"] for r in rules]==expected,"question numbers")
    for r in rules:
        require(r['status']=="passed" and r["primary"] in e["tests"],r['id'])
    return e


def flatten(suite):
    for t in suite:
        if isinstance(t,unittest.TestSuite):yield from flatten(t)
        else:yield t


def enumerate_tests(suite):
    index={}
    for t in flatten(suite):
        method=getattr(t,t._testMethodName)
        src=Path(inspect.getsourcefile(method)).resolve()
        k=method.__name__
        q=[str(int(i)) for i in re.findall(r"_q(\d+)",k)]+EXTRA.get(k[5:],"").split()
        index[t.id()]=dict(file=src.name,line=inspect.getsourcelines(method)[1],related=q)
    require(set(EXTRA)<={k.rsplit(".",1)[-1][5:] for k in index},"stale test link")
    return index


def execute(cpu=None):
    if cpu is not None:bind(cpu)
    check_source()
    suite=unittest.defaultTestLoader.discover(str(ROOT),pattern="test_*.py")
    index=enumerate_tests(suite)
    start=perf_counter()
    outcome=unittest.TextTestRunner(verbosity=1).run(suite)
    require(outcome.wasSuccessful() and len(index)==outcome.testsRun and
            not (outcome.skipped or outcome.expectedFailures),"V8 failures")
    save(TESTS,dict(at=stamp(),seconds=perf_counter()-start,core=cpu,passed=len(index),
                     files={p.name:sha(p) for p in sorted(ROOT.glob('*.py')) if p.name.startswith('test_')
                            or p.name in ('run.py','hybrid.py','regress.py')},tests=index))
    return matrix(True)


def matrix(write=False):
    inherited=check_source()
    x=read(TESTS)
    for k,h in x["files"].items():require(sha(ROOT/k)==h,k)
    require(x["passed"]==len(x["tests"]) and len(x["tests"])>=68,"V8 tests")
    m=defaultdict(list)
    for k,y in x["tests"].items():
        for q in y["related"]:m[q].append(f"{y['file']}#L{y['line']} {k.split('.')[-1]}")
    with (ROOT/'audit/rules.csv').open(encoding="utf-8-sig",newline="") as h:rows=list(csv.reader(h))
    rows[0].extend(["V8 复验依据","相关 V8 入口及算法专项用例（含行号）"])
    require(len(rows)==117,len(rows))
    for row,r in zip(rows[1:],inherited["rules"]):
        require(row[:2]==[r["id"],r["title"]],row[0])
        extra=m.get(row[0],[])
        row.extend(["继承模块 + 相关 V8 测试" if extra else "继承模块复验"," | ".join(extra)])
    if write:
        with MATRIX.open("w",encoding="utf-8-sig",newline="") as h:csv.writer(h).writerows(rows)
    else:
        with MATRIX.open(encoding="utf-8-sig",newline="") as h:require(list(csv.reader(h))==rows,"rule list")
    print("V7 R4 / V8 / 业务项 / 含 V8 关联用例",inherited["stats"]["tests"],x["passed"],len(rows)-1,len(m))
    return rows


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--cpu",type=int)
    ap.add_argument("--verify",action="store_true")
    a=ap.parse_args()
    matrix() if a.verify else execute(a.cpu)
