"""
调度引擎 V6 — 运行调度 + 打开 Jordium 交互式甘特图

用法:
  python 调度引擎V6/run.py                             # 用默认测试数据 (完整模式, 约11分钟)
  python 调度引擎V6/run.py --quick                     # 快速模式 (约1分钟, 结果略差)
  python 调度引擎V6/run.py 项目数据.xlsx 人员数据.xlsx   # 用指定数据
  python 调度引擎V6/run.py --no-schedule                # 只打开甘特图(已有JSON)
  python 调度引擎V6/run.py --serve                      # 启动HTTP服务器(推荐)
"""
import sys
import os
# 自动把上级目录加入 sys.path，确保 from 调度引擎V6.xxx 能找到
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 关掉循环依赖打破的警告提示，保持控制台清爽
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


def run_schedule(proj_file, worker_file, event_id, output_json):
    """Run the V6 scheduler with working calendar and parallel decoder"""
    from 调度引擎V6.reader import read_excel, read_workers, build_worker_trade_index
    from 调度引擎V6.orchestrator import two_level_schedule
    from 调度引擎V6.ga import GAConfig
    from 调度引擎V6.cache import InspectorCache
    from 调度引擎V6.dag import build_global_dag, detect_cycle
    from 调度引擎V6.working_calendar import WorkingCalendar
    from 调度引擎V6.writer import write_gantt_json

    print(f"\n{'='*60}")
    print("调度引擎 V6: 工作日历 + 全局并行解码 → Jordium 甘特图")
    print(f"{'='*60}")

    # 工作时段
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
    calendar = WorkingCalendar(default_config, base_date="2026-06-19")
    logger.info(f"工作日历: 周一至周五 08:00-12:00, 14:00-18:00 (overtime_threshold=4h)")

    logger.info("读取数据...")
    logger.info(f"项目: {proj_file}")
    projects = read_excel(str(proj_file))
    total_steps = sum(len(p.steps) for p in projects)
    logger.info(f"{len(projects)} 个项目, {total_steps} 道工序")

    adj = build_global_dag(projects)
    has_cycle, path = detect_cycle(adj)
    if has_cycle:
        logger.warning("检测到循环依赖!")
    else:
        logger.info("依赖图无环")

    logger.info(f"人员: {worker_file}")
    workers = read_workers(str(worker_file))
    trade_index = build_worker_trade_index(workers)
    logger.info(f"{len(workers)} 人, {len(trade_index)} 个工种")
    multi = sum(1 for w in workers if len(w.trades) > 1)
    logger.info(f"多工种: {multi} 人")

    logger.info("运行 V6 GA 调度 (parallel_sgs + heapq + 世代编号)...")
    quick_mode = "--quick" in sys.argv
    if quick_mode:
        config = GAConfig(pop_size=20, max_gens=20, seed=42, early_stop_gens=10)
        logger.info("  [快速模式] pop=20, gens=20 (约1分钟)")
    else:
        config = GAConfig(pop_size=80, max_gens=100, seed=42)
        logger.info("  [完整模式] pop=80, gens=100 (约11分钟)")
    cache = InspectorCache(cache_dir=str(BASE / ".调度缓存"))

    result = two_level_schedule(
        projects, workers, trade_index,
        mode="min_time",
        ga_config=config,
        cache=cache,
        event_id=event_id,
        seed_ratio=0.3,
        calendar=calendar,
        do_bottleneck=True,
    )

    if not result:
        logger.error("调度失败!")
        return None

    logger.info("调度完成:")
    logger.info(f"  总工期: {result.makespan:.1f}h ({result.makespan/8:.1f} 工作天)")
    logger.info(f"  自然天数: {result.total_calendar_days:.1f}天")
    logger.info(f"  工序数: {len(result.step_schedules)}")
    if result.calendar_makespan_end:
        logger.info(f"  结束: {result.calendar_makespan_end}")

    zone_pen = 0
    zone_cnt = 0
    overtime_n = 0
    for s in result.step_schedules.values():
        if s.zone_penalties:
            zone_cnt += len(s.zone_penalties)
            zone_pen += sum(p for _, _, p in s.zone_penalties)
        if s.is_overtime:
            overtime_n += 1
    if zone_cnt > 0:
        logger.info(f"  作业区不熟悉: {zone_cnt}次, 惩罚: {zone_pen:.1f}")
    if overtime_n > 0:
        logger.info(f"  不可拆分工序(≤4h)自动加班: {overtime_n}道")
    logger.info(f"  并行度: {total_steps/result.makespan*8:.1f} 工序/天")

    if result.bottleneck:
        br = result.bottleneck
        logger.info(f"  瓶颈: {br.primary_bottleneck}, 效率: {br.efficiency:.1%}")

    # 工种利用率
    if result.trade_utilization:
        logger.info("  工种利用率:")
        for trade, util in sorted(result.trade_utilization.items(), key=lambda x: x[1], reverse=True):
            bar = "█" * min(20, int(util * 20))
            logger.info(f"    {trade}: {bar} {util:.1%}")

    logger.info("生成甘特图数据...")
    output_json = Path(output_json)
    write_gantt_json(result, str(output_json), calendar)
    logger.info(f"JSON已输出: {output_json}")
    return output_json


