# 定年修混合调度 V8

面向检修计划编制、单机组试算与公司多机组人员平衡。只输出测算结果，不发单、不改工单、不改维标、不推送延期通知。输入样本和人员都是合成数据。

**先打开 [V8 验收报告](V8验收报告.html)**，解压后用浏览器打开即可离线筛选。GitHub 页面只展示 HTML 源码。也可以阅读 [验收与选型](验收与选型.md)、[第四轮版本评审](第四轮版本评审.md) 或直接下载 [116 条逐项核查表](evidence/业务约束逐条验收.csv)。

| 想核查什么 | 文件 |
|---|---|
| 旧算法和 V8 同条件比较 | [30 组明细](evidence/同条件对照.csv) · [176 次原始试验索引](evidence/逐次试验.csv) · [复验脚本](check.py) |
| 记忆何时管用 | [59 对试验](evidence/记忆复用.csv) · [输入及代码快照](trials/protocol.json) · [档案](trials/memory) |
| 历史约束和新增规则 | [逐题定位](audit/README.md) · [V8 测试索引](evidence/regression.json) · [小样穷举](穷举核验.md) · [日班对照](evidence/hours.json) |
| 实际排出来的班表 | [双方案](班表示例/两方案演示) · [150 单](班表示例/S150) · [500 单联排](班表示例/J500) · [1000 单联排](班表示例/J1000) · [高炉规模](班表示例/F500) |
| 数据底表和样例 | [单计划](../调度引擎V7/data/定年修数据底表.xlsx) · [联合计划](../调度引擎V7/data/联合调度数据底表.xlsx) · [含历史班组的现场采集表](../调度引擎V7/data/现场回放采集表含历史班组.xlsx) · [合成样例](../调度引擎V7/examples) |

## 调用方式

命令行用 `run.py`，Python 集成从新工作进程的 `from run import solve` 开始。此入口在任何 V7 专项之前将 HiGHS 线程池初始化为 1。若外部程序已在同进程按不同线程数运行 HiGHS，应使用独立的排程工作进程。直接加载底层 `hybrid` 混跑旧版程序会绕开兼容初始化。输入格式和五阶段参数见下文。

## 在 Windows 上复核

保留解压后的同级目录 `调度引擎V7`、`调度引擎V8`、`baseline`。以下命令从本目录执行。建议 64 位 Python 3.13，原测试使用 3.13.1。已准备相同依赖时可直接使用现有解释器。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 verify.py --tests
~~~

- `verify.py --quick` 核对文件摘要、第四轮归档、业务矩阵、双方案和 39 组穷举。
- `verify.py` 还重验两代优胜参照、V8 首案与两个最终方案、变更历史、60/300 秒检查点、分析表、导出和报告。只读已有结果，不重跑长时间搜索。
- `verify.py --tests` 另实跑 V8 的 69 个自动测试。若另需重跑继承的 565 项，在**新的副本**中执行 `python -B -X utf8 audit/run_audit.py`。该脚本会重建自身的带时间戳证明，原始交付摘要将随之变动。
- 默认核查上轮保留的首案、末案和 V8 平衡案。中间改善轨迹只保存了时间、摘要和分数，不能逐张恢复所有中间工序。

## 先看两个管理方案

~~~powershell
python -B -X utf8 run.py examples/两方案演示.json --seconds 3 --strict --out outputs/首次
python -B -X utf8 run.py examples/两方案演示.json --seconds 3 --strict --history outputs/首次/history.json.gz --out outputs/重放
python -B -X utf8 run.py examples/两方案演示.json --seconds 3 --goal people --fixed --strict --out outputs/少用人
~~~

两张必做单分别要 30 和 60 分钟。精调要求三级钳工，复查只要求一级。两人同时开工加上交付和试车，主案在第 120 分钟复机。若允许多用 30 分钟，可由熟悉两项作业的同一人连续施工，第 150 分钟复机，匹配罚分由 2 降为 0。两份计划均逐人验算，管理组自行选用。可把 `--tolerance` 设为 0 检查容差边界。

每次须指定一个新的输出目录。打开 `result.json` 查看 `status`、`business_verified`、`reason`、`primary`、`balanced`、`history` 和 `stats`。若两案相同，`duplicate=true`。CSV 中时间为输入基准上的分钟，区间左闭右开。工种需求只按实际施工岗位统计，人员时间轴和曲线另列交底、等待、转场。未提供规则时不伪造时间轴。导出表的“可建议延期”只含本次未选且通过前置保护的候选。

## 更换输入和目标

