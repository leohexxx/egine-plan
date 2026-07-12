"""
交互式菜单 V5

提供终端菜单驱动的调度引擎界面。
数据只读一次，两个逻辑结果保留在内存中，自由切换。

用法:
  python -m 调度引擎V6 项目.xlsx --workers 人员.xlsx
  (无 -m 参数时自动进入交互模式)
"""
import sys
import os
from pathlib import Path

# 自动将父目录加入 sys.path
_script_dir = os.path.dirname(os.path.abspath(__file__))
_parent_dir = os.path.dirname(_script_dir)
if _parent_dir not in sys.path:
    sys.path.insert(0, _parent_dir)
from typing import Optional

from 调度引擎V6.reader import read_excel, read_workers, build_worker_trade_index
from 调度引擎V6.ga import GAConfig
from 调度引擎V6.working_calendar import WorkingCalendar
from 调度引擎V6.models import ScheduleResult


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


class InteractiveSession:
    """交互式会话管理"""

    def __init__(self, proj_file: str, worker_file: str,
                 ga_config: GAConfig = None, base_date: str = "2026-06-19"):
        # V6: 交互模式默认用较小GA，快速出结果后可加大参数重跑
        self.ga_config = ga_config or GAConfig(pop_size=20, max_gens=20)
        self.calendar = WorkingCalendar(DEFAULT_CALENDAR_CONFIG, base_date=base_date)

        # 数据（只读一次）
        print("\n读取数据...")
        self.projects = read_excel(proj_file)
        total_steps = sum(len(p.steps) for p in self.projects)
        print(f"  项目: {len(self.projects)} 个, {total_steps} 道工序")

        self.workers = read_workers(worker_file)
        self.trade_index = build_worker_trade_index(self.workers)
        multi = sum(1 for w in self.workers if len(w.trades) > 1)
        print(f"  人员: {len(self.workers)} 人, {len(self.trade_index)} 个工种 ({multi} 人多工种)")

        # 结果缓存
        self.min_time_result: Optional[ScheduleResult] = None
        self.min_people_result = None  # MinPeopleResult
        self.min_people_deadline: Optional[float] = None

        # 输出目录
        self.output_dir = Path(proj_file).parent / "测试文件夹"
        self.output_dir.mkdir(exist_ok=True)

    def run(self):
        """主循环"""
        while True:
            self._print_main_menu()
            choice = input("> ").strip()

            if choice == "1":
                self._run_min_time()
            elif choice == "2":
                self._run_min_people()
            elif choice == "0":
                print("退出")
                break
            else:
                print("无效选择")

    # ================================================================
    # 主菜单
    # ================================================================

    def _print_main_menu(self):
        status1 = "已有结果" if self.min_time_result else "未运行"
        status2 = "已有结果" if self.min_people_result else "未运行"
        print(f"\n{'='*50}")
        print(f"调度引擎 V6")
        print(f"  数据: {len(self.projects)}项目 / {len(self.workers)}人")
        print(f"")
        print(f"  [1] 逻辑一: min_time  — 定人员，求最短工期 ({status1})")
        print(f"  [2] 逻辑二: min_people — 定工期，求最少各工种人数 ({status2})")
        print(f"  [0] 退出")
        print(f"{'='*50}")

    # ================================================================
    # 逻辑一
    # ================================================================

    def _run_min_time(self):
        """运行或显示逻辑一"""
        if self.min_time_result is None:
            print("\n运行 min_time 排程中...")
            from 调度引擎V6.orchestrator import _run_min_time
            self.min_time_result = _run_min_time(
                self.projects, self.workers, self.trade_index,
                ga_config=self.ga_config,
                cache=None, event_id=None, seed_ratio=0.3,
                calendar=self.calendar, do_bottleneck=True,
                resource_limits=None,
            )

        self._min_time_menu()

    def _min_time_menu(self):
        while True:
            r = self.min_time_result
            bottleneck = r.bottleneck if r else None
            bt = bottleneck.primary_bottleneck if bottleneck else "N/A"

            # 显示利用率（≤100%）
            util_str = ""
            if r and r.trade_utilization:
                top = sorted(r.trade_utilization.items(), key=lambda x: x[1], reverse=True)[:3]
                util_str = ", ".join(f"{t}:{u:.0%}" for t, u in top)

            print(f"\n{'─'*50}")
            print(f"逻辑一: min_time")
            print(f"  工期: {r.makespan:.1f}h ({r.makespan/8:.1f}工作天)")
            print(f"  瓶颈: {bt} | 利用率: {util_str}")
            print(f"")
            print(f"  [1] 查看详细瓶颈分析")
            print(f"  [2] 持证推荐 (补哪些证可缩工期)")
            print(f"  [3] 模拟补证后重排")
            print(f"  [4] 强行调整工期 (三班倒)")
            print(f"  [5] 输出结果到 Excel/JSON")
            print(f"  [6] → 切换到逻辑二")
            print(f"  [0] 返回主菜单")
            print(f"{'─'*50}")

            choice = input("> ").strip()

            if choice == "1":
                self._show_bottleneck()
            elif choice == "2":
                self._show_cert_recommend()
            elif choice == "3":
                self._simulate_cert_fix()
            elif choice == "4":
                self._force_schedule()
            elif choice == "5":
                self._output_results("min_time")
            elif choice == "6":
                self._run_min_people()
                return  # 切到逻辑二
            elif choice == "0":
                return
            else:
                print("无效选择")

    def _show_bottleneck(self):
        r = self.min_time_result
        if not r or not r.bottleneck:
            print("无瓶颈数据")
            return
        br = r.bottleneck
        print(f"\n--- 详细瓶颈分析 ---")
        print(f"  理论最优: {br.theoretical_makespan:.1f}h | 实际: {br.actual_makespan:.1f}h")
        print(f"  效率: {br.efficiency:.1%} | 首要瓶颈: {br.primary_bottleneck}")
        print(f"\n  工种详情:")
        for ta in br.trades[:10]:
            util = r.trade_utilization.get(ta.trade, ta.utilization)
            print(f"    {ta.trade}: 需求{ta.total_hours:.0f}人时, "
                  f"{ta.worker_count}人, 可用{ta.available_hours:.0f}人时, "
                  f"利用率{util:.1%} [{ta.bottleneck_level}]")
            if ta.recommendation and ta.recommendation != "—":
                print(f"      → {ta.recommendation}")

    def _show_cert_recommend(self):
        r = self.min_time_result
        if not r or not r.bottleneck:
            print("请先运行 min_time")
            return

        from 调度引擎V6.cert_recommend import recommend_certs
        print("\n分析持证推荐...")
        report = recommend_certs(
            r, self.projects, self.workers, self.trade_index,
            r.bottleneck, self.ga_config, self.calendar,
        )
        print(f"\n{report.summary}")

        self._cert_report = report  # 缓存给模拟补证用

    def _simulate_cert_fix(self):
        r = self.min_time_result
        if not r:
            print("请先运行 min_time")
            return

        have_report = hasattr(self, '_cert_report') and self._cert_report
        if have_report and self._cert_report.recommendations:
            print(f"\n当前持证推荐:")
            for rec in self._cert_report.recommendations:
                if rec.shortage > 0:
                    print(f"  {rec.trade}: 补 {rec.shortage} 个证")

        print(f"\n输入补证方案 (格式: 工种:人数 空格分隔, 如 DG:3 QZ:2)")
        print(f"直接回车返回")
        cert_input = input("> ").strip()
        if not cert_input:
            return

        # 解析输入
        cert_additions = {}
        for part in cert_input.split():
            if ":" in part:
                trade, count = part.split(":", 1)
                try:
                    cert_additions[trade.strip()] = int(count.strip())
                except ValueError:
                    pass

        if not cert_additions:
            print("无效输入")
            return

        print(f"\n补证: {cert_additions}")
        print("重排中...")

        from 调度引擎V6.cert_recommend import (
            _simulate_cert_fix as do_simulate, _get_trade_holders,
        )
        import copy
        from 调度引擎V6.reader import build_worker_trade_index
        from 调度引擎V6.orchestrator import _run_min_time
        from 调度引擎V6.bottleneck import BottleneckAnalyzer

        sim_workers = copy.deepcopy(self.workers)
        for trade, count in cert_additions.items():
            holders = _get_trade_holders(trade, sim_workers)
            non_holders = [w for w in sim_workers if w.name not in holders]
            for w in non_holders[:count]:
                w.trades.add(trade)

        sim_ti = build_worker_trade_index(sim_workers)
        light_config = GAConfig(
            pop_size=min(20, self.ga_config.pop_size),
            max_gens=min(10, self.ga_config.max_gens),
        )

        sim_result = _run_min_time(
            self.projects, sim_workers, sim_ti,
            ga_config=light_config, cache=None, event_id=None,
            seed_ratio=0.3, calendar=self.calendar,
            do_bottleneck=True, resource_limits=None,
        )

        if sim_result:
            old_m = r.makespan
            new_m = sim_result.makespan
            reduction = old_m - new_m
            pct = reduction / old_m * 100 if old_m > 0 else 0
            print(f"\n补证后工期: {new_m:.1f}h → 缩短 {reduction:.1f}h (-{pct:.1f}%)")
            if sim_result.bottleneck:
                print(f"新瓶颈: {sim_result.bottleneck.primary_bottleneck}")

    def _force_schedule(self):
        print(f"\n强行调整工期 — 三班倒模式 (08-12/14-18/20-24, 12h/天, 不休)")
        print(f"输入目标工期(h), 直接回车求最短:")

        target_input = input("> ").strip()
        target = float(target_input) if target_input else None

        from 调度引擎V6.force_scheduler import (
            force_schedule_to_deadline, force_schedule_shortest
        )

        if target:
            result = force_schedule_to_deadline(
                self.projects, self.workers, self.trade_index,
                target_hours=target,
                ga_config=self.ga_config,
                verbose=True,
            )
        else:
            result = force_schedule_shortest(
                self.projects, self.workers, self.trade_index,
                ga_config=self.ga_config,
                verbose=True,
            )

        if result.schedule:
            self._force_result = result  # 缓存

    # ================================================================
    # 逻辑二
    # ================================================================

    def _run_min_people(self):
        """运行或显示逻辑二"""
        if self.min_people_result is None:
            print(f"\n请输入目标工期 (工作天):")
            days_input = input("> ").strip()
            try:
                target_days = float(days_input)
            except ValueError:
                print("无效输入")
                return
            target_hours = target_days * 8
            self.min_people_deadline = target_hours

            print(f"\nmin_people 求解中 (目标 {target_hours:.0f}h = {target_days:.1f}工作天)...")
            from 调度引擎V6.min_people_solver import solve_min_people
            self.min_people_result = solve_min_people(
                self.projects, self.trade_index,
                target_deadline=target_hours,
                ga_config=self.ga_config,
                calendar=self.calendar,
                verbose=False,
            )

        self._min_people_menu()

    def _min_people_menu(self):
        while True:
            mp = self.min_people_result
            deadline_days = mp.target_deadline / 8 if mp else 0

            print(f"\n{'─'*50}")
            print(f"逻辑二: min_people")
            print(f"  目标工期: {mp.target_deadline:.0f}h ({deadline_days:.1f}工作天)")
            print(f"  最少需要: {sum(mp.trade_worker_counts.values())} 人 "
                  f"(现有{mp.total_workers_available}人)")
            print(f"  实际工期: {mp.actual_makespan:.1f}h, "
                  f"迭代{mp.iterations}次, {'已收敛' if mp.converged else '未收敛'}")
            print(f"\n  各工种最少人数:")
            for trade, count in sorted(mp.trade_worker_counts.items(),
                                        key=lambda x: x[1], reverse=True):
                orig = mp.original_worker_counts.get(trade, 0)
                shortage = max(0, count - orig)
                virtual = max(0, count - orig) if shortage > 0 else 0
                vtag = f" [虚拟]{shortage}人" if virtual > 0 else ""
                stag = f" (现有{orig}, 缺{shortage})" if shortage > 0 else f" (现有{orig}, 够)"
                print(f"    {trade}: {count}人{vtag}{stag}")

            print(f"")
            print(f"  [A] 还差多少人 (按现有持证)")
            print(f"  [B] 持证全齐还差多少人 (假设{mp.total_workers_available}人全能)")
            print(f"  [C] 持证推荐 (补哪些证满足目标)")
            print(f"  [D] 输出结果到 Excel/JSON")
            print(f"  [E] → 切回逻辑一")
            print(f"  [0] 返回主菜单")
            print(f"{'─'*50}")

            choice = input("> ").strip().upper()

            if choice == "A":
                self._show_option_a()
            elif choice == "B":
                self._show_option_b()
            elif choice == "C":
                self._show_mp_cert_recommend()
            elif choice == "D":
                self._output_results("min_people")
            elif choice == "E":
                if self.min_time_result is None:
                    print("逻辑一尚未运行，请先运行")
                else:
                    self._min_time_menu()
                    return
            elif choice == "0":
                return
            else:
                print("无效选择")

    def _show_option_a(self):
        mp = self.min_people_result
        if not mp:
            return
        print(f"\n--- 选项A: 按现有持证 ---")
        total = 0
        for trade in sorted(mp.option_a_shortage.keys(),
                           key=lambda t: mp.option_a_shortage[t], reverse=True):
            s = mp.option_a_shortage[trade]
            need = mp.trade_worker_counts.get(trade, 0)
            have = mp.original_worker_counts.get(trade, 0)
            if s > 0:
                print(f"  {trade}: 缺 {s} 人 (需要{need}, 现有持证{have})")
                total += s
        if total == 0:
            print(f"  所有工种持证充足，无需加人")
        else:
            print(f"  共缺 {total} 人次 (可多人多证)")
        print(f"  现有人数: {mp.total_workers_available} 人")

    def _show_option_b(self):
        mp = self.min_people_result
        if not mp:
            return
        print(f"\n--- 选项B: 持证全齐 (假设{mp.total_workers_available}人全能) ---")
        total = 0
        for trade in sorted(mp.option_b_shortage.keys(),
                           key=lambda t: mp.option_b_shortage[t], reverse=True):
            s = mp.option_b_shortage[trade]
            need = mp.trade_worker_counts.get(trade, 0)
            if s > 0:
                print(f"  {trade}: 缺 {s} 人 (需要{need}, 上限{mp.total_workers_available})")
                total += s
        if total == 0:
            print(f"  假设全员持证，所有工种充足，无需加人")
            print(f"  只需让现有人员补齐相应证件即可")
        else:
            print(f"  即使全员持证也缺 {total} 人次，必须加人")

    def _show_mp_cert_recommend(self):
        mp = self.min_people_result
        if not mp:
            return

        from 调度引擎V6.cert_recommend import recommend_certs_for_min_people
        result = recommend_certs_for_min_people(
            mp.trade_worker_counts,
            mp.original_worker_counts,
            self.workers,
            self.trade_index,
        )

        if not result:
            print(f"\n所有工种持证充足，无需补证")
            return

        print(f"\n--- 持证推荐 (凑够目标所需人数) ---")
        for trade, info in result.items():
            print(f"  {trade}: 需要{info['needed']}人, 现有持证{info['existing']}人, 缺{info['shortage']}证")
            cands = ", ".join(c["name"] for c in info["candidates"][:5])
            if len(info["candidates"]) > 5:
                cands += f" 等{len(info['candidates'])}人"
            if info["candidates"]:
                print(f"    推荐: {cands}")

        print(f"\n补证后目标工期 {mp.target_deadline/8:.1f} 天可达成，无需加人")

    # ================================================================
    # 输出
    # ================================================================

    def _output_results(self, mode: str):
        from 调度引擎V6.writer import write_excel, write_gantt_json

        timestamp = __import__('datetime').datetime.now().strftime("%Y%m%d_%H%M%S")

        if mode == "min_time" and self.min_time_result:
            xlsx = self.output_dir / f"min_time_{timestamp}.xlsx"
            json_f = self.output_dir / f"min_time_{timestamp}.json"
            write_excel(self.min_time_result, str(xlsx), self.calendar, self.projects)
            write_gantt_json(self.min_time_result, str(json_f), self.calendar)
            print(f"\n输出完成: {xlsx}")
            print(f"         {json_f}")

        elif mode == "min_people" and self.min_people_result:
            mp = self.min_people_result
            if mp.schedule:
                # 附加 min_people 信息
                mp.schedule._min_people_info = {
                    "target_deadline": mp.target_deadline,
                    "trade_worker_counts": mp.trade_worker_counts,
                    "exceeded_trades": mp.exceeded_trades,
                    "recommendations": mp.recommendations,
                    "iterations": mp.iterations,
                    "converged": mp.converged,
                    "original_worker_counts": mp.original_worker_counts,
                    "option_a_shortage": mp.option_a_shortage,
                    "option_b_shortage": mp.option_b_shortage,
                    "total_shortage_a": mp.total_shortage_a,
                    "total_shortage_b": mp.total_shortage_b,
                }
                xlsx = self.output_dir / f"min_people_{timestamp}.xlsx"
                json_f = self.output_dir / f"min_people_{timestamp}.json"
                write_excel(mp.schedule, str(xlsx), self.calendar, self.projects)
                write_gantt_json(mp.schedule, str(json_f), self.calendar)
                print(f"\n输出完成: {xlsx}")
                print(f"         {json_f}")
            else:
                print("无排程数据可输出")
        else:
            print("请先运行对应逻辑")


def run_interactive(proj_file: str, worker_file: str,
                    ga_config: GAConfig = None,
                    base_date: str = "2026-06-19"):
    """启动交互式会话"""
    session = InteractiveSession(proj_file, worker_file, ga_config, base_date)
    session.run()
