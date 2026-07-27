"""
V6.1 随机交叉调度测试 — 20轮

每轮随机抽取:
  - 30-50 个项目（从96个中随机）
  - 15-25 个人员（从30人中随机）
测试内容:
  - min_time 调度正确性
  - 约束违反检查
  - 效率指标合理性
  - 多轮稳定性
"""
import sys, os, warnings, random, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings('ignore')

from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.orchestrator import two_level_schedule
from engine_plan.ga import GAConfig
from engine_plan.config import CALENDAR_DEFAULT_CONFIG
from engine_plan.bottleneck import BottleneckAnalyzer


def run_random_test(rounds=20):
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proj_file = os.path.join(project_root, "测试数据_项目_v2.xlsx")
    worker_file = os.path.join(project_root, "测试数据_人员.xlsx")

    # 加载全量数据
    print("=== 加载全量数据 ===")
    all_projects = read_excel(proj_file)
    all_workers = read_workers(worker_file)
    all_trade_index = build_worker_trade_index(all_workers)
    print(f"全量: {len(all_projects)}个项目, {len(all_workers)}人, {len(all_trade_index)}工种")
    total_steps = sum(len(p.steps) for p in all_projects)
    print(f"总工序: {total_steps}")

    results_log = []
    errors_log = []

    for rnd in range(1, rounds + 1):
        seed = rnd * 13 + 7
        random.seed(seed)

        n_projects = random.randint(30, 50)
        n_workers = random.randint(15, 25)

        # 🆕 V6.1: 保证人员工种至少覆盖项目所需工种的 80%
        max_retries = 10
        for retry in range(max_retries):
            selected_projects = random.sample(all_projects, min(n_projects, len(all_projects)))
            selected_workers = random.sample(all_workers, min(n_workers, len(all_workers)))

            # 收集项目所需的所有工种
            needed_trades: set[str] = set()
            for p in selected_projects:
                for s in p.steps:
                    for wa in s.workers:
                        needed_trades.add(wa.trade)
            # 收集人员所覆盖的工种
            worker_trades: set[str] = set()
            for w in selected_workers:
                worker_trades.update(w.trades)
            # 检查覆盖率
            if needed_trades:
                covered = needed_trades & worker_trades
                coverage = len(covered) / len(needed_trades)
                if coverage >= 0.8 or retry == max_retries - 1:
                    break
            else:
                break

        trade_index = build_worker_trade_index(selected_workers)
        selected_steps = sum(len(p.steps) for p in selected_projects)

        print(f"\n--- Round {rnd}/{rounds} ---")
        print(f"  项目: {len(selected_projects)}个, 工序: {selected_steps}道, "
              f"人员: {len(selected_workers)}人, 工种: {len(trade_index)}, "
              f"工种覆盖: {len(covered)}/{len(needed_trades)}")

        calendar = WorkingCalendar(CALENDAR_DEFAULT_CONFIG, base_date="2026-06-19")
        ga_config = GAConfig(pop_size=15, max_gens=15, seed=seed, early_stop_gens=8)
        # pop_size<16 禁用 GA 并行评估，避免 Windows spawn 子进程崩溃

        t0 = time.time()
        result = None
        try:
            result = two_level_schedule(
                selected_projects, selected_workers, trade_index,
                mode="min_time", ga_config=ga_config, cache=None,
                event_id=None, seed_ratio=0.2, calendar=calendar,
                do_bottleneck=True,
            )
        except Exception as e:
            # V6.1: 如果是子进程崩溃，重试用更小种群（禁用并行）
            if "process" in str(e).lower() and ga_config.pop_size >= 16:
                print(f"  [RETRY] 子进程崩溃，降级为 pop=10（禁用并行）")
                ga_config = GAConfig(pop_size=10, max_gens=12, seed=seed, early_stop_gens=5)
                try:
                    result = two_level_schedule(
                        selected_projects, selected_workers, trade_index,
                        mode="min_time", ga_config=ga_config, cache=None,
                        event_id=None, seed_ratio=0.2, calendar=calendar,
                        do_bottleneck=True,
                    )
                except Exception as e2:
                    errors_log.append({"round": rnd, "error": str(e2), "type": "exception_retry"})
                    print(f"  [ERROR] 重试也失败: {e2}")
                    continue
            else:
                errors_log.append({"round": rnd, "error": str(e), "type": "exception"})
                print(f"  [ERROR] 异常: {e}")
                continue

        elapsed = time.time() - t0
        if result is None:
            errors_log.append({"round": rnd, "error": "调度返回None", "type": "no_result"})
            print(f"  [FAIL] 调度返回None")
            continue

        # 检查约束
        violations = []
        for key, s in result.step_schedules.items():
            if s.start >= s.end:
                violations.append(f"{key}: start({s.start:.1f})>=end({s.end:.1f})")

        # 工序完整性检查
        sched_steps = len(result.step_schedules)
        completion = sched_steps / selected_steps if selected_steps > 0 else 1.0

        # 检查 makespan 合理性
        min_duration = min(s.duration for p in selected_projects for s in p.steps) if selected_steps > 0 else 1
        makespan_ok = result.makespan >= min_duration

        # 效率检查
        eff = result.bottleneck.efficiency if result.bottleneck else 0
        eff_ok = 0 < eff <= 1.0

        # 状态分级
        if len(violations) > 0:
            status = "FAIL"
        elif completion < 0.85:
            status = "WARN"  # 工序缺漏 > 15%，可能工种覆盖不足
        elif not makespan_ok or not eff_ok:
            status = "WARN"
        else:
            status = "OK"

        log_entry = {
            "round": rnd, "seed": seed,
            "n_projects": len(selected_projects),
            "n_workers": len(selected_workers),
            "n_steps": selected_steps,
            "scheduled_steps": sched_steps,
            "makespan_h": round(result.makespan, 1),
            "effort_makespan_h": round(result.effort_makespan, 1),
            "efficiency": round(eff, 3),
            "bottleneck": result.bottleneck.primary_bottleneck if result.bottleneck else "",
            "trade_lower": round(result.bottleneck.theoretical_makespan, 1) if result.bottleneck else 0,
            "dag_lower": round(result.bottleneck.dag_lower_bound, 1) if result.bottleneck else 0,
            "elapsed_s": round(elapsed, 1),
            "violations": len(violations),
            "status": status,
        }
        results_log.append(log_entry)

        print(f"  [{status}] makespan={result.makespan:.1f}h, "
              f"steps={sched_steps}/{selected_steps}, "
              f"eff={eff:.1%}, "
              f"bn={log_entry['bottleneck']}, "
              f"t={elapsed:.1f}s")
        if violations:
            for v in violations[:3]:
                print(f"    VIOLATION: {v}")

    # 汇总
    print(f"\n{'='*60}")
    print(f"=== 汇总 ({len(results_log)}/{rounds} 轮有效) ===")
    print(f"{'='*60}")

    if results_log:
        makes = [r["makespan_h"] for r in results_log]
        effs = [r["efficiency"] for r in results_log]
        ok_count = sum(1 for r in results_log if r["status"] == "OK")
        warn_count = sum(1 for r in results_log if r["status"] == "WARN")
        fail_count = sum(1 for r in results_log if r["status"] == "FAIL")

        print(f"  OK: {ok_count}, WARN: {warn_count}, FAIL: {fail_count}")
        print(f"  makespan: min={min(makes):.1f}h, max={max(makes):.1f}h, avg={sum(makes)/len(makes):.1f}h")
        print(f"  efficiency: min={min(effs):.3f}, max={max(effs):.3f}, avg={sum(effs)/len(effs):.3f}")
        print(f"  avg elapsed: {sum(r['elapsed_s'] for r in results_log)/len(results_log):.1f}s")

        # 瓶颈统计
        bn_count = {}
        for r in results_log:
            bn = r.get("bottleneck", "?")
            bn_count[bn] = bn_count.get(bn, 0) + 1
        print(f"  bottleneck分布: {bn_count}")

    if errors_log:
        print(f"\n  错误 ({len(errors_log)}):")
        for e in errors_log:
            print(f"    Round {e['round']}: {e['error']}")

    # 保存详细日志
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "random_test_results.json")
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump({"results": results_log, "errors": errors_log}, f, ensure_ascii=False, indent=2)
    print(f"\n详细日志: {log_path}")

    return results_log, errors_log


if __name__ == "__main__":
    run_random_test(rounds=20)
