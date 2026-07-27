"""
调度引擎 V5 — 运行调度 + 打开 Jordium 交互式甘特图

用法:
  python 调度引擎V5/run.py                             # 用默认测试数据
  python 调度引擎V5/run.py 项目数据.xlsx 人员数据.xlsx   # 用指定数据
  python 调度引擎V5/run.py --no-schedule                # 只打开甘特图(已有JSON)
  python 调度引擎V5/run.py --serve                      # 启动HTTP服务器(推荐)
"""
import sys
import os
import json
import shutil
import webbrowser
from pathlib import Path

BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE))


def run_schedule(proj_file, worker_file, event_id, output_json):
    """Run the V5 scheduler with working calendar and parallel decoder"""
    from 调度引擎V5.reader import read_excel, read_workers, build_worker_trade_index
    from 调度引擎V5.orchestrator import two_level_schedule
    from 调度引擎V5.ga import GAConfig
    from 调度引擎V5.cache import InspectorCache
    from 调度引擎V5.dag import build_global_dag, detect_cycle
    from 调度引擎V5.working_calendar import WorkingCalendar
    from 调度引擎V5.writer import write_gantt_json

    print(f"\n{'='*60}")
    print("调度引擎 V5: 工作日历 + 全局并行解码 → Jordium 甘特图")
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
    print(f"  工作日历: 周一至周五 08:00-12:00, 14:00-18:00 (overtime_threshold=4h)")

    print(f"\n[1/3] 读取数据...")
    print(f"  项目: {proj_file}")
    projects = read_excel(str(proj_file))
    total_steps = sum(len(p.steps) for p in projects)
    print(f"  {len(projects)} 个项目, {total_steps} 道工序")

    adj = build_global_dag(projects)
    has_cycle, path = detect_cycle(adj)
    if has_cycle:
        print(f"  [!] 警告: 检测到循环依赖!")
    else:
        print(f"  [OK] 依赖图无环")

    print(f"  人员: {worker_file}")
    workers = read_workers(str(worker_file))
    trade_index = build_worker_trade_index(workers)
    print(f"  {len(workers)} 人, {len(trade_index)} 个工种")
    multi = sum(1 for w in workers if len(w.trades) > 1)
    print(f"  多工种: {multi} 人")

    print(f"\n[2/3] 运行 V5 GA 调度 (parallel_sgs + heapq + 世代编号)...")
    config = GAConfig(pop_size=50, max_gens=50, seed=42)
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
        print("[FAIL] 调度失败!")
        return None

    print(f"\n  调度完成:")
    print(f"    总工期: {result.makespan:.1f}h ({result.makespan/8:.1f} 工作天)")
    print(f"    自然天数: {result.total_calendar_days:.1f}天")
    print(f"    工序数: {len(result.step_schedules)}")
    if result.calendar_makespan_end:
        print(f"    结束: {result.calendar_makespan_end}")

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
        print(f"    作业区不熟悉: {zone_cnt}次, 惩罚: {zone_pen:.1f}")
    if overtime_n > 0:
        print(f"    不可拆分工序(≤4h)自动加班: {overtime_n}道")
    print(f"    并行度: {total_steps/result.makespan*8:.1f} 工序/天")

    if result.bottleneck:
        br = result.bottleneck
        print(f"    瓶颈: {br.primary_bottleneck}, 效率: {br.efficiency:.1%}")

    # 工种利用率
    if result.trade_utilization:
        print(f"    工种利用率:")
        for trade, util in sorted(result.trade_utilization.items(), key=lambda x: x[1], reverse=True):
            bar = "█" * min(20, int(util * 20))
            print(f"      {trade}: {bar} {util:.1%}")

    print(f"\n[3/3] 生成甘特图数据...")
    output_json = Path(output_json)
    write_gantt_json(result, str(output_json), calendar)
    print(f"  JSON已输出: {output_json}")
    return output_json


def open_gantt(json_path):
    """Copy JSON next to gantt.html and open browser"""
    gantt_dir = Path(__file__).parent
    gantt_html = gantt_dir / "gantt_jordium.html"

    # Copy JSON to both locations for auto-load
    dest_json1 = gantt_dir / "甘特图数据_V5.json"
    dest_json2 = BASE / "甘特图数据_V5.json"
    shutil.copy(json_path, dest_json1)
    print(f"\n  甘特图数据复制到: {dest_json1}")

    # Try to start HTTP server or open directly
    print(f"\n  ╔══════════════════════════════════════════════════════╗")
    print(f"  ║  📊 推荐使用 HTTP 服务器查看甘特图:                 ║")
    print(f"  ║    python 调度引擎V5/serve.py                       ║")
    print(f"  ║    然后访问: http://localhost:8765/gantt_jordium.html║")
    print(f"  ╚══════════════════════════════════════════════════════╝")

    # Also try to open directly
    try:
        url = gantt_html.as_uri()
        print(f"  尝试直接打开浏览器: {url}")
        webbrowser.open(url)
    except Exception:
        pass


if __name__ == "__main__":
    if "--serve" in sys.argv:
        # Start HTTP server
        import subprocess
        serve_py = Path(__file__).parent / "serve.py"
        print(f"启动 HTTP 服务器...")
        print(f"访问: http://localhost:8765/gantt_jordium.html")
        subprocess.run([sys.executable, str(serve_py)])
    elif "--no-schedule" in sys.argv:
        # Try multiple JSON paths
        v5_dir = Path(__file__).parent
        json_paths = [
            v5_dir / "甘特图数据_V5.json",
            v5_dir / "甘特图数据_V4.json",
            BASE / "甘特图数据_V5.json",
            BASE / "甘特图数据_V4.json",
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
            print("找不到甘特图数据文件，请先运行调度生成数据")
            print("已尝试路径:", [str(p) for p in json_paths])
    else:
        # Default test data
        v5_dir = Path(__file__).parent
        proj_file = v5_dir / "测试数据_项目_v2.xlsx"
        worker_file = v5_dir / "测试数据_人员.xlsx"

        if len(sys.argv) >= 2:
            proj_file = Path(sys.argv[1])
        if len(sys.argv) >= 3:
            worker_file = Path(sys.argv[2])

        if not proj_file.exists():
            print(f"错误: 找不到项目文件 {proj_file}")
            sys.exit(1)
        if not worker_file.exists():
            print(f"错误: 找不到人员文件 {worker_file}")
            sys.exit(1)

        event_id = f"v5_{proj_file.stem}"
        output_json = v5_dir / "甘特图数据_V5.json"

        result = run_schedule(proj_file, worker_file, event_id, output_json)
        if result:
            print(f"\n{'='*60}")
            print("V5 调度完成!")
            print(f"{'='*60}")
            open_gantt(result)
