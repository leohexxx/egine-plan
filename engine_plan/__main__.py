"""命令行入口：python -m engine_plan。"""
import argparse
import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine_plan import __version__
from engine_plan.reader import read_excel, read_workers, build_worker_trade_index, read_working_hours_config
from engine_plan.orchestrator import two_level_schedule
from engine_plan.ga import GAConfig
from engine_plan.cache import InspectorCache
from engine_plan.writer import write_excel, write_gantt_json
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.dag import build_global_dag, detect_cycle


def main():
    parser = argparse.ArgumentParser(
        description=f"维修作业标准智能调度引擎 V{__version__} (双逻辑+交互+持证推荐)"
    )

    # 数据输入
    parser.add_argument("input", nargs="?", help="输入Excel文件路径")
    parser.add_argument("-o", "--output", default="调度结果_V6.xlsx", help="输出Excel路径")
    parser.add_argument("--json", default=None, help="输出甘特图JSON路径")
    parser.add_argument("--workers", default=None, help="人员数据库Excel路径")
    parser.add_argument("--calendar-config", default=None, help="工作时段YAML配置文件路径")
    parser.add_argument("--base-date", default="2026-06-19", help="基准开始日期")

    # 模式
    parser.add_argument("-m", "--mode", choices=["min_people", "min_time", "both", "interactive"],
                        default="interactive", help="调度模式 (默认 interactive)")

    # 逻辑二参数
    parser.add_argument("--deadline", type=float, default=None, help="目标工期（模式min_people用）")

    # GA 参数
    parser.add_argument("--pop-size", type=int, default=80, help="GA种群大小")
    parser.add_argument("--max-gens", type=int, default=100, help="GA最大代数")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")

    # V6 新增
    parser.add_argument("--cert-recommend", action="store_true",
                        help="输出持证推荐")
    parser.add_argument("--force-schedule", action="store_true",
                        help="允许同一人员池加班（单人最长12h/天）")
    parser.add_argument("--force-deadline", type=float, default=None,
                        help="加班候选排程的目标工期(h)")
    parser.add_argument("--show-both-options", action="store_true",
                        help="min_people 显示A/B两个缺人选项")

    # 缓存
    parser.add_argument("--cache-dir", default=".调度缓存", help="缓存目录")
    parser.add_argument("--event-id", default=None, help="事件标识")
    parser.add_argument("--seed-ratio", type=float, default=0.3, help="历史种子占比")
    parser.add_argument("--no-cache", action="store_true", help="禁用缓存")
    parser.add_argument("--no-bottleneck", action="store_true", help="禁用瓶颈分析")
    parser.add_argument("--validate", action="store_true", help="运行约束校验")

    args = parser.parse_args()

    # ---- 交互模式（默认） ----
    if args.mode == "interactive":
        if not args.input:
            print("用法: python -m engine_plan <项目Excel> [--workers <人员Excel>]")
            print("     无参数进入交互模式")
            # 尝试默认数据
            proj_file = PROJECT_ROOT / "测试数据_项目_v2.xlsx"
            worker_file = PROJECT_ROOT / "测试数据_人员.xlsx"
            if os.path.exists(proj_file) and os.path.exists(worker_file):
                print(f"     使用默认数据: {proj_file}")
                from engine_plan.interactive import run_interactive
                run_interactive(proj_file, worker_file,
                               GAConfig(pop_size=args.pop_size, max_gens=args.max_gens, seed=args.seed),
                               base_date=args.base_date)
                return
            else:
                sys.exit(1)

        from engine_plan.interactive import run_interactive
        default_workers = PROJECT_ROOT / "测试数据_人员.xlsx"
        run_interactive(args.input, args.workers or str(default_workers),
                       GAConfig(pop_size=args.pop_size, max_gens=args.max_gens, seed=args.seed),
                       base_date=args.base_date)
        return

    # ---- 非交互模式 ----
    if not args.input:
        print("错误: 需要指定输入文件")
        sys.exit(1)

    # ---- 读取项目数据 ----
    print(f"读取项目: {args.input}")
    projects = read_excel(args.input)
    print(f"   共 {len(projects)} 个项目, {sum(len(p.steps) for p in projects)} 道工序")

    if not projects:
        print("未找到任何项目")
        sys.exit(1)

    # ---- 依赖环检测 ----
    adj = build_global_dag(projects)
    has_cycle, path = detect_cycle(adj)
    if has_cycle:
        print(f"[WARN] 警告: 检测到循环依赖: {path[:10]}...")
    else:
        print("依赖图检测: 无循环依赖")

    # ---- 工作时段配置 ----
    calendar = None
    if args.calendar_config:
        print(f"读取工作时段配置: {args.calendar_config}")
        wc_config = read_working_hours_config(args.calendar_config)
        calendar = WorkingCalendar(wc_config, base_date=args.base_date)
    else:
        default_config = {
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
        calendar = WorkingCalendar(default_config, base_date=args.base_date)
        print(f"使用默认工作时段: 08:00-12:00, 14:00-18:00 (周一至周五)")

    # ---- 读取人员数据 ----
    workers = []
    trade_index = {}

    if args.workers and os.path.exists(args.workers):
        print(f"读取人员: {args.workers}")
        workers = read_workers(args.workers)
        trade_index = build_worker_trade_index(workers)
        print(f"   共 {len(workers)} 人, {len(trade_index)} 个工种")
        multi_trade = sum(1 for w in workers if len(w.trades) > 1)
        print(f"   其中多工种人员: {multi_trade} 人")
        for trade, wlist in sorted(trade_index.items()):
            print(f"     {trade}: {len(wlist)}人")
    else:
        print("未提供人员数据，生成虚拟人员...")
        all_trades = set()
        for p in projects:
            all_trades.update(p.job_inputs.keys())
        from engine_plan.models import Worker
        for trade in all_trades:
            max_count = max((p.job_inputs.get(trade, 0) for p in projects), default=5)
            all_zones = set(p.zone for p in projects if p.zone)
            for i in range(max(max_count, 10)):
                workers.append(Worker(
                    name=f"{trade}_{i+1}",
                    trades={trade},
                    familiar_zones=all_zones,
                    total_jobs=100,
                    zone_job_counts={z: 10 for z in all_zones},
                ))
        trade_index = build_worker_trade_index(workers)
        print(f"   生成虚拟人员: {len(workers)} 人, {len(trade_index)} 个工种")

    # ---- 缓存 ----
    if args.no_cache:
        cache = None
    else:
        cache = InspectorCache(cache_dir=args.cache_dir)

    # ---- GA 配置 ----
    ga_config = GAConfig(
        pop_size=args.pop_size,
        max_gens=args.max_gens,
        seed=args.seed,
    )

    # 🆕 UX优化: 非交互模式也显示进度
    if args.mode != "interactive":
        import time as _time
        _last = [0.0]
        def _cli_progress(gen, max_gens, best_fit, elapsed):
            if elapsed - _last[0] >= 1.0 or gen >= max_gens:
                _last[0] = elapsed
                pct = gen / max_gens if max_gens > 0 else 1
                bar_w = 25
                filled = int(bar_w * pct)
                bar = "█" * filled + "░" * (bar_w - filled)
                fit_str = f"{best_fit:.1f}h" if best_fit < float('inf') else "—"
                eta = ""
                if pct > 0.01 and pct < 1.0:
                    eta_s = elapsed / pct - elapsed
                    eta = f" 剩余≈{eta_s:.0f}s"
                sys.stdout.write(f"\r  [{bar}] {gen}/{max_gens}代  最优:{fit_str}  耗时:{elapsed:.0f}s{eta}   ")
                sys.stdout.flush()
        ga_config.progress_callback = _cli_progress

    # ================================================================
    # 运行
    # ================================================================
    modes_to_run = []
    if args.mode == "both":
        modes_to_run = ["min_time", "min_people"]
    else:
        modes_to_run = [args.mode]

    result = None

    for mode in modes_to_run:
        print(f"\n{'='*60}")
        print(f"运行模式: {mode}")
        print(f"{'='*60}")

        result = two_level_schedule(
            projects, workers, trade_index,
            mode=mode,
            target_deadline=args.deadline,
            ga_config=ga_config,
            cache=cache,
            event_id=args.event_id,
            seed_ratio=args.seed_ratio,
            calendar=calendar,
            do_bottleneck=not args.no_bottleneck,
        )

        if not result:
            print(f"调度失败 ({mode})")
            continue

        sys.stdout.write("\n")  # 进度条后换行
        print(f"\n{'='*60}")
        print(f"排程完成 ({mode})")
        print(f"{'='*60}")
        print(f"   模式: {mode}")
        print(f"   总工期: {result.makespan:.1f}h ({result.makespan/8:.1f}工作天)")
        print(f"   自然天数: {result.total_calendar_days:.1f}天")
        print(f"   工序数: {len(result.step_schedules)}")
        if result.calendar_makespan_end:
            print(f"   📅 预计完成: {result.calendar_makespan_end}")

        # 利用率
        if result.trade_utilization:
            print(f"   工种利用率:")
            for trade, util in sorted(result.trade_utilization.items(),
                                       key=lambda x: x[1], reverse=True):
                bar = "█" * min(20, int(util * 20))
                print(f"     {trade}: {bar} {util:.1%}")

        # 统计
        total_zone_penalty = 0
        zone_penalty_count = 0
        continuous_count = 0
        for sched in result.step_schedules.values():
            if sched.zone_penalties:
                zone_penalty_count += len(sched.zone_penalties)
                total_zone_penalty += sum(p for _, _, p in sched.zone_penalties)
            if sched.penetrates_off_hours:
                continuous_count += 1

        if zone_penalty_count > 0:
            print(f"   作业区不熟悉分配: {zone_penalty_count} 次, 总惩罚: {total_zone_penalty:.1f}")
        if continuous_count > 0:
            print(
                f"   不可打断连续工序: {continuous_count} 道"
                "（可穿透午休等非工作时段）"
            )

        # ---- min_people 特有输出 ----
        if mode == "min_people" and hasattr(result, '_min_people_info'):
            info = result._min_people_info
            print(f"\n--- 人员需求方案 (min_people) ---")
            print(f"   目标工期: {info['target_deadline']:.1f}h ({info['target_deadline']/8:.1f} 工作天)")
            print(f"   迭代次数: {info['iterations']}, 已收敛: {info['converged']}")
            print(f"   最少各工种人数:")
            for trade, count in sorted(info['trade_worker_counts'].items(),
                                        key=lambda x: x[1], reverse=True):
                orig = info['original_worker_counts'].get(trade, 0)
                shortage = count - orig if count > orig else 0
                flag = f" (现有{orig}人, 缺{shortage}人)" if shortage > 0 else f" (现有{orig}人, 够)"
                print(f"     {trade}: {count} 人{flag}")
            if info.get('recommendations'):
                print(f"   建议:")
                for rec in info['recommendations']:
                    print(f"     - {rec}")

            # 两个选项
            if args.show_both_options:
                print(f"\n--- 选项A: 按现有持证 ---")
                for trade, s in sorted(info.get('option_a_shortage', {}).items(),
                                       key=lambda x: x[1], reverse=True):
                    if s > 0:
                        need = info['trade_worker_counts'].get(trade, 0)
                        have = info['original_worker_counts'].get(trade, 0)
                        print(f"  {trade}: 缺 {s} 人 (需要{need}, 现有持证{have})")
                if info.get('total_shortage_a', 0) == 0:
                    print(f"  所有工种持证充足")
                else:
                    print(f"  共缺 {info['total_shortage_a']} 人次")

                print(f"\n--- 选项B: 持证全齐 ---")
                total_b = info.get('total_shortage_b', 0)
                if total_b == 0:
                    print(f"  假设全员持证，所有工种充足，只需补证无需加人")
                else:
                    print(f"  即使全员持证也缺 {total_b} 人次")

        # ---- 瓶颈报告 ----
        if result.bottleneck and result.bottleneck.trades:
            print(f"\n--- 瓶颈分析 ---")
            print(f"   资源下界: {result.bottleneck.theoretical_makespan:.1f}h | "
                  f"DAG下界: {result.bottleneck.dag_lower_bound:.1f}h | "
                  f"实际: {result.bottleneck.actual_makespan:.1f}h | "
                  f"效率: {result.bottleneck.efficiency:.1%}")
            print(f"   首要瓶颈: {result.bottleneck.primary_bottleneck}")
            for ta in result.bottleneck.trades[:3]:
                print(f"     {ta.trade}: 利用率{ta.utilization:.1%} [{ta.bottleneck_level}]")

        # ---- V6: 持证推荐 ----
        if args.cert_recommend and result.bottleneck:
            from engine_plan.cert_recommend import recommend_certs
            print(f"\n--- 持证推荐 ---")
            cert_report = recommend_certs(
                result, projects, workers, trade_index,
                result.bottleneck, ga_config, calendar,
            )
            print(f"  {cert_report.summary}")

        # ---- 允许同一人员池加班 ----
        if args.force_schedule and mode == "min_time":
            from engine_plan.force_scheduler import (
                force_schedule_to_deadline, force_schedule_shortest
            )
            print(f"\n--- 允许加班 (单人最长12h/天) ---")
            if args.force_deadline:
                fs_result = force_schedule_to_deadline(
                    projects, workers, trade_index,
                    target_hours=args.force_deadline,
                    ga_config=ga_config,
                )
                status = "达成" if fs_result.deadline_achievable else "未达成"
                print(f"  目标{args.force_deadline:.0f}h → {status}")
            else:
                fs_result = force_schedule_shortest(
                    projects, workers, trade_index,
                    ga_config=ga_config,
                )
            print(f"  加班候选最短工期: {fs_result.makespan_h:.1f}h")

    # ---- 输出 ----
    if result:
        write_excel(result, args.output, calendar, projects)
        print(f"\nExcel: {args.output}")
        if args.json:
            write_gantt_json(result, args.json, calendar)
            print(f"JSON: {args.json}")

    # ---- 约束校验 ----
    if args.validate and result:
        validate_schedule(result, projects, workers, calendar)


def validate_schedule(result, projects, workers, calendar=None):
    """自动约束校验"""
    print(f"\n--- 约束校验 ---")
    errors = []

    for key, s in result.step_schedules.items():
        if s.start >= s.end:
            errors.append(f"{key}: start({s.start}) >= end({s.end})")

    for proj in projects:
        for s1 in proj.steps:
            for s2 in proj.steps:
                if s2.end_node == s1.start_node and s2.end_node != s1.end_node:
                    key1 = (proj.id, s1.end_node)
                    key2 = (proj.id, s2.end_node)
                    if key1 in result.step_schedules and key2 in result.step_schedules:
                        if result.step_schedules[key1].start < result.step_schedules[key2].end - 0.01:
                            errors.append(f"DAG违反: {proj.id} {s2.end_node}→{s1.end_node}")

    if calendar:
        for key, s in result.step_schedules.items():
            if not s.is_overtime:
                if not calendar.is_working_time(s.start):
                    errors.append(f"{key}: 开始时间 {s.start:.1f} 不在工作时段")

    if errors:
        print(f"  [FAIL] {len(errors)} 个约束违反:")
        for e in errors[:10]:
            print(f"     {e}")
        if len(errors) > 10:
            print(f"     ... 还有 {len(errors)-10} 个")
    else:
        print(f"  [OK] 所有约束检查通过")


if __name__ == "__main__":
    main()
