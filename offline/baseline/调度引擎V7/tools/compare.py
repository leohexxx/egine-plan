"""Repeatable verification ladder. Run from the project root with python -m tools.compare."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import scipy

from planner.exact import optimize
from planner.heuristics import heuristic
from planner.intake import inspect_plan
from planner.scoring import metrics, rank
from planner.verify import check_schedule
from .generate_cases import make_case


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def evaluate(data, method, rng, limit, evaluations):
    then = perf_counter()
    extra = {}
    if method == "MILP":
        output = optimize(data, seconds=limit, compare=False)
        rows, status = output.get("primary"), output["status"]
        extra = {k: output.get(k) for k in ("constraints", "variables", "primary_gap", "solver_message")}
    else:
        rows = heuristic(data, genetic=method == "GA", seed=rng, evaluations=evaluations)
        status = "feasible" if rows is not None else "unknown"
    elapsed = perf_counter() - then
    issues = check_schedule(data, rows) if rows is not None else []
    score = metrics(data, rows) if rows is not None and not issues else {}
    return dict(method=method, seed=rng, status=status if not issues else "invalid",
                seconds=round(elapsed, 6), issues=issues, rows=rows, **score, **extra)


def compare(plans, output, limit, evaluations):
    output.mkdir(exist_ok=True, parents=True)
    meta = dict(python=sys.version, scipy=scipy.__version__, numpy=np.__version__,
                os=platform.platform(), cpu=platform.processor(), logical_cpus=os.cpu_count(),
                limit_seconds_each_milp=limit, evaluations_each_ga=evaluations,
                ga_seeds=[0, 1, 2], samples=plans)
    details = []
    for size, seed in plans:
        data = make_case(seed, size)
        check = inspect_plan(data)
        if check["errors"]:
            raise ValueError(check["errors"])
        inputs = digest(data)
        jobs = [("SGS", None), ("GA", 0), ("GA", 1), ("GA", 2), ("MILP", None)]
        runs = [evaluate(data, method, rng, limit, evaluations) for method, rng in jobs]
        if digest(data) != inputs:
            raise AssertionError("算法改动输入")
        reference = runs[-1]
        for r in runs:
            if r["issues"]:
                raise AssertionError((data["plan"], r["method"], r["issues"]))
            if r["status"] not in ("optimal", "feasible"):
                continue
            if reference["status"] == "infeasible":
                raise AssertionError("其他算法已给出合格方案，整数模型却判为不可行")
            if reference["status"] == "optimal":
                if rank(r) < rank(reference):
                    raise AssertionError("独立校验后有更优方案，不得把参考值标为最优")
                r["same_scope"] = rank(r)[:2] == rank(reference)[:2]
                r["same_finish"] = rank(r)[:3] == rank(reference)[:3]
                r["same_objective"] = rank(r) == rank(reference)
                if r["same_scope"]:
                    r["delta_minutes"] = r["resume"] - reference["resume"]
        details.append(dict(case=data["plan"], size=size, sample_seed=seed, inputs=inputs,
                            data=data, runs=runs))
        print(data["plan"], reference["status"], reference["seconds"], flush=True)
    fields = ("case size sample_seed inputs method seed status seconds p1 p2 resume people peak "
              "person_minutes cost same_scope same_finish same_objective delta_minutes "
              "constraints variables primary_gap").split()
    with (output / "comparison.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for group in details:
            for r in group["runs"]:
                writer.writerow({**group, **r})
    (output / "comparison.json").write_text(
        json.dumps(dict(environment=meta, cases=details), ensure_ascii=False, indent=1, allow_nan=False),
        encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="V7 小规模算法交叉验证")
    parser.add_argument("--out", type=Path, default=Path("results/rerun"))
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--evaluations", type=int, default=60)
    args = parser.parse_args()
    if args.seconds <= 0 or args.evaluations < 1:
        parser.error("请指定正时间预算和评估次数")
    compare([(6, n) for n in range(12)] + [(30, n) for n in range(5)],
            args.out, args.seconds, args.evaluations)
