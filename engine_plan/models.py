"""
数据模型 V6

V5→V6 变更:
  - Step 新增 splittable 字段（从 Excel "是否可打断*" 读取）
  - Project.deadline → Project.critical_path_hours（V6.1 已移除向下兼容 property）
  - ScheduleResult 新增 effort_makespan（双轨 makespan）
  - WorkerState.free_from → occupied_intervals: list[(start, end)]
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class WorkerAssign:
    """作业人员分配（工序中记录用）"""
    trade: str
    count: int
    codes: list[str] = field(default_factory=list)


@dataclass
class Worker:
    """一个真实的人员"""
    name: str
    trades: set[str] = field(default_factory=set)
    familiar_zones: set[str] = field(default_factory=set)
    total_jobs: int = 0
    zone_job_counts: dict[str, int] = field(default_factory=dict)

    def familiarity(self, zone: str) -> float:
        if not zone or self.total_jobs == 0:
            return 0.0
        return self.zone_job_counts.get(zone, 0) / self.total_jobs


@dataclass
class Step:
    """一道工序"""
    id: int
    step_index: int
    name: str
    duration: float
    start_node: int
    end_node: int
    is_dashed: bool = False
    workers: list[WorkerAssign] = field(default_factory=list)
    worker_count: int = 0
    tools: str = ""
    dangers: str = ""
    measures: str = ""
    tech_notes: str = ""
    dep_proj: Optional[str] = None
    dep_step: Optional[int] = None
    # 🆕 V6: 从 Excel "是否可打断*" 读取
    # True=可在非工作时段暂停顺延；False=原子操作，连续执行穿透非工作时段
    splittable: bool = True


@dataclass
class Project:
    """一个维修作业标准项目"""
    id: str
    name: str
    equipment: str = ""
    equipment_code: str = ""
    author: str = ""
    dept: str = ""
    zone: str = ""
    inspector: str = ""
    # 🆕 V6: critical_path_hours = DAG关键路径长度（并行分支取最长，单位小时）
    critical_path_hours: float = 0.0
    total_hours: float = 0.0              # sum(工序时间×作业人数)
    excel_total_hours: float = 0.0        # Excel原始值（对照用）
    excel_deadline: float = 0.0           # Excel原始值（对照用）
    fire_level: str = ""
    fire_equipment: str = ""
    steps: list[Step] = field(default_factory=list)
    job_inputs: dict[str, int] = field(default_factory=dict)
    backbone_team: str = ""


# ============================================================
# 工作时段模型
# ============================================================

@dataclass
class WorkSlot:
    """一个工作时段"""
    day_of_week: str
    start: str   # "08:00"
    end: str     # "12:00"


@dataclass
class WorkingHoursConfig:
    """工作时段配置"""
    schedule: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    overtime_threshold: float = 4.0    # 🆕 V6: 辅助参考，不再决定拆分行为
    overrides: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    base_date: str = "2026-06-19"


# ============================================================
# 调度结果模型
# ============================================================

@dataclass
class StepSchedule:
    """一道工序的调度结果"""
    proj_id: str
    step_end_node: int
    step_id: int
    step_name: str
    start: float = 0.0
    end: float = 0.0
    step_duration: float = 0.0            # 原始工序工时(工作小时)
    workers_used: dict[str, int] = field(default_factory=dict)
    assigned_names: list[str] = field(default_factory=list)
    assigned_trades: dict[str, str] = field(default_factory=dict)
    occupied_intervals: list[tuple[float, float]] = field(default_factory=list)
    zone_penalties: list[tuple[str, str, float]] = field(default_factory=list)
    penetrates_off_hours: bool = False     # 🆕 V6.1: splittable=False 的工序穿透非工作时段
    is_overtime: bool = False              # 兼容旧字段（同 penetrates_off_hours）
    work_slots: list = field(default_factory=list)
    calendar_start: str = ""
    calendar_end: str = ""
    splittable: bool = True               # 🆕 V6: 从 Excel 读取
    zone: str = ""                         # 🆕 工序所属作业区（用于跨区切换统计）


@dataclass
class BottleneckReport:
    """瓶颈分析报告"""
    trades: list = field(default_factory=list)          # list[TradeAnalysis]
    theoretical_makespan: float = 0.0      # 资源下界（工种串行时间）
    dag_lower_bound: float = 0.0           # 🆕 V6.1: DAG拓扑下界
    actual_makespan: float = 0.0
    efficiency: float = 0.0               # 🆕 V6: ≤1.0（基于 max(资源下界, DAG下界) / 实际）
    primary_bottleneck: str = ""


@dataclass
class TradeAnalysis:
    """单工种分析"""
    trade: str = ""
    total_hours: float = 0.0
    worker_count: int = 0
    available_hours: float = 0.0
    utilization: float = 0.0
    serial_time: float = 0.0
    bottleneck_level: str = "正常"
    recommendation: str = ""
    # 🆕 V7 UX: 业务影响和行动方案
    impact_days: float = 0.0          # 该瓶颈导致的工期延长（天）
    action_options: list[str] = field(default_factory=list)  # 可选行动方案


@dataclass
class ScheduleResult:
    """一次解码的完整调度结果"""
    step_schedules: dict[tuple[str, int], StepSchedule] = field(default_factory=dict)
    makespan: float = 0.0                 # 🆕 V6: 日历工作小时 working_hours_between
    effort_makespan: float = 0.0          # 🆕 V6: 等效人力工时（含加班透支，仅参考）
    project_order: list[str] = field(default_factory=list)
    calendar_makespan_end: str = ""
    total_calendar_days: float = 0.0
    bottleneck: Optional[BottleneckReport] = None
    trade_utilization: dict[str, float] = field(default_factory=dict)


# ============================================================
# 推荐引擎结果模型
# ============================================================

@dataclass
class TimeExtensionPlan:
    """方案A: 延长工时"""
    new_daily_schedule: list[tuple[str, str]] = field(default_factory=list)
    extra_hours_per_day: float = 0.0
    estimated_days: float = 0.0
    requires_weekend: bool = False


@dataclass
class AddWorkerPlan:
    """方案B: 增加人力"""
    workers_to_add: dict[str, int] = field(default_factory=dict)
    estimated_days: float = 0.0
    total_new_workers: int = 0
    cost_estimate: str = ""


@dataclass
class CombinedPlan:
    """方案C: 混合方案"""
    time_extension: Optional[TimeExtensionPlan] = None
    workers_to_add: dict[str, int] = field(default_factory=dict)
    estimated_days: float = 0.0


@dataclass
class RecommendationResult:
    """推荐结果"""
    target_days: float = 0.0
    current_days: float = 0.0
    plan_a: Optional[TimeExtensionPlan] = None
    plan_b: Optional[AddWorkerPlan] = None
    plan_c: Optional[CombinedPlan] = None
    theoretical_min_days: float = 0.0