def open_gantt(json_path):
    """Copy JSON next to gantt.html and open browser"""
    gantt_dir = Path(__file__).parent
    gantt_html = gantt_dir / "gantt_jordium.html"

    # Copy JSON to gantt directory (skip if already there)
    dest_json1 = gantt_dir / "甘特图数据_V6.json"
    if Path(json_path).resolve() != dest_json1.resolve():
        shutil.copy(json_path, dest_json1)
        logger.info(f"甘特图数据复制到: {dest_json1}")
    else:
        logger.info(f"甘特图数据已在目标位置: {dest_json1}")

    print("  推荐使用 HTTP 服务器查看甘特图:")
    print("    python 调度引擎V6/serve.py")
    print("    然后访问: http://localhost:8765/gantt_jordium.html")

    # Also try to open directly
    try:
        url = gantt_html.as_uri()
        logger.info(f"尝试直接打开浏览器: {url}")
        webbrowser.open(url)
    except Exception:
        pass


if __name__ == "__main__":
    if "--serve" in sys.argv:
        # Start HTTP server
        import subprocess
        serve_py = Path(__file__).parent / "serve.py"
        logger.info("启动 HTTP 服务器...")
        logger.info("访问: http://localhost:8765/gantt_jordium.html")
        subprocess.run([sys.executable, str(serve_py)])
    elif "--no-schedule" in sys.argv:
        # Try multiple JSON paths
        v5_dir = Path(__file__).parent
        json_paths = [
            v5_dir / "甘特图数据_V6.json",
            v5_dir / "甘特图数据_V6.json",
            BASE / "甘特图数据_V6.json",
            BASE / "甘特图数据_V6.json",
            BASE / "甘特图数据.json",
        ]
        found = None
        for p in json_paths:
            if p.exists():
                found = p
                break
        if found:
            open_gantt(found)
        else:
            logger.warning("找不到甘特图数据文件，请先运行调度生成数据")
            logger.warning(f"已尝试路径: {[str(p) for p in json_paths]}")
    else:
        # Default test data
        v5_dir = Path(__file__).parent
        proj_file = v5_dir / "测试数据_项目_v2.xlsx"
        worker_file = v5_dir / "测试数据_人员.xlsx"

        # 解析命令行参数 (跳过 --quick 等标志)
        file_args = [a for a in sys.argv[1:] if not a.startswith("-")]
        if len(file_args) >= 1:
            proj_file = Path(file_args[0])
        if len(file_args) >= 2:
            worker_file = Path(file_args[1])

        if not proj_file.exists():
            logger.error(f"错误: 找不到项目文件 {proj_file}")
            sys.exit(1)
        if not worker_file.exists():
            logger.error(f"错误: 找不到人员文件 {worker_file}")
            sys.exit(1)

        event_id = f"v5_{proj_file.stem}"
        output_json = v5_dir / "甘特图数据_V6.json"

        result = run_schedule(proj_file, worker_file, event_id, output_json)
        if result:
            print(f"\n{'='*60}")
            print("V6 调度完成!")
            print(f"{'='*60}")
            open_gantt(result)
