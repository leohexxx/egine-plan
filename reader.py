"""读取 Excel 数据 V4 — 保留V3逻辑 + 新增工作时段配置读取"""
import re
try:
    import yaml
except ImportError:
    yaml = None
from pathlib import Path
from openpyxl import load_workbook
from 调度引擎V5.models import Project, Step, WorkerAssign, Worker


def clean_value(value, target_type):
    """清洗单元格值"""
    if value is None:
        return "" if target_type == str else 0.0
    if target_type == float:
        if isinstance(value, (int, float)):
            return float(value)
        s = str(value).strip().lower().replace(" ", "")
        match = re.search(r"(\d+(?:\.\d+)?)", s)
        return float(match.group(1)) if match else 0.0
    return str(value).strip()


def _parse_worker_codes(codes_str: str) -> list[WorkerAssign]:
    """解析作业人员代码"""
    if not codes_str:
        return []
    codes = re.split(r"[，,]", str(codes_str))
    codes = [c.strip() for c in codes if c.strip()]
    trade_map: dict[str, list[str]] = {}
    for code in codes:
        trade_prefix = re.match(r"([A-Za-z]+)", code)
        trade = trade_prefix.group(1) if trade_prefix else "UNKNOWN"
        if trade not in trade_map:
            trade_map[trade] = []
        trade_map[trade].append(code)
    return [
        WorkerAssign(trade=trade, count=len(codes), codes=codes)
        for trade, codes in trade_map.items()
    ]


def read_excel(filepath: str) -> list[Project]:
    """读取采集格式Excel，返回项目列表"""
    wb = load_workbook(filepath, data_only=True)
    projects: dict[str, Project] = {}

    # Sheet 1: 基本信息
    ws_basic = wb[wb.sheetnames[0]]
    for row_idx in range(2, ws_basic.max_row + 1):
        cells = [ws_basic.cell(row=row_idx, column=c).value for c in range(1, 16)]
        proj_id = clean_value(cells[0], str)
        if not proj_id:
            continue
        projects[proj_id] = Project(
            id=proj_id,
            name=clean_value(cells[1], str),
            equipment=clean_value(cells[2], str),
            equipment_code=clean_value(cells[3], str),
            author=clean_value(cells[4], str),
            dept=clean_value(cells[8], str),
            zone=clean_value(cells[9], str),
            backbone_team=clean_value(cells[10], str),
            total_hours=0.0,              # 从工序重算
            deadline=0.0,                 # 从工序重算
            excel_total_hours=clean_value(cells[11], float),  # Excel 原值（对照）
            excel_deadline=clean_value(cells[12], float),     # Excel 原值（对照）
            fire_level=clean_value(cells[13], str),
            fire_equipment=clean_value(cells[14], str),
        )

    # Sheet 2: 工种投入
    if len(wb.sheetnames) >= 3:
        ws_job = wb[wb.sheetnames[2]]
        for row_idx in range(2, ws_job.max_row + 1):
            proj_id = clean_value(ws_job.cell(row=row_idx, column=1).value, str)
            trade = clean_value(ws_job.cell(row=row_idx, column=2).value, str)
            count = int(clean_value(ws_job.cell(row=row_idx, column=3).value, float))
            if proj_id and proj_id in projects and trade:
                projects[proj_id].job_inputs[trade] = count

    # Sheet 3: 工时工序
    if len(wb.sheetnames) >= 4:
        ws_steps = wb[wb.sheetnames[3]]
        step_id_counter = 0
        for row_idx in range(2, ws_steps.max_row + 1):
            proj_id = clean_value(ws_steps.cell(row=row_idx, column=1).value, str)
            if not proj_id or proj_id not in projects:
                continue

            inspector = clean_value(ws_steps.cell(row=row_idx, column=2).value, str)
            if inspector and not projects[proj_id].inspector:
                projects[proj_id].inspector = inspector

            step_zone = clean_value(ws_steps.cell(row=row_idx, column=4).value, str)
            if step_zone and not projects[proj_id].zone:
                projects[proj_id].zone = step_zone

            step_id_counter += 1
            step = Step(
                id=step_id_counter, step_index=row_idx - 1,
                name=clean_value(ws_steps.cell(row=row_idx, column=12).value, str),
                duration=clean_value(ws_steps.cell(row=row_idx, column=17).value, float),
                start_node=int(clean_value(ws_steps.cell(row=row_idx, column=6).value, float)),
                end_node=int(clean_value(ws_steps.cell(row=row_idx, column=7).value, float)),
                is_dashed="虚线" in str(clean_value(ws_steps.cell(row=row_idx, column=9).value, str)),
                worker_count=int(clean_value(ws_steps.cell(row=row_idx, column=16).value, float)),
                tools=clean_value(ws_steps.cell(row=row_idx, column=18).value, str),
                dangers=clean_value(ws_steps.cell(row=row_idx, column=13).value, str),
                measures=clean_value(ws_steps.cell(row=row_idx, column=14).value, str),
                dep_proj=clean_value(ws_steps.cell(row=row_idx, column=10).value, str) or None,
                dep_step=(int(clean_value(ws_steps.cell(row=row_idx, column=11).value, float))
                          if ws_steps.cell(row=row_idx, column=11).value else None),
            )
            codes_str = clean_value(ws_steps.cell(row=row_idx, column=15).value, str)
            step.workers = _parse_worker_codes(codes_str)
            if not step.workers:
                n_steps = max(1, len(projects[proj_id].steps))
                for trade, cnt in projects[proj_id].job_inputs.items():
                    alloc = max(1, int(cnt * 2 / n_steps + 0.5)) if cnt > 0 else 0
                    if alloc > 0:
                        step.workers.append(WorkerAssign(trade=trade, count=alloc))
            projects[proj_id].steps.append(step)

    wb.close()

    result = []
    for proj in projects.values():
        for i, step in enumerate(proj.steps):
            step.step_index = i + 1

        # ---- 按定义重新计算项目时间和总工时 ----
        from 调度引擎V5.dag import critical_path_hours

        # 项目时间(h) = DAG 关键路径长度（最长串行链，并行分支只取最长）
        cp_hours = critical_path_hours(proj)
        proj.deadline = cp_hours  # 单位：小时

        # 总工时(小时) = 所有工序 (时间 × 作业人数) 之和
        person_hours = 0.0
        for s in proj.steps:
            if s.workers:
                wcnt = sum(w.count for w in s.workers)
            else:
                wcnt = max(1, s.worker_count)
            person_hours += s.duration * wcnt
        proj.total_hours = person_hours

        result.append(proj)

    # ---- 对照汇总：Excel 原值 vs 工序计算值 ----
    mismatch_time = 0   # 项目时间不一致的项目数
    mismatch_hours = 0  # 总工时不一致的项目数
    for p in result:
        calc_time = p.deadline                     # 计算值：小时
        excel_time = p.excel_deadline               # Excel原值：小时
        calc_hours = p.total_hours                  # 计算值：小时
        excel_hours = p.excel_total_hours            # Excel原值：小时
        if abs(calc_time - excel_time) > 0.1:       # 小时级，0.1h容差
            mismatch_time += 1
        if abs(calc_hours - excel_hours) > 0.1:
            mismatch_hours += 1

    if mismatch_time or mismatch_hours:
        print(f"  [!] data check: {mismatch_time} projects deadline mismatch, "
              f"{mismatch_hours} projects total_hours mismatch")
        print(f"       (Excel original vs recomputed from step data)")
    else:
        print(f"  [OK] data check: all {len(result)} projects consistent with step data")

    return result


