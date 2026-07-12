"""
批量随机抽样测试脚本
从 测试数据_项目_v2.xlsx 中随机抽取 >50 个项目，重复 20 次，
每次用 测试数据_人员.xlsx 作为固定人员表进行调度计算，
结果写入 测试文件夹。
"""
import sys
import os
import random
import time
from pathlib import Path

# 确保能找到调度引擎模块
BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE))

from 调度引擎V6.reader import read_excel, read_workers, build_worker_trade_index
from 调度引擎V6.orchestrator import two_level_schedule
from 调度引擎V6.ga import GAConfig
from 调度引擎V6.cache import InspectorCache
from 调度引擎V6.dag import build_global_dag, detect_cycle
from 调度引擎V6.working_calendar import WorkingCalendar
from 调度引擎V6.writer import write_excel, write_gantt_json

# 路径配置
V4_DIR = Path(__file__).parent
PROJ_FILE = V4_DIR / "测试数据_项目_v2.xlsx"
WORKER_FILE = V4_DIR / "测试数据_人员.xlsx"
OUTPUT_DIR = V4_DIR / "测试文件夹"
OUTPUT_DIR.mkdir(exist_ok=True)

# 抽样参数
NUM_RUNS = 20
MIN_PROJECTS = 51  # 每次至少抽 51 个项目（>50）

# 工作时段配置（默认）
DEFAULT_CALENDAR_CONFIG = {
    "default": {
        "Monday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Tuesday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Wednesday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Thursday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Friday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Saturday": [],
        "Sunday": [],
    },
    "overtime_threshold": 4,
    "overrides": {},
}


