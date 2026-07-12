"""输出写入器 V4：Excel（含瓶颈+推荐Sheet） + JSON（含日历时间）"""
import json
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from 调度引擎V6.decoder import ScheduleResult
from 调度引擎V6.models import BottleneckReport, RecommendationResult
from 调度引擎V6.working_calendar import WorkingCalendar


def write_excel(result: ScheduleResult, output_path: str,
                calendar: WorkingCalendar = None,
                projects: list = None):
    """将调度结果写入Excel（V4：含瓶颈分析Sheet）"""
    wb = Workbook()

    # Sheet 1: 工序排程表
    ws1 = wb.active
    ws1.title = "工序排程结果"
    headers = [
        "项目编号", "工序节点", "工序名称",
        "开始时间(h)", "结束时间(h)", "工期(h)",
        "日历开始", "日历结束",
        "工种分配", "分配人员", "是否加班",
        "作业区惩罚"
    ]
    for col, h in enumerate(headers, 1):
        cell = ws1.cell(row=1, column=col, value=h)
        cell.font = Font(bold=True)
        cell.fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")

    sorted_steps = sorted(
        result.step_schedules.values(),
        key=lambda s: (result.project_order.index(s.proj_id)
                       if s.proj_id in result.project_order else 999, s.start)
    )

    for row_idx, s in enumerate(sorted_steps, 2):
        ws1.cell(row=row_idx, column=1, value=s.proj_id)
        ws1.cell(row=row_idx, column=2, value=s.step_end_node)
        ws1.cell(row=row_idx, column=3, value=s.step_name)
        ws1.cell(row=row_idx, column=4, value=round(s.start, 2))
        ws1.cell(row=row_idx, column=5, value=round(s.end, 2))
        ws1.cell(row=row_idx, column=6, value=round(s.end - s.start, 2))
        ws1.cell(row=row_idx, column=7, value=s.calendar_start)
        ws1.cell(row=row_idx, column=8, value=s.calendar_end)
        ws1.cell(row=row_idx, column=9,
                 value="，".join(f"{t}:{c}人" for t, c in s.workers_used.items()))
        ws1.cell(row=row_idx, column=10,
                 value="，".join(s.assigned_names[:5]) +
                 ("..." if len(s.assigned_names) > 5 else ""))
        ws1.cell(row=row_idx, column=11, value="是" if s.is_overtime else "否")
        if s.zone_penalties:
            ws1.cell(row=row_idx, column=12,
                     value="; ".join(f"{n}({z}):{p:.1f}" for n, z, p in s.zone_penalties[:3]))

    # Sheet 2: 资源占用（按天）
    ws2 = wb.create_sheet("资源占用")
    makespan_days = int(result.total_calendar_days) + 1 if result.total_calendar_days > 0 else int(result.makespan // 8) + 1
    all_trades = set()
    for s in result.step_schedules.values():
        all_trades.update(s.workers_used.keys())
    all_trades.discard("ANY")
    ws2.cell(row=1, column=1, value="天数")
    for col, trade in enumerate(sorted(all_trades), 2):
        ws2.cell(row=1, column=col, value=f"{trade}(人)")
    for day in range(min(makespan_days, 100)):
        day_start = day * 24 if calendar else day * 8
        day_end = day_start + (24 if calendar else 8)
        ws2.cell(row=day + 2, column=1, value=f"第{day + 1}天")
        for col, trade in enumerate(sorted(all_trades), 2):
            usage = 0
            for s in result.step_schedules.values():
                if trade in s.workers_used:
                    if s.start < day_end and s.end > day_start:
                        usage = max(usage, s.workers_used[trade])
            ws2.cell(row=day + 2, column=col, value=usage)

    # Sheet 3: 汇总
    ws3 = wb.create_sheet("汇总")
    headers3 = [("总工期(h)", round(result.makespan, 2)),
                ("总工期(天)", round(result.makespan / 8, 1) if not result.total_calendar_days else round(result.total_calendar_days, 1)),
                ("自然天数", round(result.total_calendar_days, 1)),
                ("项目总数", len(set(s.proj_id for s in result.step_schedules.values()))),
                ("工序总数", len(result.step_schedules)),
                ("日历结束时间", result.calendar_makespan_end or "N/A")]
    for i, (label, val) in enumerate(headers3, 1):
        ws3.cell(row=i, column=1, value=label).font = Font(bold=True)
        ws3.cell(row=i, column=2, value=val)

    # 🆕 Sheet 4: 瓶颈分析
    if result.bottleneck and result.bottleneck.trades:
        ws4 = wb.create_sheet("瓶颈分析")
        bt_headers = ["工种", "总需求工时", "人数", "可用人时", "利用率", "串行时间(h)", "瓶颈等级", "建议"]
        for col, h in enumerate(bt_headers, 1):
            cell = ws4.cell(row=1, column=col, value=h)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="FDE9D9", end_color="FDE9D9", fill_type="solid")

        for row_idx, ta in enumerate(result.bottleneck.trades, 2):
            ws4.cell(row=row_idx, column=1, value=ta.trade)
            ws4.cell(row=row_idx, column=2, value=ta.total_hours)
            ws4.cell(row=row_idx, column=3, value=ta.worker_count)
            ws4.cell(row=row_idx, column=4, value=ta.available_hours)
            ws4.cell(row=row_idx, column=5, value=f"{ta.utilization:.1%}")
            ws4.cell(row=row_idx, column=6, value=ta.serial_time)
            cell = ws4.cell(row=row_idx, column=7, value=ta.bottleneck_level)
            if ta.bottleneck_level == "严重":
                cell.fill = PatternFill(start_color="FF6B6B", end_color="FF6B6B", fill_type="solid")
            elif ta.bottleneck_level == "紧张":
                cell.fill = PatternFill(start_color="FFD93D", end_color="FFD93D", fill_type="solid")
            ws4.cell(row=row_idx, column=8, value=ta.recommendation)

        # 添加汇总行
        next_row = len(result.bottleneck.trades) + 3
        ws4.cell(row=next_row, column=1, value="理论最优工期(h)").font = Font(bold=True)
        ws4.cell(row=next_row, column=2, value=result.bottleneck.theoretical_makespan)
        ws4.cell(row=next_row + 1, column=1, value="实际工期(h)").font = Font(bold=True)
        ws4.cell(row=next_row + 1, column=2, value=result.bottleneck.actual_makespan)
        ws4.cell(row=next_row + 2, column=1, value="整体效率").font = Font(bold=True)
        ws4.cell(row=next_row + 2, column=2, value=f"{result.bottleneck.efficiency:.1%}")
        ws4.cell(row=next_row + 3, column=1, value="首要瓶颈").font = Font(bold=True)
        ws4.cell(row=next_row + 3, column=2, value=result.bottleneck.primary_bottleneck)

    # 🆕 Sheet 5: 工作日历快照
    if calendar:
        ws5 = wb.create_sheet("工作日历")
        ws5.cell(row=1, column=1, value="工作时段配置").font = Font(bold=True)
        ws5.cell(row=2, column=1, value=f"基准日期: {calendar.base_date.strftime('%Y-%m-%d')}")
        ws5.cell(row=3, column=1, value=f"超长工序阈值: {calendar.overtime_threshold}h")
        ws5.cell(row=5, column=1, value="每日时段:")
        for i, day_name in enumerate(calendar.DAY_NAMES):
            slots = calendar.config.schedule.get(day_name, [])
            slots_str = ", ".join(f"{s}-{e}" for s, e in slots) if slots else "休息"
            ws5.cell(row=6 + i, column=1, value=day_name)
            ws5.cell(row=6 + i, column=2, value=slots_str)

    # 🆕 Sheet 6: 数据校验 — Excel原值 vs 工序重算值
    if projects:
        ws6 = wb.create_sheet("数据校验")
        v_headers = ["项目编号", "项目名称",
                     "Excel项目时间(h)", "重算项目时间(h)", "时间差(h)",
                     "Excel总工时(h)", "重算总工时(h)", "工时差(h)",
                     "工序数", "状态"]
        for col, h in enumerate(v_headers, 1):
            cell = ws6.cell(row=1, column=col, value=h)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")

        mismatch_count = 0
        for row_idx, p in enumerate(projects, 2):
            calc_time = p.critical_path_hours  # V6
            excel_time = p.excel_deadline
            calc_hours = p.total_hours
            excel_hours = p.excel_total_hours
            time_diff = abs(calc_time - excel_time)
            hours_diff = abs(calc_hours - excel_hours)
            has_mismatch = time_diff > 0.01 or hours_diff > 0.1
            if has_mismatch:
                mismatch_count += 1

            ws6.cell(row=row_idx, column=1, value=p.id)
            ws6.cell(row=row_idx, column=2, value=p.name)
            ws6.cell(row=row_idx, column=3, value=round(excel_time, 2))
            ws6.cell(row=row_idx, column=4, value=round(calc_time, 2))
            cell_td = ws6.cell(row=row_idx, column=5, value=round(time_diff, 2))
            ws6.cell(row=row_idx, column=6, value=round(excel_hours, 1))
            ws6.cell(row=row_idx, column=7, value=round(calc_hours, 1))
            cell_hd = ws6.cell(row=row_idx, column=8, value=round(hours_diff, 1))
            ws6.cell(row=row_idx, column=9, value=len(p.steps))
            status = "一致" if not has_mismatch else "不一致!"
            cell_st = ws6.cell(row=row_idx, column=10, value=status)
            if has_mismatch:
                cell_td.fill = PatternFill(start_color="FFD93D", end_color="FFD93D", fill_type="solid")
                cell_hd.fill = PatternFill(start_color="FFD93D", end_color="FFD93D", fill_type="solid")
                cell_st.fill = PatternFill(start_color="FF6B6B", end_color="FF6B6B", fill_type="solid")

        # 汇总行
        sr = len(projects) + 3
        ws6.cell(row=sr, column=1, value="汇总").font = Font(bold=True)
        ws6.cell(row=sr, column=2, value=f"{len(projects)}个项目")
        ws6.cell(row=sr, column=3, value=f"不一致: {mismatch_count}个")
        ws6.cell(row=sr, column=4, value=f"一致: {len(projects)-mismatch_count}个")
        ws6.cell(row=sr + 1, column=1, value="说明").font = Font(bold=True)
        ws6.cell(row=sr + 1, column=2, value="项目时间(h)=DAG关键路径(并行取最长); 总工时(h)=sum(工序时间×作业人数)")
        ws6.cell(row=sr + 2, column=2, value="Excel原值来自基本信息Sheet; 重算值来自工时工序Sheet逐行累加")

    # [V4.1] Sheet 7: min_people 人员需求方案
    if hasattr(result, '_min_people_info') and result._min_people_info:
        info = result._min_people_info
        ws7 = wb.create_sheet("人员需求方案")
        ws7.cell(row=1, column=1, value="min_people 模式: 定工期求最少人数").font = Font(bold=True, size=13)
        ws7.cell(row=2, column=1, value=f"目标工期: {info['target_deadline']:.1f}h ({info['target_deadline']/8:.1f} 工作天)")
        ws7.cell(row=3, column=1, value=f"实际工期: {result.makespan:.1f}h ({result.makespan/8:.1f} 工作天)")
        ws7.cell(row=4, column=1, value=f"迭代次数: {info['iterations']}, 已收敛: {info['converged']}")

        # 表头
        mp_headers = ["工种", "最少需要人数", "现有人数", "缺口", "状态"]
        for col, h in enumerate(mp_headers, 1):
            cell = ws7.cell(row=6, column=col, value=h)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")

        for row_idx, (trade, count) in enumerate(sorted(
            info['trade_worker_counts'].items(), key=lambda x: x[1], reverse=True
        ), 7):
            orig = info['original_worker_counts'].get(trade, 0)
            shortage = max(0, count - orig)
            status = "不足!" if shortage > 0 else "充足"
            ws7.cell(row=row_idx, column=1, value=trade)
            ws7.cell(row=row_idx, column=2, value=count)
            ws7.cell(row=row_idx, column=3, value=orig)
            ws7.cell(row=row_idx, column=4, value=shortage)
            cell = ws7.cell(row=row_idx, column=5, value=status)
            if shortage > 0:
                cell.fill = PatternFill(start_color="FFD93D", end_color="FFD93D", fill_type="solid")

        # 建议
        if info.get('recommendations'):
            rec_row = 7 + len(info['trade_worker_counts']) + 2
            ws7.cell(row=rec_row, column=1, value="建议:").font = Font(bold=True)
            for i, rec in enumerate(info['recommendations']):
                ws7.cell(row=rec_row + 1 + i, column=1, value=rec)

    # [V5] Sheet 8: 持证推荐
    if hasattr(result, '_cert_info') and result._cert_info:
        cert_info = result._cert_info
        ws8 = wb.create_sheet("持证推荐")
        ws8.cell(row=1, column=1, value="持证推荐方案").font = Font(bold=True, size=13)
        ws8.cell(row=2, column=1, value=cert_info.get('summary', ''))

        cert_headers = ["工种", "现有持证", "峰值需求", "缺证数", "推荐候选人"]
        for col, h in enumerate(cert_headers, 1):
            cell = ws8.cell(row=4, column=col, value=h)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")

        row = 5
        for rec in cert_info.get('recommendations', []):
            ws8.cell(row=row, column=1, value=rec.get('trade', ''))
            ws8.cell(row=row, column=2, value=rec.get('current_cert_count', 0))
            ws8.cell(row=row, column=3, value=rec.get('peak_demand', 0))
            ws8.cell(row=row, column=4, value=rec.get('shortage', 0))
            cands = ", ".join(c.get('name', '') for c in rec.get('candidates', [])[:5])
            ws8.cell(row=row, column=5, value=cands)
            if rec.get('shortage', 0) > 0:
                ws8.cell(row=row, column=4).fill = PatternFill(
                    start_color="FFD93D", end_color="FFD93D", fill_type="solid")
            row += 1

        if cert_info.get('makespan_reduction'):
            row += 1
            ws8.cell(row=row, column=1, value="预计效果").font = Font(bold=True)
            ws8.cell(row=row, column=2,
                     value=f"工期缩小 {cert_info['makespan_reduction']:.1f}h "
                           f"(-{cert_info['makespan_reduction_pct']:.1%})")

    wb.save(output_path)


