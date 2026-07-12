"""
交互式菜单 V7 — UX 优化版

🆕 V7 UX 改进:
  - 扁平化主菜单，关键指标首屏可见
  - GA 运行进度条
  - 日历日期作为首要时间显示
  - min_people 分级展示（摘要 → 详情按需展开）
  - 补证模拟前后 side-by-side 对比
  - 错误信息用户友好化

用法:
  python -m 调度引擎V6 项目.xlsx --workers 人员.xlsx
  (无 -m 参数时自动进入交互模式)
"""
import sys
import os
import time
from pathlib import Path
from datetime import datetime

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

# ── 终端宽度 ──────────────────────────────────────────────
W = 58

def _hline(char="─", width=None):
    return char * (width or W)

def _box_line(text, width=None):
    w = width or W
    return f"│ {text:<{w-4}} │"

_SEP  = _hline()
_SEP2 = _hline("═")


# ── 日期格式化 ────────────────────────────────────────────

def _fmt_duration(result):
    """格式化工期：优先使用 calendar_makespan_end，回退到工作小时"""
    if result is None:
        return "—"
    if result.calendar_makespan_end:
        return f"{result.calendar_makespan_end} (共 {result.total_calendar_days:.0f} 自然天 / {result.makespan/8:.1f} 工作天)"
    else:
        return f"{result.makespan:.1f}h ({result.makespan/8:.1f} 工作天)"


# ── 进度条 ────────────────────────────────────────────────

def _progress_bar(current, total, best_fit, elapsed, bar_width=30):
    """绘制进度条"""
    pct = current / total if total > 0 else 1.0
    filled = int(bar_width * pct)
    bar = "█" * filled + "░" * (bar_width - filled)
    eta = ""
    if pct > 0.01 and pct < 1.0:
        eta_sec = elapsed / pct - elapsed
        if eta_sec > 60:
            eta = f"  预计剩余: {eta_sec/60:.0f}分钟"
        else:
            eta = f"  预计剩余: {eta_sec:.0f}秒"
    fit_str = f"{best_fit:.1f}h" if best_fit < float('inf') else "—"
    return f"  [{bar}] {current}/{total}代 | 当前最优: {fit_str} | 耗时: {elapsed:.0f}s{eta}"


def _make_progress_callback():
    """创建进度回调（闭包捕获上次更新时间，避免刷屏）"""
    last_update = [0.0]  # mutable closure
    def callback(gen, max_gens, best_fit, elapsed):
        if elapsed - last_update[0] >= 0.8 or gen >= max_gens:  # 每0.8秒更新一次
            last_update[0] = elapsed
            # 清除上一行并打印新进度
            sys.stdout.write("\r" + " " * 100 + "\r")
            sys.stdout.write(_progress_bar(gen, max_gens, best_fit, elapsed))
            sys.stdout.flush()
    return callback


# ── 颜色标记 ──────────────────────────────────────────────

def _red(s):    return f"\033[91m{s}\033[0m"
def _green(s):  return f"\033[92m{s}\033[0m"
def _yellow(s): return f"\033[93m{s}\033[0m"
def _bold(s):   return f"\033[1m{s}\033[0m"

def _status_icon(level):
    if level == "严重": return _red("🔴")
    elif level == "紧张": return _yellow("🟡")
    else: return _green("🟢")


# ═══════════════════════════════════════════════════════════
# InteractiveSession
# ═══════════════════════════════════════════════════════════