def main():
    print("=" * 70)
    print("批量随机抽样测试 — 调度引擎 V4")
    print(f"  抽样次数: {NUM_RUNS}")
    print(f"  每次抽样: >50 个项目（最少 {MIN_PROJECTS} 个）")
    print(f"  人员数据: {WORKER_FILE.name}")
    print(f"  输出目录: {OUTPUT_DIR}")
    print("=" * 70)

    # ---- 读全部数据 ----
    print("\n[0] 读取全部数据...")
    all_projects = read_excel(str(PROJ_FILE))
    total = len(all_projects)
    print(f"    全部项目: {total} 个, 工序: {sum(len(p.steps) for p in all_projects)} 道")

    print(f"    读取人员: {WORKER_FILE}")
    workers = read_workers(str(WORKER_FILE))
    trade_index = build_worker_trade_index(workers)
    print(f"    人员: {len(workers)} 人, {len(trade_index)} 个工种")

    # 工作时段
    calendar = WorkingCalendar(DEFAULT_CALENDAR_CONFIG, base_date="2026-06-19")

    # GA 配置
    ga_config = GAConfig(pop_size=50, max_gens=50, seed=42)

    # 汇总记录
    summary_lines = []
    all_results = []

    # ---- 20 次抽样 ----
    for run_idx in range(1, NUM_RUNS + 1):
        print(f"\n{'─' * 60}")
        print(f"[{run_idx}/{NUM_RUNS}] 第 {run_idx} 次抽样...")

        # 随机抽样：数量在 MIN_PROJECTS ~ total 之间随机
        sample_size = random.randint(MIN_PROJECTS, total)
        sampled = random.sample(all_projects, sample_size)
        print(f"    抽取: {sample_size} 个项目, 工序: {sum(len(p.steps) for p in sampled)} 道")

        # DAG 检查
        adj = build_global_dag(sampled)
        has_cycle, path = detect_cycle(adj)
        if has_cycle:
            print(f"    [WARN] 循环依赖: {path[:5]}...")

        # 运行调度
        t0 = time.time()
        try:
            result = two_level_schedule(
                sampled, workers, trade_index,
                mode="min_time",
                ga_config=ga_config,
                cache=None,  # 不用缓存，确保每次独立
                event_id=None,
                seed_ratio=0.3,
                calendar=calendar,
                do_bottleneck=True,
            )
        except Exception as e:
            print(f"    [FAIL] 调度失败: {e}")
            summary_lines.append(f"第{run_idx}次: 抽样{sample_size}项 - 失败({e})")
            continue

        elapsed = time.time() - t0

        if not result:
            print(f"    [FAIL] 无结果")
            summary_lines.append(f"第{run_idx}次: 抽样{sample_size}项 - 无结果")
            continue

        # 生成输出文件名
        output_xlsx = OUTPUT_DIR / f"测试结果_{run_idx:02d}.xlsx"
        output_json = OUTPUT_DIR / f"测试结果_{run_idx:02d}.json"

        # 写入 Excel 和 JSON
        write_excel(result, str(output_xlsx), calendar, sampled)
        write_gantt_json(result, str(output_json), calendar)

        # 收集统计
        makespan_h = result.makespan
        makespan_d = makespan_h / 8
        cal_days = result.total_calendar_days
        n_steps = len(result.step_schedules)

        bottleneck_str = ""
        if result.bottleneck:
            br = result.bottleneck
            bottleneck_str = f"瓶颈:{br.primary_bottleneck} 效率:{br.efficiency:.1%}"

        summary_line = (f"第{run_idx:02d}次: 抽样{sample_size}项/{n_steps}工序 - "
                        f"工期{makespan_h:.1f}h({makespan_d:.1f}工作天/{cal_days:.1f}自然天) "
                        f"耗时{elapsed:.1f}s {bottleneck_str}")
        print(f"    [OK] {summary_line}")
        summary_lines.append(summary_line)

        all_results.append({
            "run": run_idx,
            "sample_size": sample_size,
            "num_steps": n_steps,
            "makespan_h": makespan_h,
            "makespan_d": makespan_d,
            "calendar_days": cal_days,
            "elapsed_s": elapsed,
            "bottleneck": result.bottleneck.primary_bottleneck if result.bottleneck else "",
            "efficiency": result.bottleneck.efficiency if result.bottleneck else 0,
        })

    # ---- 汇总报告 ----
    print(f"\n{'=' * 70}")
    print("20 次抽样测试 — 汇总报告")
    print(f"{'=' * 70}")
    for line in summary_lines:
        print(f"  {line}")

    # 统计
    if all_results:
        makespans = [r["makespan_h"] for r in all_results]
        days = [r["makespan_d"] for r in all_results]
        cal_days = [r["calendar_days"] for r in all_results]
        samples = [r["sample_size"] for r in all_results]
        effs = [r["efficiency"] for r in all_results if r["efficiency"] > 0]

        print(f"\n--- 统计摘要 ---")
        print(f"  成功: {len(all_results)}/{NUM_RUNS} 次")
        print(f"  抽样范围: {min(samples)}~{max(samples)} 个项目")
        print(f"  工期(h): {min(makespans):.1f} ~ {max(makespans):.1f}, "
              f"均值 {sum(makespans)/len(makespans):.1f}")
        print(f"  工期(工作天): {min(days):.1f} ~ {max(days):.1f}, "
              f"均值 {sum(days)/len(days):.1f}")
        print(f"  自然天数: {min(cal_days):.1f} ~ {max(cal_days):.1f}, "
              f"均值 {sum(cal_days)/len(cal_days):.1f}")
        if effs:
            print(f"  效率: {min(effs):.1%} ~ {max(effs):.1%}, 均值 {sum(effs)/len(effs):.1%}")

    # 写 CSV 汇总
    csv_path = OUTPUT_DIR / "汇总统计.csv"
    with open(csv_path, "w", encoding="utf-8-sig") as f:
        f.write("运行次数,抽样项目数,工序数,工期h,工期工作天,自然天数,耗时s,首要瓶颈,效率\n")
        for r in all_results:
            f.write(f"{r['run']},{r['sample_size']},{r['num_steps']},"
                    f"{r['makespan_h']:.1f},{r['makespan_d']:.1f},{r['calendar_days']:.1f},"
                    f"{r['elapsed_s']:.1f},{r['bottleneck']},{r['efficiency']:.3f}\n")
    print(f"\n  CSV 汇总: {csv_path}")

    print(f"\n所有结果已写入: {OUTPUT_DIR}")
    print("完成!")


if __name__ == "__main__":
    main()
