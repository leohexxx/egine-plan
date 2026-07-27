"""
20轮随机交叉验证测试 — UX优化验证

测试目标:
  1. 随机抽取项目子集 + 人员子集
  2. 运行 min_time 和 min_people
  3. 验证进度条、输出格式、瓶颈分析、Excel输出
  4. 统计通过率和问题

用法:
  python cross_validation_test.py
"""
import sys
import os
import time
import copy
import random
import json
import tempfile
from datetime import datetime
from pathlib import Path

# Path setup
_script_dir = os.path.dirname(os.path.abspath(__file__))
_parent_dir = os.path.dirname(_script_dir)
if _parent_dir not in sys.path:
    sys.path.insert(0, _parent_dir)

# Suppress excessive logging
os.environ['LOG_LEVEL'] = 'WARNING'

from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
from engine_plan.ga import GAConfig
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.orchestrator import _run_min_time
from engine_plan.min_people_solver import solve_min_people
from engine_plan.writer import write_excel, write_gantt_json
from engine_plan.interactive import _make_progress_callback, _fmt_duration

# Constants
N_ROUNDS = 20
SEED_BASE = 42
POP_SIZE = 15
MAX_GENS = 8  # Fast mode for testing

DEFAULT_CALENDAR_CONFIG = {
    "default": {
        "Monday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Tuesday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Wednesday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Thursday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Friday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Saturday": [], "Sunday": [],
    },
    "overtime_threshold": 4, "overrides": {},
}


def load_data():
    """加载完整数据集"""
    proj_file = os.path.join(_parent_dir, "测试数据_项目_v2.xlsx")
    worker_file = os.path.join(_parent_dir, "测试数据_人员.xlsx")
    
    projects = read_excel(proj_file)
    workers = read_workers(worker_file)
    print(f"完整数据: {len(projects)} 项目, {len(workers)} 人员")
    return projects, workers


def sample_data(projects, workers, seed):
    """随机抽样"""
    rng = random.Random(seed)
    
    n_proj = rng.randint(30, 50)
    sampled_proj = rng.sample(projects, min(n_proj, len(projects)))
    
    n_workers = rng.randint(15, 25)
    sampled_workers = rng.sample(workers, min(n_workers, len(workers)))
    
    return sampled_proj, sampled_workers


