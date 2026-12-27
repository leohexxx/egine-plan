"""Reproduce the 60 independent tiny-instance comparisons from the V7 project root.

Run python -B -X utf8 -m tools.verify_oracle. The exhaustive evaluator lives in
tests/test_oracle.py and uses neither planner.scoring nor planner.verify.
"""

import json
from pathlib import Path
from runpy import run_path

from planner.exact import optimize
from planner.heuristics import heuristic

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = (90, 120, 150, 180, 210)
TOLERANCES = (0, 30, 60)
SEEDS = range(60)
GA_EVALUATIONS = 8


def readable(rank):
    if rank is None:
        return None
    p1, p2, resume, penalty = rank
    return dict(p1=-p1, p2=-p2, resume=resume, cost=penalty)


def run():
    oracle = run_path(str(ROOT / "tests" / "test_oracle.py"))
    generate = oracle["small_plan"]
    enumerate_plans = oracle["enumerate_plans"]
    placement = oracle["placement"]
    failures, details = [], []
    summary = dict(cases=len(SEEDS), feasible=0, infeasible=0, primary_matches=0,
                   balanced_matches=0, infeasible_matches=0, sgs_feasible=0,
                   ga_feasible=0, legal_schedules=0)
    for seed in SEEDS:
        window = WINDOWS[seed % len(WINDOWS)]
        tolerance = TOLERANCES[seed % len(TOLERANCES)]
        row = dict(seed=seed, window=window, tolerance=tolerance)
        details.append(row)
        errors = []
        try:
            plan = generate(seed, window, tolerance)
            legal = enumerate_plans(plan)
            row["legal_schedules"] = len(legal)
            summary["legal_schedules"] += len(legal)
            if legal:
                summary["feasible"] += 1
                best = min(legal.values())
                # Hold P1 and P2 counts at the optimum, then prefer lower cost,
                # breaking ties by earlier restart. Equivalent worker lists are valid.
                balanced = min((score for score in legal.values() if score[:2] == best[:2]
                                and score[2] <= best[2] + tolerance),
                               key=lambda score: (score[3], score[2]))
                row.update(expected_primary=readable(best), expected_balanced=readable(balanced))
            else:
                summary["infeasible"] += 1

            result = optimize(plan, seconds=10)
            row["solver_status"] = result["status"]
            if not legal:
                if result["status"] == "infeasible" and not any(
                        key in result for key in ("primary", "balanced")):
                    summary["infeasible_matches"] += 1
                else:
                    errors.append("穷举无解，但精确引擎给出了其他结论")
            else:
                for key, expected, state in (("primary", best, "status"),
                                             ("balanced", balanced, "balanced_status")):
                    actual = legal.get(placement(result.get(key, [])))
                    row[key] = readable(actual)
                    if result.get(state) == "optimal" and actual == expected:
                        summary[key + "_matches"] += 1
                    else:
                        errors.append(f"{key} 缺方案、未证最优、排法不合法或目标值与穷举不一致")

            for method in ("sgs", "ga"):
                rows = heuristic(plan, genetic=method == "ga", seed=seed, evaluations=GA_EVALUATIONS)
                if rows is None:
                    row[method] = dict(status="unknown")
                    continue
                score = legal.get(placement(rows))
                if score is None:
                    row[method] = dict(status="invalid")
                    errors.append(f"{method} 的人员、工序或时间不在完整合法排法集合内")
                else:
                    row[method] = dict(status="feasible", **readable(score))
                    summary[method + "_feasible"] += 1
        except Exception as exc:
            errors.append(f"{type(exc).__name__} {exc}")
        if errors:
            failures.append(dict(seed=seed, errors=errors))
    settings = dict(seed_first=SEEDS.start, seed_last=SEEDS.stop - 1,
                    windows=list(WINDOWS), tolerances=list(TOLERANCES),
                    selection="按种子分别对窗口列表长度和容差列表长度取余，15 种组合各 4 次",
                    ga_evaluations=GA_EVALUATIONS, per_solve_seconds=10,
                    oracle="tests/test_oracle.py",
                    scope="4 张单各 1 道工序、每道工序 1 人、2 名多能工、单地点短班、前置与互斥。"
                          "穷举验证主案及综合案的目标和合法性，启发式仅验证给出的方案合法性。"
                          "该结果不能外推为大型年修、人员工时或跨机组全局最优证明。")
    return dict(status="failed" if failures else "passed", **summary, failures=failures,
                settings=settings, details=details)


def main():
    result = run()
    dest = ROOT / "results" / "oracle.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("details", "settings")},
                     ensure_ascii=False))
    if result["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
