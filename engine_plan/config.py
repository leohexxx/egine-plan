"""
调度引擎 V6 配置中心

将所有硬编码的魔法数字统一管理，支持通过环境变量覆盖。
"""

# ============================================================
# 适应度函数惩罚系数
# ============================================================

# 过载惩罚（阶梯式）：利用率为 V5 硬约束，≤100%
# 台阶1: 轻微过载 1.0-1.1 → 警告性惩罚（允许少量超额）
# 台阶2: 中度过载 1.1-1.2 → 线性惩罚
# 台阶3: 严重过载 >1.2 → 重罚
P_OVERLOAD_MILD      = 500.0     # 轻微过载 (1.0-1.1) 惩罚/%
P_OVERLOAD_MODERATE  = 5000.0    # 中度过载 (1.1-1.2) 惩罚/%
P_OVERLOAD_SEVERE    = 50000.0   # 严重过载 (>1.2) 重罚/%

# 超工期惩罚（min_people 用）
P_OVERDUE            = 10000.0   # 每超出1小时的惩罚

# 软约束惩罚（分层优先级，而非统一4.0）
P_CROSS_DAY          = 8.0       # 跨天惩罚 (每道跨天工序) — 优先级最高
P_IDLE_TIME          = 3.0       # 人员空闲时间惩罚 (每小时)
P_ZONE_UNFAMILIAR    = 4.0       # 作业区不熟悉惩罚 (每单位不熟悉度)
P_ZONE_SWITCH        = 3.0       # 跨作业区切换惩罚 (每次)
P_PROJECT_GAP        = 2.0       # 项目插空惩罚 (每次被插入)
P_TEAM_SWITCH        = 0.0       # 班组切换惩罚 (切换项目是正常操作,不罚)

# ============================================================
# 解码器参数
# ============================================================

# 全局就绪队列优先级
CONTINUITY_BOOST     = 150       # 连续性加分（同一项目后继工序）
STARVATION_BOOST     = 200       # 🆕 V6修复: 饥饿加分 < 连续性加分
                                # 原值500 > 100导致饥饿工序打断高优先级流水线
STARVATION_RATIO     = 0.10      # 饥饿触发阈值（队列中积压比例）
STARVATION_GEN_GAP   = 20        # 饥饿检查间隔（代数）

# 死锁检测
DEADLOCK_THRESHOLD_FACTOR = 5    # 死锁阈值 = total_steps × 此因子

# 解码迭代上限
MAX_ITERATIONS_FACTOR = 2000     # max_iterations = total_steps × 此因子

# ============================================================
# GA 参数默认值
# ============================================================
GA_POP_SIZE          = 80
GA_MAX_GENS          = 100
GA_CROSSOVER_RATE    = 0.8
GA_MUTATION_RATE     = 0.1
GA_ELITE_RATIO       = 0.1
GA_EARLY_STOP_GENS   = 40
GA_SEED_RATIO        = 0.3

# GA 并行评估
GA_PARALLEL_MIN_POP  = 16         # 种群 ≥ 此值启用多进程
GA_PARALLEL_MAX_WORKERS = 8

# GA 缓存
GA_DECODE_CACHE_MAX  = 5000       # 解码缓存上限
GA_DECODE_CACHE_EVICT = 0.25      # 达到上限时淘汰比例

# GA 多样化
GA_IMMIGRATION_RATIO = 0.1        # 早熟时注入随机个体比例
GA_IMMIGRATION_TRIGGER = 0.5      # early_stop_gens 达到此比例触发注入

# ============================================================
# MIN_PEOPLE 求解器参数
# ============================================================
MP_MAX_ITERATIONS    = 10
MP_CONVERGENCE_TOL   = 0.05       # 5% 容差
MP_INITIAL_BUFFER    = 1.10       # 初始估计缓冲系数
MP_STAGNATION_LIMIT  = 3          # 停滞检测：连续N次无改善则停止
MP_REDUCE_RATIO      = 1.3        # 大步缩减触发阈值（目标/实际 > 此值）
MP_REDUCE_DAMPING    = 0.9        # 大步缩减阻尼系数

# Min People 虚拟人员
MP_VIRTUAL_FAMILIARITY = 0.0      # 🆕 V6修复: 虚拟人员熟悉度 0%（原 10% 过于乐观）

# ============================================================
# 工作日历
# ============================================================
DEFAULT_DAILY_HOURS  = 8.0        # 默认每天工作小时
MAX_DAILY_HOURS      = 12.0       # 单人每天允许工作的业务上限
DEFAULT_STEP_DURATION_HOURS = 1.0 # 工序时长无效时的继续运行兜底值
CALENDAR_TOTAL_DAYS  = 500        # 预构建日历区间覆盖天数
CALENDAR_DEFAULT_CONFIG = {
    "default": {
        "Monday":    [["08:00", "12:00"], ["14:00", "18:00"]],
        "Tuesday":   [["08:00", "12:00"], ["14:00", "18:00"]],
        "Wednesday": [["08:00", "12:00"], ["14:00", "18:00"]],
        "Thursday":  [["08:00", "12:00"], ["14:00", "18:00"]],
        "Friday":    [["08:00", "12:00"], ["14:00", "18:00"]],
        "Saturday":  [],
        "Sunday":    [],
    },
    "overtime_threshold": 4,
    "overrides": {},
}

# ============================================================
# 数据文件
# ============================================================
DEFAULT_PROJ_FILE = "测试数据_项目_v2.xlsx"
DEFAULT_WORKER_FILE = "测试数据_人员.xlsx"
DEFAULT_BASE_DATE = "2026-06-19"