def run_test(round_num, projects, workers, cal):
    """Run one round of testing"""
    results = {"round": round_num, "errors": [], "warnings": []}
    trade_index = build_worker_trade_index(workers)
    
    ga_config = GAConfig(pop_size=POP_SIZE, max_gens=MAX_GENS, seed=SEED_BASE + round_num)

    # ── Test 1: min_time ──
    try:
        ga_config.progress_callback = _make_progress_callback()
        sys.stdout.write(f"\n  [{round_num:2d}] min_time: ")
        sys.stdout.flush()
        
        mt_result = _run_min_time(
            projects, workers, trade_index,
            ga_config=ga_config, cache=None, event_id=None, seed_ratio=0.3,
            calendar=cal, do_bottleneck=True, resource_limits=None,
        )
        sys.stdout.write("\n")
        
        if mt_result:
            results["mt_makespan"] = mt_result.makespan
            results["mt_end"] = mt_result.calendar_makespan_end
            results["mt_steps"] = len(mt_result.step_schedules)
            results["mt_efficiency"] = mt_result.bottleneck.efficiency if mt_result.bottleneck else 1.0
            results["mt_bottleneck"] = mt_result.bottleneck.primary_bottleneck if mt_result.bottleneck else "N/A"
            
            # Check: all steps scheduled?
            expected_steps = sum(len(p.steps) for p in projects)
            if results["mt_steps"] != expected_steps:
                results["warnings"].append(f"min_time: {results['mt_steps']}/{expected_steps} steps scheduled")
            
            # Check: efficiency ≤ 100%?
            if results["mt_efficiency"] > 1.0:
                results["errors"].append(f"min_time efficiency {results['mt_efficiency']:.2%} > 100%")
            
            # Check: bottleneck has action_options
            if mt_result.bottleneck and mt_result.bottleneck.trades:
                top_trade = mt_result.bottleneck.trades[0]
                if not top_trade.action_options:
                    results["warnings"].append("Bottleneck missing action_options")
        else:
            results["errors"].append("min_time returned None")
            
    except Exception as e:
        results["errors"].append(f"min_time exception: {e}")

    # ── Test 2: min_people ──
    if mt_result:
        try:
            target_hours = mt_result.makespan * 1.2  # 20% buffer
            ga_config2 = GAConfig(pop_size=POP_SIZE, max_gens=MAX_GENS, seed=SEED_BASE + round_num + 100)
            ga_config2.progress_callback = _make_progress_callback()
            sys.stdout.write(f"          min_people (目标{target_hours:.0f}h): ")
            sys.stdout.flush()
            
            mp_result = solve_min_people(
                projects, trade_index,
                target_deadline=target_hours,
                ga_config=ga_config2,
                calendar=cal, verbose=False,
            )
            sys.stdout.write("\n")
            
            if mp_result:
                results["mp_target"] = mp_result.target_deadline
                results["mp_actual"] = mp_result.actual_makespan
                results["mp_total"] = sum(mp_result.trade_worker_counts.values())
                results["mp_iterations"] = mp_result.iterations
                results["mp_converged"] = mp_result.converged
                
                # Check: total > 0
                if results["mp_total"] <= 0:
                    results["errors"].append(f"min_people total={results['mp_total']}")
                
                # Check: reasonable iteration count
                if results["mp_iterations"] > 100:
                    results["warnings"].append(f"min_people {results['mp_iterations']} iterations (high)")
            else:
                results["warnings"].append("min_people returned None")
                
        except Exception as e:
            results["errors"].append(f"min_people exception: {e}")

    # ── Test 3: Excel output ──
    if mt_result:
        try:
            fp = os.path.join(tempfile.gettempdir(), f"test_round{round_num}.xlsx")
            write_excel(mt_result, fp, cal, projects)
            if os.path.getsize(fp) > 1000:
                results["excel_ok"] = True
            else:
                results["warnings"].append(f"Excel file too small: {os.path.getsize(fp)} bytes")
            os.remove(fp)
        except Exception as e:
            results["errors"].append(f"Excel output: {e}")

    # ── Test 4: JSON output ──
    if mt_result:
        try:
            fp = os.path.join(tempfile.gettempdir(), f"test_round{round_num}.json")
            write_gantt_json(mt_result, fp, cal)
            data = json.load(open(fp, 'r', encoding='utf-8'))
            if data.get('tasks'):
                results["json_ok"] = True
                results["json_tasks"] = len(data['tasks'])
            else:
                results["warnings"].append("JSON has no tasks")
            os.remove(fp)
        except Exception as e:
            results["errors"].append(f"JSON output: {e}")

    return results


