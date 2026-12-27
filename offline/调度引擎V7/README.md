# 定年修自动排程 V7

第四轮新增[八项整改及复验说明](docs/四轮验收与现场接入.md)。本地隔离验收可执行 `python -B -X utf8 -m tools.full_review --out outputs/check-01`，使用未被占用的新目录。旧版解除搭接须补授权名单，试验抢修权重需选择 `rescue_profile="trial"`。历史报告保留当时的验收范围。

第三轮新增 [共享施工资源](docs/共享施工资源.md)、[临时调入与补交底](docs/临时调入与补交底.md) 和 [生产、物流、能介约束交换](docs/外部约束交换.md)。[三项接入和复验指南](docs/三轮接入与复验.md) 列出输入、结果状态与命令。旧版个人排程默认保留，未配置的施工设备及外部条件须另核。

当前入口与验收口径见 [二轮整改与复验](docs/二轮整改与复验.md) 和 [调度保护、搜索及复验说明](docs/调度保护与复验.md)。保留的历史 HTML 和 results 为生成时的存档，复验请在独立副本运行 `python -B -X utf8 run.py --accept`。

## 扩容复验

[原 22 项和千单实测](扩容复验.html) · [逐条追踪表](docs/原22项逐条复核.md) · [记忆排程与复跑](docs/记忆排程与复算.md) · [现场采集说明](docs/现场回放采集.md)

原 22 项部分覆盖中有 15 项进入样例覆盖。第 11、18、67、68、77、87、113 题还需补现场资料、接口或处理分支。验收命令会复核已保存的扩容证据，长测不必重新跑。默认试算不会写回任何业务系统。

- 双击 `复算记忆V7.cmd` 运行独立历史生成、相同输入重验和下一次定修双路对照，结果写入 results/trials。
- 另有[履历偏好对照](docs/履历权重对照.md)、[搭接变更和版本留档](docs/搭接变更留档.md)、[四机组共池](docs/共享池实测.md)和[增援人时](docs/跨机组增援与工期对照.md)。
- 原 150、400 单限时探索与下文方法报告保留为首轮基线。500、1000 单扩展结果见上方复验页，分开列出单作业面遗传搜索、全员共享试排和按班组分区构造。

[打开验收报告](验收报告.html)　·　[逐题检查与遗留项](docs/V7逐项核查.md)　·　[填表说明](docs/底表说明.md)　·　[算法实测及实施方案](docs/算法结论与实施方案.md)

这是独立的离线试算版本。输入来自本地 Excel 或 JSON，输出为新文件。示例均为合成数据，不自动下发、不改原计划、不占用人员。V6 无须启动。完整业务范围见[最终业务需求](docs/定年修自动排程-最终业务需求.md)。

## 先看三组业务结果

- [6 单最早复机与综合方案](results/demo/T01_hours.html)和[固定清单最少人数](results/demo/T01_people.html)分别回答什么时候可以复机、最少需要几人。这两份都使用同一组合成工时规则复核。缺工时时对比[错误输入](results/demo/T01_invalid.html)与[临时补值后](results/demo/T01_patch.html)，确认补值没有写回。
- [150 单分层演示](docs/T03分层.md)比较先保必做、再加优先、全部做完分别需补多少人，原人员不变时原日历和加班日历各需延长多久。另有[随机规模实测](results/scale/规模试验.md)，两组数据不同。
- [两机组借人建议](results/demo/company.json)、[30 单联合示范](docs/T02联合.md)、[8 天年修及并发压力样例](docs/大规模样例.md)检查借人、交接和资源冲突。大例验证已有班表与构造能力，不能用作全局优化速度承诺。

## 在本机运行

在本目录打开 PowerShell。此次验证用 Python 3.13.1、SciPy 1.18.0、NumPy 2.5.1 和 openpyxl 3.1.5。已安装相应库时直接运行。换机缺库可在独立虚拟环境执行 `python -m pip install -r requirements.txt`。查看本次实测版本以 [acceptance.json](results/acceptance.json) 为准。

```powershell
python -B -X utf8 run.py --accept
python -B -X utf8 run.py "data/T01填写示例.xlsx"
python -B -X utf8 run.py "data/联合调度填写示例.xlsx" --mode company
python -B -X utf8 run.py examples/T01_invalid.json --patches examples/T01_patch.json
python -B -X utf8 run.py examples/T02_joint.json --mode alternatives
```

双击 `验收V7.cmd` 可重跑第一条命令。验收重新生成内置结果，会替换本目录下的验收报告和 results/demo 中的示例输出。个人试算默认到 results/trials，也可用 `--out 新目录`。同名试算再次执行会覆盖其上次输出。请保留原输入和需留存的结果副本。输入文件与已确认的业务记录保持只读。

**复跑边界**　验收命令重跑所有自动化测试、60 例穷举和多场景演示，复核保存的 85 份比较排程、限时最终表和大规模样例。不会重新等待 5 分钟。最新状态以 results/acceptance.json 为准，只有 status 为 passed 且退出码为 0 才表示本轮软件验收通过。普通试算返回 2 时先看异常、部分结果或未判定原因。返回 0 表示计算完成，仍应核对各子情景的状态与适用范围。

