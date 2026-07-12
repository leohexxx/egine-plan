"""
调度引擎 V6 -- 运行调度 + 打开 Jordium 交互式甘特图

用法:
  python 调度引擎V6/run.py                        # 全量模式 (所有人员)
  python 调度引擎V6/run.py --lean                  # 智能精简人员模式
  python 调度引擎V6/run.py --quick                 # 快速模式
  python 调度引擎V6/run.py 项目.xlsx 人员.xlsx      # 指定数据
  python 调度引擎V6/run.py --no-schedule            # 只看甘特图
  python 调度引擎V6/run.py --serve                  # HTTP服务器
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import warnings
warnings.filterwarnings('ignore', message='Deadlock broken')
import json
import shutil
import webbrowser
from pathlib import Path
from 调度引擎V6.log_utils import get_logger

logger = get_logger(__name__)
BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE))


def _compute_staffing_recommendation(projects, trade_index, makespan):
    """根据 makespan 计算每种工种的最小人力需求, 并从人员池中贪心选人"""
    from 调度引擎V6.decoder import _build_trade_code_map, _normalize_trade, reset_trade_cache
    code_map = _build_trade_code_map(trade_index)
    reset_trade_cache()

    trade_demand = {}
    for p in projects:
        for s in p.steps:
            for wa in s.workers:
                norm = _normalize_trade(wa.trade, code_map, trade_index)
                trade_demand[norm] = trade_demand.get(norm, 0) + s.duration * wa.count

    # 2. 算每种工种最少需要多少人
    #    = max(总工时/工期, 最大瞬时需求, 至少1人)
    trade_need = {}
    for trade, demand in trade_demand.items():
        hour_need = max(1, int(demand / makespan) + (1 if demand % makespan > 0 else 0))
        # 找该工种在任意单道工序中的最大需求人数 (瞬时峰值)
        peak = 1
        for p in projects:
            for s in p.steps:
                for wa in s.workers:
                    norm = _normalize_trade(wa.trade, code_map, trade_index)
                    if norm == trade:
                        peak = max(peak, wa.count)
        trade_need[trade] = min(max(hour_need, peak), len(trade_index.get(trade, [])))

    # 构建人员列表（去重）
    all_workers = []
    seen = set()
    for wlist in trade_index.values():
        for w in wlist:
            if w.name not in seen:
                seen.add(w.name)
                all_workers.append(w)

    # 3. 选择人员: 确保总人数至少能覆盖最宽工序的瞬时需求
    #    最小人数 = max(各工种需求之和 / 人均工种数, 最大单工序人数需求)
    total_trade_slots = sum(trade_need.values())
    avg_trades = max(1, sum(len(w.trades) for w in all_workers) / max(1, len(all_workers)))
    min_people = max(
        total_trade_slots,  # 极端情况每人只干1个工种
        int(total_trade_slots / avg_trades) + 2,  # 正常情况每人能覆盖多个工种
    )
    min_people = min(min_people, len(all_workers))  # 不能超过现有人数

    all_workers.sort(key=lambda w: (len(w.trades), w.total_jobs), reverse=True)
    remaining = dict(trade_need)
    selected = []
    for w in all_workers:
        useful = any(remaining.get(t, 0) > 0 for t in w.trades)
        if useful:
            selected.append(w)
            for t in w.trades:
                if remaining.get(t, 0) > 0:
                    remaining[t] -= 1

    # 补充到最小人数
    if len(selected) < min_people:
        for w in all_workers:
            if w not in selected:
                selected.append(w)
                if len(selected) >= min_people:
                    break

    return trade_need, trade_demand, selected


def run_schedule(proj_file, worker_file, event_id, output_json, use_lean=False):
    """运行调度引擎"""
    from 调度引擎V6.reader import read_excel, read_workers, build_worker_trade_index
    from 调度引擎V6.orchestrator import two_level_schedule
    from 调度引擎V6.ga import GAConfig
    from 调度引擎V6.cache import InspectorCache
    from 调度引擎V6.dag import build_global_dag, detect_cycle
    from 调度引擎V6.working_calendar import WorkingCalendar
    from 调度引擎V6.writer import write_gantt_json

    print(f"\n{'='*60}")
    print("调度引擎 V6: 工作日历 + 全局并行解码")
    if use_lean:
        print("  模式: 智能精简人员 (--lean)")
    print(f"{'='*60}")

    cal_config = {"default":{"Monday":[["08:00","12:00"],["14:00","18:00"]],"Tuesday":[["08:00","12:00"],["14:00","18:00"]],"Wednesday":[["08:00","12:00"],["14:00","18:00"]],"Thursday":[["08:00","12:00"],["14:00","18:00"]],"Friday":[["08:00","12:00"],["14:00","18:00"]],"Saturday":[],"Sunday":[]},"overtime_threshold":4,"overrides":{}}
    calendar = WorkingCalendar(cal_config, base_date="2026-06-19")

    logger.info("读取数据...")
    projects = read_excel(str(proj_file))
    total_steps = sum(len(p.steps) for p in projects)
    logger.info(f"{len(projects)} 个项目, {total_steps} 道工序")

    adj = build_global_dag(projects)
    has_cycle, _ = detect_cycle(adj)
    if has_cycle:
        logger.warning("检测到循环依赖!")

    all_workers = read_workers(str(worker_file))

    if use_lean:
        trade_index_full = build_worker_trade_index(all_workers)
        config_pre = GAConfig(pop_size=20, max_gens=15, seed=42, early_stop_gens=8)
        cache_pre = InspectorCache(cache_dir=str(BASE / ".调度缓存"))
        logger.info("[预跑] 快速评估人员需求...")
        result_pre = two_level_schedule(
            projects, all_workers, trade_index_full,
            mode="min_time", ga_config=config_pre, cache=cache_pre,
            event_id=event_id + "_pre", seed_ratio=0.3,
            calendar=calendar, do_bottleneck=False)
        if result_pre:
            trade_need, trade_demand, selected = _compute_staffing_recommendation(
                projects, trade_index_full, result_pre.makespan)
            print()
            print(f"  +------------------------------------------+")
            print(f"  |  人员需求分析 (工期~{result_pre.makespan:.0f}h)              |")
            print(f"  +------------------------------------------+")
            for trade in sorted(trade_need.keys()):
                have = len(trade_index_full.get(trade, []))
                need = trade_need[trade]
                print(f"  |  {trade}: 需{need}人/现有{have}人  需求{trade_demand.get(trade,0):.0f}h  |")
            print(f"  |  全量{len(all_workers)}人 -> 精简后{len(selected)}人          |")
            print(f"  +------------------------------------------+")
            print()
            workers = selected
            logger.info(f"[精简] 选中{len(selected)}人")
        else:
            workers = all_workers
    else:
        workers = all_workers
        logger.info(f"[全量] 使用全部{len(workers)}人")

    trade_index = build_worker_trade_index(workers)
    logger.info(f"人员: {len(workers)} 人, {len(trade_index)} 工种")

    quick_mode = "--quick" in sys.argv
    config = GAConfig(pop_size=20, max_gens=20, seed=42, early_stop_gens=10) if quick_mode \
        else GAConfig(pop_size=80, max_gens=100, seed=42)
    logger.info(f"  [{'快速' if quick_mode else '完整'}模式] pop={config.pop_size}, gens={config.max_gens}")
    cache = InspectorCache(cache_dir=str(BASE / ".调度缓存"))

    result = two_level_schedule(
        projects, workers, trade_index,
        mode="min_time", ga_config=config, cache=cache,
        event_id=event_id, seed_ratio=0.3, calendar=calendar, do_bottleneck=True)

    if not result:
        logger.error("调度失败!")
        return None

    total_work = sum(s.step_duration * sum(s.workers_used.values())
                     for s in result.step_schedules.values())

    print(f"\n  === 调度结果 ===")
    print(f"  makespan: {result.makespan:.1f}h ({result.makespan/8:.1f}天)")
    print(f"  自然天数: {result.total_calendar_days:.1f}天")
    print(f"  工序数: {len(result.step_schedules)}/{total_steps}")
    print(f"  投入人员: {len(workers)}人")
    print(f"  利用率: {total_work/(result.makespan*len(workers))*100:.1f}%")
    print(f"  日历结束: {result.calendar_makespan_end}")

    if result.bottleneck:
        print(f"  瓶颈工种: {result.bottleneck.primary_bottleneck}")

    if result.trade_utilization:
        print(f"  工种利用率:")
        for trade, util in sorted(result.trade_utilization.items(), key=lambda x: x[1], reverse=True):
            print(f"    {trade}: {'#' * min(20, int(util*20))} {util:.1%}")

    output_json = Path(output_json)
    write_gantt_json(result, str(output_json), calendar)

    if not use_lean and len(all_workers) > 8:
        trade_need, trade_demand, selected = _compute_staffing_recommendation(
            projects, build_worker_trade_index(all_workers), result.makespan)
        print(f"\n  +------------------------------------------+")
        print(f"  |  \033[1m人员优化建议\033[0m                              |")
        print(f"  |  当前{len(all_workers)}人 -> 只需{len(selected)}人               |")
        print(f"  |  用 --lean 参数重跑可提升利用率至            |")
        print(f"  |  ~{total_work/(result.makespan*max(1,len(selected)))*100:.0f}%                              |")
        print(f"  +------------------------------------------+")

    return output_json


def open_gantt(json_path):
    gantt_dir = Path(__file__).parent
    gantt_html = gantt_dir / "gantt_jordium.html"
    dest_json = gantt_dir / "甘特图数据_V6.json"
    if Path(json_path).resolve() != dest_json.resolve():
        shutil.copy(json_path, dest_json)
    print("  推荐 HTTP 服务器查看甘特图: python 调度引擎V6/serve.py")
    print("  然后访问: http://localhost:8765/gantt_jordium.html")
    try:
        webbrowser.open(gantt_html.as_uri())
    except Exception:
        pass


if __name__ == "__main__":
    if "--serve" in sys.argv:
        import subprocess
        subprocess.run([sys.executable, str(Path(__file__).parent / "serve.py")])
    elif "--no-schedule" in sys.argv:
        v5_dir = Path(__file__).parent
        for p in [v5_dir / "甘特图数据_V6.json", BASE / "甘特图数据_V6.json"]:
            if p.exists():
                open_gantt(p)
                break
        else:
            logger.warning("找不到甘特图数据文件")
    else:
        v5_dir = Path(__file__).parent
        proj_file = v5_dir / "测试数据_项目_v2.xlsx"
        worker_file = v5_dir / "测试数据_人员.xlsx"
        file_args = [a for a in sys.argv[1:] if not a.startswith("-")]
        if len(file_args) >= 1:
            proj_file = Path(file_args[0])
        if len(file_args) >= 2:
            worker_file = Path(file_args[1])
        if not proj_file.exists():
            logger.error(f"找不到项目文件 {proj_file}")
            sys.exit(1)
        if not worker_file.exists():
            logger.error(f"找不到人员文件 {worker_file}")
            sys.exit(1)

        use_lean = "--lean" in sys.argv
        event_id = f"v6_{proj_file.stem}"
        output_json = v5_dir / "甘特图数据_V6.json"
        result = run_schedule(proj_file, worker_file, event_id, output_json, use_lean=use_lean)
        if result:
            print(f"\n{'='*60}")
            print("V6 调度完成!")
            print(f"{'='*60}")
            open_gantt(result)