def format_summary(all_results):
    """Format and print summary"""
    print("\n" + "=" * 70)
    print("  20轮交叉验证测试 — 结果汇总")
    print("=" * 70)
    
    # Stats
    total = len(all_results)
    errors_total = sum(len(r["errors"]) for r in all_results)
    warnings_total = sum(len(r["warnings"]) for r in all_results)
    
    # min_time stats
    mt_ok = sum(1 for r in all_results if "mt_makespan" in r)
    mt_avg_h = sum(r.get("mt_makespan", 0) for r in all_results) / max(mt_ok, 1)
    mt_avg_eff = sum(r.get("mt_efficiency", 0) for r in all_results) / max(mt_ok, 1)
    
    # min_people stats
    mp_ok = sum(1 for r in all_results if "mp_total" in r)
    mp_avg_total = sum(r.get("mp_total", 0) for r in all_results) / max(mp_ok, 1)
    mp_converged = sum(1 for r in all_results if r.get("mp_converged"))
    
    # Output tests
    excel_ok = sum(1 for r in all_results if r.get("excel_ok"))
    json_ok = sum(1 for r in all_results if r.get("json_ok"))
    
    print(f"\n  测试轮数: {total}")
    print(f"  错误总数: {errors_total}  |  警告总数: {warnings_total}")
    print(f"\n  ── min_time ──")
    print(f"  成功率: {mt_ok}/{total}  |  平均工期: {mt_avg_h:.1f}h")
    print(f"  平均效率: {mt_avg_eff:.1%}  |  瓶颈覆盖: {sum(1 for r in all_results if r.get('mt_bottleneck') and r['mt_bottleneck'] != 'N/A')}/{total}")
    print(f"\n  ── min_people ──")
    print(f"  成功率: {mp_ok}/{total}  |  平均人数: {mp_avg_total:.1f}人")
    print(f"  收敛率: {mp_converged}/{mp_ok}  |  平均迭代: {sum(r.get('mp_iterations',0) for r in all_results)/max(mp_ok,1):.1f}")
    print(f"\n  ── 输出测试 ──")
    print(f"  Excel输出: {excel_ok}/{total}  |  JSON输出: {json_ok}/{total}")
    
    # Print detailed errors if any
    if errors_total > 0:
        print(f"\n  {'─'*50}")
        print(f"  详细错误:")
        for r in all_results:
            for err in r["errors"]:
                print(f"    第{r['round']}轮: {err}")
    
    if warnings_total > 0:
        print(f"\n  {'─'*50}")
        print(f"  警告列表 (前10条):")
        count = 0
        for r in all_results:
            for w in r["warnings"]:
                if count < 10:
                    print(f"    第{r['round']}轮: {w}")
                count += 1
    
    # Score
    score = 5.0  # Base
    if mt_ok == total: score += 1.0
    if mp_ok == total: score += 0.5
    if excel_ok == total: score += 0.5
    if json_ok == total: score += 0.5
    if errors_total == 0: score += 1.5
    if warnings_total <= 3: score += 1.0
    if mt_avg_eff >= 0.4: score += 0.5
    if mp_converged >= total * 0.6: score += 0.5
    
    print(f"\n  {'─'*50}")
    print(f"  UX优化验证评分: {score:.1f}/10.0")
    if score >= 9.0:
        print(f"  评级: ★★★★★ 优秀 — 所有功能稳定可靠")
    elif score >= 8.0:
        print(f"  评级: ★★★★☆ 良好 — 偶有边际问题")
    elif score >= 7.0:
        print(f"  评级: ★★★☆☆ 合格 — 有少量问题需关注")
    else:
        print(f"  评级: ★★☆☆☆ 需改进")
    
    return {
        "total": total, "errors": errors_total, "warnings": warnings_total,
        "mt_ok": mt_ok, "mp_ok": mp_ok, "excel_ok": excel_ok, "json_ok": json_ok,
        "mt_avg_h": mt_avg_h, "mt_avg_eff": mt_avg_eff, "mp_avg_total": mp_avg_total,
        "mp_converged": mp_converged, "score": score,
    }


def main():
    print("=" * 70)
    print("  调度引擎 V7 — 20轮随机交叉验证测试")
    print(f"  开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  GA参数: 种群={POP_SIZE}, 代数={MAX_GENS} (快速模式)")
    print("=" * 70)
    
    # Load full data
    print("\n加载数据...")
    projects, workers = load_data()
    cal = WorkingCalendar(DEFAULT_CALENDAR_CONFIG, base_date="2026-06-19")
    
    all_results = []
    t_start = time.time()
    
    for round_num in range(1, N_ROUNDS + 1):
        sampled_proj, sampled_workers = sample_data(projects, workers, SEED_BASE + round_num)
        print(f"\n第 {round_num:2d}/{N_ROUNDS} 轮: {len(sampled_proj)} 项目, {len(sampled_workers)} 人员")
        
        result = run_test(round_num, sampled_proj, sampled_workers, cal)
        all_results.append(result)
        
        # Quick status
        err = len(result["errors"])
        wrn = len(result["warnings"])
        status = "✓" if err == 0 else f"✗({err}err)"
        print(f"         结果: {status} {wrn} warnings  |  累计耗时: {time.time()-t_start:.0f}s")
    
    elapsed = time.time() - t_start
    print(f"\n全部测试完成，总耗时: {elapsed:.0f}s ({elapsed/60:.1f}min)")
    
    summary = format_summary(all_results)
    
    # Save results
    out_path = os.path.join(_script_dir, "交叉验证结果.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"timestamp": datetime.now().isoformat(), "summary": summary,
                   "details": all_results}, f, ensure_ascii=False, indent=2)
    print(f"\n详细结果已保存: {out_path}")
    
    return summary


if __name__ == "__main__":
    main()