## 按需选择入口

| 命令中 --mode 的值 | 样例输入 | 用途 |
|---|---|---|
| select（默认） | [短班空表](data/定年修数据底表.xlsx) · [填写示例](data/T01填写示例.xlsx) | 固定窗口和可用人力，先必做和前置、再 P1、再 P2，最后看复机和履历 |
| time / people / overtime | [含工时复核的短班样例](examples/T01_hours.json) | 固定全部委托单，分别最早复机、最少去重人数或最少加班。主目标容差取 tolerances 下的同名参数，人数用人，其余用分钟 |
| gaps | [分层缺口](examples/gaps.json) | 三层测算。上限只约束本次模拟，缺资质或不可行时不能将缺口记为零 |
| dispatch / unit | [联合空表](data/联合调度数据底表.xlsx) · [填写示例](data/联合调度填写示例.xlsx) | 公司统筹或单位自排，支持一个或多个机组，实名时间轴、交底、换人、中断、待命和转场 |
| company | [联合场景](examples/dispatch.json) | 两种范围对照，另列可调整日修、机组移时、延长建议。指定 proposals 及 extensions 枚举分钟数，计划可设 locked、offset_range、max_extend、allowed_windows、key_unit |
| alternatives | [联合场景](examples/T02_joint.json) | 在候选范围比较主案和综合案。objective 可用 time、people、overtime，tolerance 按主目标单位，attempts 为候选数，soft_weights 为综合方案权重 |
| defer | [暂缓 E 单](examples/defer.json) | 更改 defer 数组另做一次测算。整单前置、已锁定和在施保护优先 |
| timeline | [个人事件](examples/timeline.json) | [独立工时复核](docs/人员时间轴.md)，含滚动工时、显式待命、转场和班次 |
| forecast | [计划、实单及履历](examples/forecast.json) | [预测及移期](docs/预测与履历.md)。扫码不推算个人工时 |
| rescue | [抢修需求](examples/rescue.json) | [抢修推荐](docs/抢修推荐.md)，只查询可用人员、可用至何时和后续影响 |

不同入口的时钟不得混用。短班从停机起算，联合计划及事件用统一绝对分钟，预测按日期和工作日历。时长、节点、人数和有效证件以输入为准。实际交底只录一次，提前准备不得再占停机。资格暂以 trades 确认的工种和等级为准，JSON 可通过 validity 收窄有效时段。三个工时上限与休息参数、转场及惩罚值是试验设定，不能据此发布正式排班。

JSON 的跨单依赖 node 可传结束节点整数，或传 "final" 等整单所有终点。联合订单可填 briefing 分钟，或仅标记 has_briefing 为 true，使用 30 分钟。也可将维标首道交底显式标为 kind="briefing"，须没有独立前置。若已经填写分钟数，两个来源必须一致。

短班入口不处理分段接替、跨设备及集中交底。联合入口按工种和班组派人，不能证明人员全局最少。短班大规模通过内存保护改用快速搜索，`--engine exact` 仅适合小场景，`--engine ga` 和 `--engine sgs` 显式指定启发式方法。`--seconds` 限制每轮整数求解或多起点的整体搜索。联合构造在工序、试排时段与轮次间检查预算，输入、原始数据复核和导出仍需时间。固定范围未找到可行排程时，请区分 unknown 和 infeasible。

## 从头重建实验

下列命令会覆盖对应示例证据。两项限时试验此次是并行运行的，按顺序复跑约需十分钟。时间、候选数量和个别同分方案受机器及进程负载影响。原始算法报告保留首轮记录，重跑后查验收页和 JSON。

```powershell
python -B -X utf8 -m tools.compare --out results/baseline --seconds 15
python -B -X utf8 -m tools.scale_probe
python -B -X utf8 -m tools.timed T03
python -B -X utf8 -m tools.timed T04
python -B -X utf8 -m tools.tiered_scale
python -B -X utf8 -m tools.extended_cases
python -B -X utf8 run.py --accept
```

## 文件与验收依据

- [论文与行业案例](docs/行业案例与论文.md) · [算法候选及研究设计](docs/V7方法与试验设计.md) · [工具与验收方法](docs/交叉验收工具与方法.md)
- [V6 核对 1–40](docs/核对表-001-040.md) · [41–80](docs/核对表-041-080.md) · [81–113](docs/核对表-081-113.md)。访谈原件在同级调度引擎V6/docs 下，V7 运行不需要 V6。单独复制 V7 后，旧问答和旧源码的相对链接需保留相邻目录方可打开。
- [测试日志](results/tests.txt) · [逐条筛选 CSV](results/逐项核查.csv) · [交付文件校验值](results/manifest.sha256)。校验值清单覆盖交付文件，不包含自身、缓存、构建中间文件与个人试算。
- 新增现场规则时，先在 tests 新增一组合法和非法对照，再改模型与独立校验，维护 tools/coverage_map.py 的代表性证据，最后重跑验收。