def read_workers(filepath: str) -> list[Worker]:
    """读取人员数据库 Excel"""
    wb = load_workbook(filepath, data_only=True)
    ws = wb.active
    workers: list[Worker] = []

    headers = []
    for col in range(1, ws.max_column + 1):
        headers.append(clean_value(ws.cell(row=1, column=col).value, str))

    trade_keywords = ["钳工", "电工", "焊工", "焊接", "起重", "仪表", "辅助",
                      "劳务", "土建", "冷作", "管道", "车工", "其他工种",
                      "QG", "DG", "HJ", "YB", "QZ", "FZ", "LW", "TJ", "LZ", "GD", "CG", "QT"]

    trade_cols: list[int] = []
    zone_cols: list[int] = []

    for idx, h in enumerate(headers):
        col = idx + 1
        if not h or h == "姓名":
            continue
        is_trade = any(kw in h for kw in trade_keywords)
        if is_trade:
            trade_cols.append(col)
        else:
            zone_cols.append(col)

    for row_idx in range(2, ws.max_row + 1):
        name = clean_value(ws.cell(row=row_idx, column=1).value, str)
        if not name:
            continue

        trades: set[str] = set()
        for col in trade_cols:
            cell_val = str(ws.cell(row=row_idx, column=col).value or "").strip()
            if cell_val and cell_val not in ("0", "None", "none", "-"):
                trades.add(headers[col - 1])

        familiar_zones: set[str] = set()
        zone_counts: dict[str, int] = {}
        total_jobs = 0
        for col in zone_cols:
            cell_val = str(ws.cell(row=row_idx, column=col).value or "").strip()
            try:
                count = int(float(cell_val))
            except (ValueError, TypeError):
                continue
            if count > 0:
                zone_name = headers[col - 1]
                familiar_zones.add(zone_name)
                zone_counts[zone_name] = count
                total_jobs += count

        workers.append(Worker(
            name=name,
            trades=trades,
            familiar_zones=familiar_zones,
            total_jobs=total_jobs,
            zone_job_counts=zone_counts,
        ))

    wb.close()
    return workers


def build_worker_trade_index(workers: list[Worker]) -> dict[str, list[Worker]]:
    """构建工种→人员倒排索引"""
    index: dict[str, list[Worker]] = {}
    for w in workers:
        for trade in w.trades:
            if trade not in index:
                index[trade] = []
            index[trade].append(w)
    return index


def read_working_hours_config(yaml_path: str) -> dict:
    """读取工作时段 YAML/JSON 配置文件"""
    with open(yaml_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)