def write_gantt_json(result: ScheduleResult, output_path: str,
                     calendar: WorkingCalendar = None):
    """输出甘特图JSON（V4：含日历时间+瓶颈）"""
    tasks = []
    dependencies = []
    sorted_by_start = sorted(result.step_schedules.values(), key=lambda s: s.start)
    prev_by_proj = {}

    for s in sorted_by_start:
        # V5: 节点命名法 — {项目编号}[{结束节点}] {工序名称}
        task_id = f"{s.proj_id}[{s.step_end_node}]"
        display_name = f"{s.proj_id}[{s.step_end_node}] {s.step_name}"
        task = {
            "id": task_id,
            "project": s.proj_id,
            "step": s.step_end_node,
            "name": display_name,
            "start": s.start,
            "end": s.end,
            "duration": round(s.end - s.start, 2),
            "workers": s.workers_used,
            "assigned": s.assigned_names,
            "calendar_start": s.calendar_start,
            "calendar_end": s.calendar_end,
            "overtime": s.is_overtime,
            "work_slots": s.work_slots if s.work_slots else [
                [s.calendar_start, s.calendar_end]
            ],
            "zone_penalties": [{"name": n, "zone": z, "penalty": round(p, 2)}
                              for n, z, p in s.zone_penalties],
        }
        tasks.append(task)

        # 项目内依赖
        if s.proj_id in prev_by_proj:
            dependencies.append({
                "from": prev_by_proj[s.proj_id],
                "to": task_id,
                "type": "intra-project"
            })
        prev_by_proj[s.proj_id] = task_id

    # 跨项目排程顺序依赖
    for i in range(1, len(sorted_by_start)):
        prev = sorted_by_start[i - 1]
        curr = sorted_by_start[i]
        if prev.proj_id != curr.proj_id:
            prev_id = f"{prev.proj_id}[{prev.step_end_node}]"
            curr_id = f"{curr.proj_id}[{curr.step_end_node}]"
            deps_set = {d["from"] + d["to"] for d in dependencies}
            if prev_id + curr_id not in deps_set:
                dependencies.append({"from": prev_id, "to": curr_id, "type": "schedule"})

    output = {
        "makespan": round(result.makespan, 2),
        "makespan_working_hours": round(result.makespan, 2),
        "makespan_days": round(result.makespan / 8, 1),
        "makespan_calendar_days": round(result.total_calendar_days, 1),
        "project_count": len(set(s.proj_id for s in result.step_schedules.values())),
        "worker_count": len(set(
            name for s in result.step_schedules.values()
            for name in s.assigned_names
        )),
        "calendar_base": calendar.base_date.strftime("%Y-%m-%d") if calendar else "2026-06-19",
        "calendar_end": result.calendar_makespan_end,
        "tasks": tasks,
        "dependencies": dependencies,
    }

    # 🆕 瓶颈数据
    if result.bottleneck:
        output["bottleneck"] = {
            "trades": [
                {
                    "trade": ta.trade,
                    "utilization": ta.utilization,
                    "worker_count": ta.worker_count,
                    "total_hours": ta.total_hours,
                    "level": ta.bottleneck_level,
                    "recommendation": ta.recommendation,
                }
                for ta in result.bottleneck.trades
            ],
            "theoretical_min_days": round(result.bottleneck.theoretical_makespan / 8, 1),
            "efficiency": result.bottleneck.efficiency,
            "primary_bottleneck": result.bottleneck.primary_bottleneck,
        }

    # [V4.1] min_people 人员需求信息
    if hasattr(result, '_min_people_info') and result._min_people_info:
        info = result._min_people_info
        output["min_people"] = {
            "target_deadline_h": info['target_deadline'],
            "target_deadline_days": round(info['target_deadline'] / 8, 1),
            "iterations": info['iterations'],
            "converged": info['converged'],
            "trade_worker_counts": info['trade_worker_counts'],
            "original_worker_counts": info['original_worker_counts'],
            "exceeded_trades": info['exceeded_trades'],
            "recommendations": info['recommendations'],
        }

    # [V5] 持证推荐信息
    if hasattr(result, '_cert_info') and result._cert_info:
        output["cert_recommend"] = result._cert_info

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