class InteractiveSession:
    """交互式会话管理 — V7 UX 优化版"""

    def __init__(self, proj_file: str, worker_file: str,
                 ga_config: GAConfig = None, base_date: str = "2026-06-19"):
        # GA 配置（交互模式默认快排 → 可加大精确排）
        self.ga_config = ga_config or GAConfig(pop_size=20, max_gens=20)
        self.base_date = base_date
        self.calendar = WorkingCalendar(DEFAULT_CALENDAR_CONFIG, base_date=base_date)

        # 数据（只读一次）
        print(f"\n{_SEP2}")
        print(f"{_bold('  调度引擎 V7 — 数据加载')}")
        print(_SEP2)
        try:
            self.projects = read_excel(proj_file)
        except FileNotFoundError as e:
            print(f"\n  {_red('✗')} 找不到项目文件: {proj_file}")
            print(f"  请确认文件路径正确，或放入当前目录。")
            sys.exit(1)
        except ValueError as e:
            print(f"\n  {_red('✗')} 数据格式错误: {e}")
            print(f"  请检查 Excel 文件格式是否符合模板要求。")
            sys.exit(1)

        total_steps = sum(len(p.steps) for p in self.projects)
        proj_info = f"项目 {len(self.projects)} 个 / 工序 {total_steps} 道"

        try:
            self.workers = read_workers(worker_file)
            self.trade_index = build_worker_trade_index(self.workers)
            multi = sum(1 for w in self.workers if len(w.trades) > 1)
            worker_info = f"人员 {len(self.workers)} 人 / 工种 {len(self.trade_index)} 个 ({multi} 人持多证)"
        except FileNotFoundError:
            print(f"  {_yellow('⚠')} 人员文件未找到: {worker_file}，将自动生成虚拟人员")
            worker_info = "虚拟人员（自动生成）"
            self.workers = []
            self.trade_index = {}

        print(f"  {proj_info}")
        print(f"  {worker_info}")
        print(f"  基准日期: {self.base_date}  |  工作时段: 周一至五 08:00-12:00, 14:00-18:00")

        # ── 数据校验（前置到加载阶段） ──
        self._validate_data()

        # 结果缓存
        self.min_time_result: Optional[ScheduleResult] = None
        self.min_people_result = None
        self.min_people_deadline: Optional[float] = None
        self._cert_report = None
        self._last_sim_result = None  # 缓存最近模拟结果用于对比

        # 输出目录
        self.output_dir = Path(proj_file).parent / "测试文件夹"
        self.output_dir.mkdir(exist_ok=True)

    # ═══════════════════════════════════════════════════════
    # 数据校验
    # ═══════════════════════════════════════════════════════

    def _validate_data(self):
        """前置数据校验，在排程前发现问题"""
        issues = []
        # 检查每个项目是否有工序
        for p in self.projects:
            if not p.steps:
                issues.append(f"项目 {p.id} 无工序")
        # 检查工种投入
        for p in self.projects:
            if not p.job_inputs:
                issues.append(f"项目 {p.id} 缺少工种投入信息")

        if issues:
            print(f"\n  {_yellow('⚠ 数据提醒:')}")
            for iss in issues[:5]:
                print(f"    - {iss}")
            if len(issues) > 5:
                print(f"    ... 还有 {len(issues)-5} 条")
        else:
            print(f"  {_green('✓')} 数据校验通过")

    # ═══════════════════════════════════════════════════════
    # 主菜单（扁平化）
    # ═══════════════════════════════════════════════════════

    def run(self):
        """主循环 — 单层菜单"""
        self._print_welcome()
        while True:
            self._print_main_menu()
            choice = input("> ").strip().lower()

            if choice in ("1", "t"):
                self._cmd_min_time()
            elif choice in ("2", "p"):
                self._cmd_min_people()
            elif choice in ("3", "b"):
                self._cmd_bottleneck()
            elif choice in ("4", "c"):
                self._cmd_cert()
            elif choice in ("5", "o"):
                self._cmd_output()
            elif choice in ("6", "+"):
                self._cmd_increase_ga()
            elif choice in ("0", "q"):
                print(f"\n  感谢使用调度引擎 V7！")
                break
            else:
                print(f"  {_yellow('?')} 无效选项，请重新选择")

    def _print_welcome(self):
        pass  # 初始化时已显示

    def _print_main_menu(self):
        """扁平化主菜单 — 关键指标直接可见"""
        # ── 状态卡片 ──
        mt_status = self._make_status_card("排程分析 (min_time)", self.min_time_result)
        mp_status = self._make_people_status_card()

        print(f"\n{_SEP2}")
        print(f"{_bold('  调度引擎 V7 — 主菜单')}")
        print(f"{_SEP2}")
        print(f"  [1] {_bold('排程分析')} (min_time)  — 定人员，求最短工期")
        print(f"      {mt_status}")
        print(f"  [2] {_bold('人员规划')} (min_people) — 定工期，求最少人数")
        print(f"      {mp_status}")
        print(f"  [3] {_bold('瓶颈分析')}       — 查看瓶颈工种 & 优化建议")
        print(f"  [4] {_bold('持证推荐')}       — 模拟补证 & 方案对比")
        print(f"  [5] {_bold('输出结果')}       — 导出 Excel / 甘特图 JSON")
        print(f"  [6] {_bold('加大精度重排')}   — 用更大 GA 参数重新计算")
        print(f"  [0] 退出")
        print(f"{_SEP2}")

    def _make_status_card(self, label, result):
        """生成一行状态摘要"""
        if result is None:
            return _yellow("[未运行] — 按 [1] 开始")
        r = result
        end_str = _fmt_duration(r)
        bt = r.bottleneck.primary_bottleneck if r.bottleneck else "—"
        eff = r.bottleneck.efficiency if r.bottleneck else 1.0
        eff_str = f"效率 {eff:.0%}"
        eff_color = _green if eff >= 0.6 else _yellow
        return (f"{_green('✓')} {end_str}  |  "
                f"瓶颈: {bt}  |  {eff_color(eff_str)}")

    def _make_people_status_card(self):
        """min_people 状态摘要"""
        mp = self.min_people_result
        if mp is None:
            return _yellow("[未运行] — 按 [2] 开始")
        total_need = sum(mp.trade_worker_counts.values())
        have = mp.total_workers_available
        gap = max(0, total_need - have)
        gap_str = _red(f"缺 {gap} 人") if gap > 0 else _green("人员充足")
        conv = _green("✓ 已收敛") if mp.converged else _yellow("未收敛")
        return (f"{_green('✓')} 目标 {mp.target_deadline/8:.1f}天  "
                f"→ 需 {total_need} 人 (现有 {have}) | {gap_str}  |  {conv}")

    # ═══════════════════════════════════════════════════════
    # [1] min_time
    # ═══════════════════════════════════════════════════════

    def _cmd_min_time(self):
        """运行 min_time 排程分析"""
        if self.min_time_result is None:
            print(f"\n  {_bold('运行排程分析 (min_time)...')}")
            # 🆕 注入进度回调
            self.ga_config.progress_callback = _make_progress_callback()
            from 调度引擎V6.orchestrator import _run_min_time

            self.min_time_result = _run_min_time(
                self.projects, self.workers, self.trade_index,
                ga_config=self.ga_config,
                cache=None, event_id=None, seed_ratio=0.3,
                calendar=self.calendar, do_bottleneck=True,
                resource_limits=None,
            )
            self.ga_config.progress_callback = None
            sys.stdout.write("\n")  # 进度条后换行

        # 显示结果摘要
        self._show_min_time_summary()

    def _show_min_time_summary(self):
        r = self.min_time_result
        if not r:
            print(f"  {_red('✗')} 排程失败，请检查数据")
            return

        end_str = _fmt_duration(r)
        br = r.bottleneck
        eff = br.efficiency if br else 1.0

        print(f"\n  {_SEP}")
        print(f"  {_bold('📊 排程分析结果')}")
        print(f"  {_SEP}")
        print(f"  预计完成: {_bold(end_str)}")
        print(f"  总工序数: {len(r.step_schedules)} 道")
        print(f"  排程效率: {eff:.1%}")

        if br:
            print(f"  理论最优: {br.theoretical_makespan:.1f}h")
            print(f"  首要瓶颈: {_bold(br.primary_bottleneck)}")

        # 工种利用率 Top 3
        if r.trade_utilization:
            print(f"\n  工种利用率 (Top 3):")
            top3 = sorted(r.trade_utilization.items(), key=lambda x: x[1], reverse=True)[:3]
            for trade, util in top3:
                bar = "█" * min(20, int(util * 20))
                icon = _status_icon("紧张" if util > 0.8 else "正常")
                print(f"    {icon} {trade:12s} {bar} {util:.0%}")

        # 问题统计
        zone_p = sum(len(s.zone_penalties) for s in r.step_schedules.values())
        ot = sum(1 for s in r.step_schedules.values() if s.is_overtime)
        if zone_p > 0 or ot > 0:
            print(f"\n  {_yellow('⚠ 注意事项:')}")
            if zone_p > 0:
                print(f"    作业区不熟悉分配: {zone_p} 次")
            if ot > 0:
                print(f"    加班工序: {ot} 道")
        print(f"  {_SEP}")

    # ═══════════════════════════════════════════════════════
    # [2] min_people
    # ═══════════════════════════════════════════════════════

    def _cmd_min_people(self):
        """运行 min_people 人员规划"""
        if self.min_people_result is not None:
            # 已有结果，显示摘要
            self._show_min_people_summary()
            self._min_people_actions()
            return

        print(f"\n  {_bold('人员规划 (min_people) — 定工期求最少人数')}")
        print(f"  请输入目标工期：")
        # 如果已有 min_time 结果作为参考
        if self.min_time_result:
            mt_days = self.min_time_result.makespan / 8
            print(f"  (当前最优工期为 {mt_days:.1f} 工作天，建议目标 ≥ {mt_days:.0f} 天)")

        days_input = input("  目标工期 (工作天): ").strip()
        try:
            target_days = float(days_input)
        except ValueError:
            print(f"  {_yellow('?')} 请输入有效数字")
            return

        if target_days <= 0:
            print(f"  {_yellow('?')} 工期必须大于 0")
            return

        target_hours = target_days * 8
        self.min_people_deadline = target_hours

        print(f"\n  {_bold('求解中...')} (目标 {target_days:.1f} 工作天 = {target_hours:.0f}h)")
        # 🆕 注入进度回调
        self.ga_config.progress_callback = _make_progress_callback()
        from 调度引擎V6.min_people_solver import solve_min_people

        self.min_people_result = solve_min_people(
            self.projects, self.trade_index,
            target_deadline=target_hours,
            ga_config=self.ga_config,
            calendar=self.calendar,
            verbose=False,
        )
        self.ga_config.progress_callback = None
        sys.stdout.write("\n")

        self._show_min_people_summary()
        self._min_people_actions()

    def _show_min_people_summary(self):
        """min_people 摘要（分级展示：只显示 Top 瓶颈）"""
        mp = self.min_people_result
        if not mp:
            return

        deadline_days = mp.target_deadline / 8
        total_need = sum(mp.trade_worker_counts.values())
        have = mp.total_workers_available
        gap = max(0, total_need - have)

        print(f"\n  {_SEP}")
        print(f"  {_bold('👥 人员规划结果')}")
        print(f"  {_SEP}")

        # 核心指标
        conv_icon = _green("✓ 已收敛") if mp.converged else _yellow("⚠ 未收敛")
        gap_str = _red(f"缺口 {gap} 人") if gap > 0 else _green("人员充足")
        print(f"  目标工期: {deadline_days:.1f} 工作天 ({mp.target_deadline:.0f}h)")
        print(f"  最少需要: {_bold(total_need)} 人  |  现有: {have} 人  |  {gap_str}")
        print(f"  实际工期: {mp.actual_makespan:.1f}h  |  {conv_icon}")
        print(f"  求解迭代: {mp.iterations} 次")

        # 分级展示：只显示有缺口的工种（最多 5 个）
        shortages = sorted(
            [(t, c, mp.original_worker_counts.get(t, 0))
             for t, c in mp.trade_worker_counts.items()],
            key=lambda x: max(0, x[1] - x[2]), reverse=True
        )
        shortage_items = [(t, c, o) for t, c, o in shortages if c > o]
        enough_items = [(t, c, o) for t, c, o in shortages if c <= o]

        if shortage_items:
            print(f"\n  {_red('🔴 缺口工种:')}")
            for trade, need, orig in shortage_items[:5]:
                short = need - orig
                print(f"     {trade}: 需要 {need} 人, 现有 {orig} 人 → {_red(f'缺 {short} 人')}")
            if len(shortage_items) > 5:
                print(f"     ... 还有 {len(shortage_items)-5} 个工种有缺口")
                print(f"     (按 [V] 查看完整列表)")

        if enough_items:
            print(f"\n  {_green('🟢 充足工种:')}")
            names = ", ".join(f"{t}({c}人)" for t, c, _ in enough_items[:6])
            print(f"     {names}")
            if len(enough_items) > 6:
                print(f"     ... 还有 {len(enough_items)-6} 个工种")

        if mp.recommendations:
            print(f"\n  {_yellow('💡 建议:')}")
            for rec in mp.recommendations[:3]:
                print(f"     - {rec}")
            if len(mp.recommendations) > 3:
                print(f"     ... 还有 {len(mp.recommendations)-3} 条建议")
        print(f"  {_SEP}")

    def _min_people_actions(self):
        """min_people 详情操作"""
        mp = self.min_people_result
        if not mp:
            return
        while True:
            print(f"\n  [V] 查看全部工种详情")
            print(f"  [A] 按现有持证算缺口")
            print(f"  [B] 持证全齐算缺口")
            print(f"  [C] 持证推荐 (补哪些证)")
            print(f"  [X] 返回主菜单")
            choice = input("> ").strip().upper()

            if choice == "V":
                self._show_all_trades()
            elif choice == "A":
                self._show_option_a()
            elif choice == "B":
                self._show_option_b()
            elif choice == "C":
                self._show_mp_cert_recommend()
            elif choice in ("X", ""):
                return
            else:
                print(f"  {_yellow('?')} 无效选项")

    def _show_all_trades(self):
        """显示所有工种详情（原有逻辑）"""
        mp = self.min_people_result
        if not mp:
            return
        print(f"\n  ── 全部工种详情 ──")
        for trade, count in sorted(mp.trade_worker_counts.items(),
                                    key=lambda x: x[1], reverse=True):
            orig = mp.original_worker_counts.get(trade, 0)
            shortage = max(0, count - orig)
            stag = f" (现有{orig}, 缺{shortage})" if shortage > 0 else f" (现有{orig}, 够)"
            print(f"    {trade}: {count}人{stag}")

    # ═══════════════════════════════════════════════════════
    # [3] 瓶颈分析
    # ═══════════════════════════════════════════════════════

    def _cmd_bottleneck(self):
        """查看瓶颈分析详情"""
        if not self.min_time_result:
            print(f"\n  {_yellow('⚠')} 请先运行排程分析 [1]")
            return
        r = self.min_time_result
        if not r.bottleneck or not r.bottleneck.trades:
            print(f"\n  无瓶颈数据")
            return

        br = r.bottleneck
        print(f"\n  {_SEP}")
        print(f"  {_bold('🔍 瓶颈深度分析')}")
        print(f"  {_SEP}")
        print(f"  理论最优工期: {br.theoretical_makespan:.1f}h "
              f"({br.theoretical_makespan/8:.1f} 天)")
        print(f"  实际工期:     {br.actual_makespan:.1f}h "
              f"({br.actual_makespan/8:.1f} 天)")
        print(f"  排程效率:     {_bold(f'{br.efficiency:.1%}')}")
        print(f"  首要瓶颈:     {_bold(br.primary_bottleneck)}")
        print(f"\n  {'工种':12s} {'需求':>6s} {'人数':>5s} {'可用':>6s} "
              f"{'利用率':>7s} {'等级':>4s}  建议")
        print(f"  {'─'*60}")

        for ta in br.trades:
            util = r.trade_utilization.get(ta.trade, ta.utilization)
            icon = _status_icon(ta.bottleneck_level)
            rec = ta.recommendation if ta.recommendation and ta.recommendation != "—" else ""
            print(f"  {icon} {ta.trade:10s} {ta.total_hours:6.0f}h "
                  f"{ta.worker_count:5d}人 {ta.available_hours:6.0f}h "
                  f"{util:6.1%} {ta.bottleneck_level:4s}  {rec}")

        print(f"  {_SEP}")

    # ═══════════════════════════════════════════════════════
    # [4] 持证推荐
    # ═══════════════════════════════════════════════════════

    def _cmd_cert(self):
        """持证推荐菜单"""
        while True:
            print(f"\n  {_SEP}")
            print(f"  {_bold('📜 持证推荐 & 方案对比')}")
            print(f"  {_SEP}")
            print(f"  [1] 持证推荐分析 (补哪些证可缩工期)")
            print(f"  [2] 模拟补证后重排 & 效果对比")
            print(f"  [X] 返回主菜单")
            choice = input("> ").strip()

            if choice == "1":
                self._show_cert_recommend()
            elif choice == "2":
                self._simulate_cert_fix()
            elif choice in ("X", "x", ""):
                return
            else:
                print(f"  {_yellow('?')} 无效选项")

    def _show_cert_recommend(self):
        r = self.min_time_result
        if not r or not r.bottleneck:
            print(f"\n  {_yellow('⚠')} 请先运行排程分析 [1]")
            return

        from 调度引擎V6.cert_recommend import recommend_certs
        print(f"\n  分析持证推荐...")
        report = recommend_certs(
            r, self.projects, self.workers, self.trade_index,
            r.bottleneck, self.ga_config, self.calendar,
        )
        print(f"\n  {report.summary}")
        self._cert_report = report

    def _simulate_cert_fix(self):
        r = self.min_time_result
        if not r:
            print(f"\n  {_yellow('⚠')} 请先运行排程分析 [1]")
            return

        # 显示当前持证推荐
        have_report = hasattr(self, '_cert_report') and self._cert_report
        if have_report and self._cert_report.recommendations:
            recs = [rec for rec in self._cert_report.recommendations if rec.shortage > 0]
            if recs:
                print(f"\n  当前持证推荐:")
                for rec in recs:
                    print(f"    {rec.trade}: 补 {rec.shortage} 个证")
            else:
                print(f"\n  {_green('✓')} 当前持证充足，无需补证")
        else:
            print(f"\n  推荐先运行持证推荐分析 [4→1]")

        print(f"\n  输入补证方案 (格式: 工种:人数 空格分隔, 如 DG:3 QZ:2)")
        print(f"  直接回车返回")
        cert_input = input("> ").strip()
        if not cert_input:
            return

        cert_additions = {}
        for part in cert_input.split():
            if ":" in part:
                trade, count = part.split(":", 1)
                try:
                    cert_additions[trade.strip()] = int(count.strip())
                except ValueError:
                    pass

        if not cert_additions:
            print(f"  {_yellow('?')} 无效输入格式")
            return

        # ── 运行模拟 ──
        print(f"\n  补证方案: {cert_additions}")
        print(f"  重排中...")
        self.ga_config.progress_callback = _make_progress_callback()

        from 调度引擎V6.cert_recommend import _get_trade_holders
        import copy
        from 调度引擎V6.reader import build_worker_trade_index
        from 调度引擎V6.orchestrator import _run_min_time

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
            progress_callback=_make_progress_callback(),
        )

        sim_result = _run_min_time(
            self.projects, sim_workers, sim_ti,
            ga_config=light_config, cache=None, event_id=None,
            seed_ratio=0.3, calendar=self.calendar,
            do_bottleneck=True, resource_limits=None,
        )
        self.ga_config.progress_callback = None
        self._last_sim_result = sim_result
        sys.stdout.write("\n")

        # ── side-by-side 对比 ──
        if sim_result:
            old_m = r.makespan
            new_m = sim_result.makespan
            reduction = old_m - new_m
            pct = reduction / old_m * 100 if old_m > 0 else 0
            old_date = _fmt_duration(r)
            new_date = _fmt_duration(sim_result)

            print(f"\n  {_SEP}")
            print(f"  {_bold('📊 方案对比')}")
            print(f"  {_SEP}")
            print(f"  {'':20s} {'原方案':>22s}  →  {'补证后':>22s}")
            print(f"  {'─'*68}")
            print(f"  {'工期':20s} {old_date:>22s}  →  {_green(new_date):>22s}")
            print(f"  {'变化':20s} {'':>22s}  →  {_green(f'缩短 {reduction:.1f}h (-{pct:.1f}%)'):>22s}")
            if r.bottleneck and sim_result.bottleneck:
                print(f"  {'瓶颈':20s} {r.bottleneck.primary_bottleneck:>22s}  →  "
                      f"{sim_result.bottleneck.primary_bottleneck:>22s}")

            total_need = sum(cert_additions.values())
            per_cert = reduction / total_need if total_need > 0 else 0
            print(f"\n  每个新增证书可缩短工期约 {per_cert:.1f}h ({per_cert/8:.2f} 天)")
            print(f"  {_SEP}")


    # ═══════════════════════════════════════════════════════
    # [5] 输出
    # ═══════════════════════════════════════════════════════

    def _cmd_output(self):
        """输出结果"""
        print(f"\n  {_SEP}")
        print(f"  {_bold('📁 输出结果')}")
        print(f"  {_SEP}")
        print(f"  [1] 导出 min_time 结果 (Excel + JSON)")
        print(f"  [2] 导出 min_people 结果 (Excel + JSON)")
        print(f"  [X] 返回")
        choice = input("> ").strip()

        if choice == "1":
            self._output_results("min_time")
        elif choice == "2":
            self._output_results("min_people")
        elif choice in ("X", "x", ""):
            return
        else:
            print(f"  {_yellow('?')} 无效选项")

    def _output_results(self, mode: str):
        from 调度引擎V6.writer import write_excel, write_gantt_json

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        if mode == "min_time" and self.min_time_result:
            xlsx = self.output_dir / f"min_time_{timestamp}.xlsx"
            json_f = self.output_dir / f"min_time_{timestamp}.json"
            write_excel(self.min_time_result, str(xlsx), self.calendar, self.projects)
            write_gantt_json(self.min_time_result, str(json_f), self.calendar)
            print(f"\n  {_green('✓')} 输出完成:")
            print(f"     Excel: {xlsx}")
            print(f"     JSON:  {json_f}")

        elif mode == "min_people" and self.min_people_result:
            mp = self.min_people_result
            if mp.schedule:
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
                print(f"\n  {_green('✓')} 输出完成:")
                print(f"     Excel: {xlsx}")
                print(f"     JSON:  {json_f}")
            else:
                print(f"\n  {_yellow('⚠')} 无排程数据可输出")
        else:
            print(f"\n  {_yellow('⚠')} 请先运行对应逻辑")

    # ═══════════════════════════════════════════════════════
    # [6] 加大精度重排
    # ═══════════════════════════════════════════════════════

    def _cmd_increase_ga(self):
        """加大 GA 参数重新计算"""
        old_pop = self.ga_config.pop_size
        old_gens = self.ga_config.max_gens

        print(f"\n  {_SEP}")
        print(f"  {_bold('🔧 加大精度重排')}")
        print(f"  {_SEP}")
        print(f"  当前参数: 种群={old_pop}, 代数={old_gens}")
        print(f"\n  预设:")
        print(f"  [1] 标准精度  — 种群=80, 代数=100  (≈2-5分钟)")
        print(f"  [2] 高精度    — 种群=150, 代数=200 (≈10-20分钟)")
        print(f"  [3] 自定义")
        print(f"  [X] 返回")

        choice = input("> ").strip()
        if choice == "1":
            self.ga_config.pop_size = 80
            self.ga_config.max_gens = 100
        elif choice == "2":
            self.ga_config.pop_size = 150
            self.ga_config.max_gens = 200
        elif choice == "3":
            try:
                pop = input("  种群大小: ").strip()
                gens = input("  最大代数: ").strip()
                self.ga_config.pop_size = int(pop)
                self.ga_config.max_gens = int(gens)
            except ValueError:
                print(f"  {_yellow('?')} 请输入有效整数")
                return
        elif choice in ("X", "x", ""):
            return
        else:
            print(f"  {_yellow('?')} 无效选项")
            return

        # 清除旧结果，触发重新计算
        self.min_time_result = None
        self.min_people_result = None
        self._cert_report = None
        self._last_sim_result = None
        print(f"\n  {_green('✓')} 参数已更新 → 种群={self.ga_config.pop_size}, 代数={self.ga_config.max_gens}")
        print(f"  请重新运行排程分析 [1] 或人员规划 [2]")

    # ================================================================
    # 逻辑二 辅助方法（保留原功能）
    # ================================================================

    def _show_option_a(self):
        mp = self.min_people_result
        if not mp:
            return
        print(f"\n  ── 选项A: 按现有持证 ──")
        total = 0
        for trade in sorted(mp.option_a_shortage.keys(),
                           key=lambda t: mp.option_a_shortage[t], reverse=True):
            s = mp.option_a_shortage[trade]
            need = mp.trade_worker_counts.get(trade, 0)
            have = mp.original_worker_counts.get(trade, 0)
            if s > 0:
                print(f"    {trade}: 缺 {s} 人 (需要{need}, 现有持证{have})")
                total += s
        if total == 0:
            print(f"    {_green('✓')} 所有工种持证充足")
        else:
            print(f"    共缺 {_red(str(total))} 人次 (可多人多证)")
        print(f"    现有人数: {mp.total_workers_available} 人")

    def _show_option_b(self):
        mp = self.min_people_result
        if not mp:
            return
        print(f"\n  ── 选项B: 持证全齐 ──")
        total = 0
        for trade in sorted(mp.option_b_shortage.keys(),
                           key=lambda t: mp.option_b_shortage[t], reverse=True):
            s = mp.option_b_shortage[trade]
            need = mp.trade_worker_counts.get(trade, 0)
            if s > 0:
                print(f"    {trade}: 缺 {s} 人 (需要{need}, 上限{mp.total_workers_available})")
                total += s
        if total == 0:
            print(f"    {_green('✓')} 假设全员持证，所有工种充足")
            print(f"    只需让现有人员补齐相应证件即可")
        else:
            print(f"    即使全员持证也缺 {_red(str(total))} 人次，必须加人")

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
            print(f"\n  {_green('✓')} 所有工种持证充足，无需补证")
            return

        print(f"\n  ── 持证推荐 ──")
        for trade, info in result.items():
            print(f"    {trade}: 需{info['needed']}人, 现持证{info['existing']}人, 缺{info['shortage']}证")
            cands = ", ".join(c["name"] for c in info["candidates"][:5])
            if len(info["candidates"]) > 5:
                cands += f" 等{len(info['candidates'])}人"
            if info["candidates"]:
                print(f"      → 推荐: {cands}")

        print(f"\n    补证后可满足 {mp.target_deadline/8:.1f} 天目标工期")

    def _force_schedule(self):
        print(f"\n  强行调整工期 — 三班倒模式 (08-12/14-18/20-24, 12h/天, 不休)")
        print(f"  输入目标工期(h), 直接回车求最短:")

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
            self._force_result = result


# ═══════════════════════════════════════════════════════════
# 入口
# ═══════════════════════════════════════════════════════════

def run_interactive(proj_file: str, worker_file: str,
                    ga_config: GAConfig = None,
                    base_date: str = "2026-06-19"):
    """启动交互式会话"""
    session = InteractiveSession(proj_file, worker_file, ga_config, base_date)
    session.run()