~~~powershell
python -B -X utf8 run.py ../调度引擎V7/examples/T01_hours.json --goal overtime --seconds 5 --out outputs/加班
python -B -X utf8 run.py ../调度引擎V7/data/联合调度填写示例.xlsx --form joint --scope company --seconds 20 --out outputs/联合
python -B -X utf8 run.py ../调度引擎V7/examples/forecast.json --mode forecast --out outputs/预测
python -B -X utf8 run.py ../调度引擎V7/examples/gaps.json --mode gaps --seconds 10 --out outputs/缺口
python -B -X utf8 run.py ../调度引擎V7/examples/rescue.json --mode rescue --out outputs/抢修
~~~

| 参数 | 业务含义 |
|---|---|
| `--goal time / people / overtime` | 工期、全期施工去重人数、加班人分钟。主试验只比较工期模式，其余目标执行了功能测试。 |
| `--fixed` | 强制全选清单。未设置时先保 P0 及必要前置，再最大化 P1、P2 数量。固定清单缺人时用缺口专项试算。 |
| `--scope unit / company` | 联合计划按单位自排或统筹借调。比较多套调整建议可用 `--mode company`。 |
| `--tolerance` | 平衡案允许的绝对工期分钟、人数或加班人分钟。只在相同 P1 和 P2 完成数下按软代价选取。 |
| `--history`、`--improve` | 读取历史。完全匹配时复核后直接返回。加后者可继续搜索。输入改变时保留可行部分再全表择优。 |
| `--v7-source` | 与 `--history` 一起提供生成旧档案的原始输入，验证版本、作用范围、摘要和实名班表后再迁移。 |
| `--no-save` | 不写复用档案。档案内有原始业务字段和人员时段，处理现场资料时须在受控目录保存，不要推入公开仓库。 |
| `--external`、`--previous`、`--resources` | 使用外部条件、前版约束和共享设备台账。未开启设备审核时，不作容量保证。 |
| `--decisions`、`--patches` | 当次搭接确认及临时补值，转专用试算入口，保留原业务数据。 |
| `--strict` | 只有明确通过业务验证的排程或无异常的时间轴返回成功。普通预测、推荐或未核验的结果会返回 2 并保留结果文件。 |

**默认退出码不代表业务放行。** 普通专项命令返回 0 只说明计算已完成。短班缺少个人工时参数可形成 `model_only`，不能认定工时合规。资料不全、在施、条件待核等查看 `review` 或 `partial`。只有完整短班模型提供证明才输出 `infeasible`。局部求解失败或超时为 `unknown`，不能据此决定延长停机。已下发计划的变更需要管理组确认。

## V8 的五个阶段

1. [识别历史和初排](hybrid.py)。校验输入、计划与目标。新单按标准项目关联，人员、证书、窗口、依赖或维标变化时释放受影响工单。直接重放也必须全量复验。
2. [短班搜索](短班混合.md) 和 [联合搜索](联合混合.md)。生成多种派工顺序，遗传交叉提供候选，自适应大邻域搜索破坏并修复局部，保留当前较优排班。
3. [短班整数精修](short_exact.py) 与 [联合整数精修](joint_exact.py)。CP-SAT 和 HiGHS MILP 在共享时限内继续改进。大样仅在限制后的邻域择优，联合计划使用可替换的班表列。完整历史命中、时限紧张和专用条件可跳过部分求解阶段。
4. 独立于搜索重新读取输入及工序。核对前置、互斥、人员资质、时段、工时、转场、交底和启用的外部限制。校验器沿用 V7 第四轮，共用实现的风险另用小样穷举和边界反例检查。
5. 在复核通过的候选中给出主方案与容差内平衡方案，列明缺口、明细与建议。缺口、抢修、预测等走原专项入口，不会对每次混合搜索自动附加这些耗时试算。

## 重新计时

若要复刻整套试验，请用独立副本，保留 baseline、相邻 V7 及源码，给 V8 使用全新空的 trials 目录。依次运行 `reference.py`、`race.py`、`hours.py`、`compare.py`、`publish8.py`。每步成功后才开始下一步。原机器通过处理器、依赖版本和样本摘要的一致性检查，固定逻辑核 6。不同机器可重验现有证据，但直接把新计时写入同一协议会被拒绝。测试在任务间检查 `PAUSE` 文件，已有相同版本的结果可以继续使用。

**阅读范围**　官方 30 组为冷启动。另有原输入重放、条件变化、V7 迁移及补配的冷启动对照。相同预算指相同决策时限，每组算法允许提前结束。限时后保存结果和退出仍可能耗时。报告不把比较中的胜出次数当作最优性证明。
