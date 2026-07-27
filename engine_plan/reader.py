"""读取 Excel 数据 V6 — splittable字段 + critical_path_hours"""
import re
import math
try:
    import yaml
except ImportError:
    yaml = None
from pathlib import Path
from openpyxl import load_workbook
from engine_plan.models import Project, Step, WorkerAssign, Worker
from engine_plan.log_utils import get_logger
from engine_plan.config import DEFAULT_STEP_DURATION_HOURS

logger = get_logger(__name__)

_DURATION_PATTERN = re.compile(
    r"^[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:h|小时)?$"
)


def clean_value(value, target_type):
    """清洗单元格值"""
    if value is None:
        return "" if target_type == str else 0.0
    if target_type == float:
        if isinstance(value, (int, float)):
            return float(value)
        s = str(value).strip().lower().replace(" ", "")
        match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", s)
        return float(match.group(1)) if match else 0.0
    return str(value).strip()


def _parse_duration(value) -> float | None:
    """严格解析工序时长；返回 None 表示应使用业务默认值。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) and numeric > 0 else None
    text = str(value).strip().replace(" ", "").lower()
    if not _DURATION_PATTERN.fullmatch(text):
        return None
    numeric = float(re.sub(r"(?:h|小时)$", "", text, flags=re.IGNORECASE))
    return numeric if math.isfinite(numeric) and numeric > 0 else None


def _parse_splittable(value) -> bool:
    """🆕 V6: 解析 '是否可打断*' 列 → splittable 字段。True=可打断, False=不可"""
    if value is None:
        return True  # 默认可打断
    s = str(value).strip().lower()
    if s in ("false", "0", "否", "no", "0-", "-"):
        return False
    return True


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
    """读取采集格式Excel，返回项目列表

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式不合法（缺少必要 Sheet 或数据）
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"项目数据文件不存在: {filepath}")

    wb = load_workbook(filepath, data_only=True)

    # V6 输入校验: 至少需要基本信息 Sheet
    if not wb.sheetnames:
        raise ValueError(
            f"Excel 文件为空（无任何 Sheet）: {filepath}\n"
            f"请使用标准模板准备数据。模板应包含以下 Sheet:\n"
            f"  Sheet1: 基本信息\n"
            f"  Sheet2: 工种投入\n"
            f"  Sheet3: 工时工序 (V6格式需20列，含'是否可打断*')"
        )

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
            critical_path_hours=0.0,        # 🆕 V6: 从工序重算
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

        # 🆕 V6→V7 UX: 版本检测——V5格式(19列) vs V6格式(20列)
        step_cols = ws_steps.max_column
        if step_cols < 19:
            logger.warning(
                f"工时工序Sheet仅{step_cols}列，可能为旧版格式。"
                f"V6需要至少19列(V5兼容)或20列(含'是否可打断*')。"
            )
        elif step_cols == 19:
            logger.warning(
                "检测到V5格式(19列)——缺少第10列'是否可打断*'。\n"
                "  所有工序将默认设为'可打断'(True)。\n"
                "  如需精确控制，请在Col10添加'是否可打断*'列升级为V6格式(20列)。"
            )
        elif step_cols >= 20:
            logger.info(f"检测到V6格式({step_cols}列)，将读取'是否可打断*'字段。")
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

            # V6 输入校验
            raw_duration = ws_steps.cell(row=row_idx, column=18).value
            duration = _parse_duration(raw_duration)
            if duration is None:
                logger.warning(
                    f"项目 {proj_id} 行 {row_idx}: 工序时长 {raw_duration!r} 无效；"
                    f"使用默认 {DEFAULT_STEP_DURATION_HOURS:g}h 并继续排程"
                )
                duration = DEFAULT_STEP_DURATION_HOURS
            start_node = int(clean_value(ws_steps.cell(row=row_idx, column=6).value, float))
            end_node = int(clean_value(ws_steps.cell(row=row_idx, column=7).value, float))
            if start_node == end_node:
                logger.debug(f"项目 {proj_id} 行 {row_idx}: 自环节点 {start_node}→{end_node}")

            step = Step(
                id=step_id_counter, step_index=row_idx - 1,
                # 🆕 V6: Col 10 "是否可打断*" 插入后，后续列号+1
                name=clean_value(ws_steps.cell(row=row_idx, column=13).value, str),
                duration=duration,
                start_node=start_node,
                end_node=end_node,
                is_dashed="虚线" in str(clean_value(ws_steps.cell(row=row_idx, column=9).value, str)),
                worker_count=int(clean_value(ws_steps.cell(row=row_idx, column=17).value, float)),  # was 16
                tools=clean_value(ws_steps.cell(row=row_idx, column=19).value, str),        # was 18
                dangers=clean_value(ws_steps.cell(row=row_idx, column=14).value, str),       # was 13
                measures=clean_value(ws_steps.cell(row=row_idx, column=15).value, str),      # was 14
                dep_proj=clean_value(ws_steps.cell(row=row_idx, column=11).value, str) or None,  # was 10
                dep_step=(int(clean_value(ws_steps.cell(row=row_idx, column=12).value, float))    # was 11
                          if ws_steps.cell(row=row_idx, column=12).value else None),
                # 🆕 V6: 从 Excel Col 10 "是否可打断*" 读取
                splittable=_parse_splittable(ws_steps.cell(row=row_idx, column=10).value),
            )
            codes_str = clean_value(ws_steps.cell(row=row_idx, column=16).value, str)       # was 15
            step.workers = _parse_worker_codes(codes_str)
            exact_count = sum(w.count for w in step.workers)
            if step.workers and step.worker_count > 0 and exact_count != step.worker_count:
                logger.warning(
                    f"项目 {proj_id} 行 {row_idx}: 作业人员代码表示 {exact_count} 人，"
                    f"但作业人数为 {step.worker_count}；按人员代码中的精确工种人数排程"
                )
                step.worker_count = exact_count
            elif step.workers:
                step.worker_count = exact_count
            elif step.worker_count > 0:
                logger.warning(
                    f"项目 {proj_id} 行 {row_idx}: 未填写精确工种代码，"
                    f"保留 {step.worker_count} 人的通用到岗要求；不会在工种间平均分摊"
                )
                step.workers = [WorkerAssign(trade="ANY", count=step.worker_count)]
            projects[proj_id].steps.append(step)

    wb.close()

    result = []
    for proj in projects.values():
        for i, step in enumerate(proj.steps):
            step.step_index = i + 1

        # ---- 按定义重新计算项目时间和总工时 ----
        from engine_plan.dag import critical_path_hours

        # 项目时间(h) = DAG 关键路径长度（最长串行链，并行分支只取最长）
        cp_hours = critical_path_hours(proj)
        proj.critical_path_hours = cp_hours  # 🆕 V6: 使用新字段名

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
        calc_time = p.critical_path_hours              # 🆕 V6
        excel_time = p.excel_deadline
        calc_hours = p.total_hours                  # 计算值：小时
        excel_hours = p.excel_total_hours            # Excel原值：小时
        if abs(calc_time - excel_time) > 0.1:       # 小时级，0.1h容差
            mismatch_time += 1
        if abs(calc_hours - excel_hours) > 0.1:
            mismatch_hours += 1

    if mismatch_time or mismatch_hours:
        logger.warning(f"data check: {mismatch_time} projects deadline mismatch, "
                       f"{mismatch_hours} projects total_hours mismatch "
                       f"(Excel original vs recomputed from step data)")
    else:
        logger.info(f"data check: all {len(result)} projects consistent with step data")

    return result


def read_workers(filepath: str) -> list[Worker]:
    """读取人员数据库 Excel

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式不合法
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"人员数据文件不存在: {filepath}")

    wb = load_workbook(filepath, data_only=True)
    ws = wb.active
    if ws.max_row < 2:
        raise ValueError(f"人员数据文件无数据行: {filepath}")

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
