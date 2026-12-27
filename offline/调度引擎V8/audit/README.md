# V7 第四轮业务规则继承复验

本轮使用 845 份文件的相邻 V7 快照。全量软件回归 **565 项通过**，原 113 个题号中的 **116 条业务规则均有通过的样例**。第 2、15、23 题分别保留 a、b 两问。

**本报告只核验 V7 继承逻辑。** V8 的调度入口、不同求解器的决策质量和执行耗时须另行测试。数据全部为合成样例，未连接生产服务，未取得现场人员或生产实绩签收。

[逐条筛选表](rules.csv) · [测试目录与证据](evidence.json) · [补充用例映射](supplement.json) · [第四轮口径](../../调度引擎V7/docs/四轮验收与现场接入.md)

## 做了哪些复验

- 在临时副本执行 V7 的全量验收、演示及归档回放，退出码为 0，核对 780 条产物摘要。运行前后逐文件比对，V7 源目录保持不变。
- 直接调用原问题索引和最终生效的覆盖映射，包含原 22 项扩容修订。核查题号顺序、实现模块、类名、方法和真实回归日志。共 100 个不同代表用例，其中 11 个对应多条规则。
- 再单独执行这 100 个代表用例及 351 个额外相关用例，共 451 个不同方法，均通过。包含第四轮 31 个新增专项方法。这些用例已经计入全量回归，不能再次相加。
- 原验收另含 60 个小样穷举和 85 条历史对照回放。本轮检查 T03、T04 的工时和硬条件，未重跑两个 300 秒长测，历史用时不作当前机器性能结论。
- 在原测试以外，另跑下表 11 组正反例。各组均实际调用对应的 V7 函数并断言结果。

## 独立正反例

| 编号 | 涉及题号 | 条件 | 正例 | 反例 |
|---|---|---|---|---|
| C01 | 11、13 | 本次解除权限 | 有权人员解除后，去掉决定再算仍有原依赖 | 空授权名单加自报授权、错版本均拒绝 |
| C02 | 67、81 | 日修后继期限 | 允许至第 660 分钟时整链衔接 | 后继期限缩至第 659 分钟时不建议移动 |
| C03 | 68、82、103 | 抢修延时审批边界 | 准许延长 30 分钟时给出评估并等待确认 | 只允许 29 分钟时不报告为可行延时 |
| C04 | 17、20、74、75、76、77、108 | 证书有效期 | 高履历人员证书覆盖至第 600 分钟时合格 | 证书早失效 1 分钟时拒绝该人员，报告缺 1 名焊工 |
| C05 | 82、83 | 外部限制版本 | 新版本确认后允许延长 30 分钟 | 待核版本不能解除原有零延长限制 |
| C06 | 18、19、71、72、78、79、80 | 实际扫码归属 | 两天重复扫码，个人 1 人次 2 人天，转组前后各 1 人天 | 第二个扫码日无归属记录时拒绝归集 |
| C07 | 84、85、90 | 开单日期独立枚举 | 470 个停机日逐一核对前 8 个工作日和上周四，另核年修跨闰月 | 同日既休假又调休上班时拒绝 |
| C08 | 87、91、92 | 长短修重合 | 完整覆盖且逐单确认可承接 | 锁定单不能被转入并直接派工 |
| C09 | 25、28、31、99、100 | 旧解受新约束复核 | 原夜班 90 分钟完整复验后可复用 | 禁夜，或连续上限、滚动上限任一改为 89 分钟时均不能返回历史班表 |
| C10 | 25、26、27、66 | 连续休息边界 | 两段各 60 分钟，中间休满 480 分钟可以重新计时 | 只休息 479 分钟不得清零 |
| C11 | 4、7、8、10、104 | 前置完成节点 | 原计划的复装在焊接结束后开工 | 复装提前一个时间步长会被前置检查拦截 |

## 仍需核实的范围

| 范围 | 本次核实到哪里 | 仍需的现场证据 |
|---|---|---|
| 搭接权限与长效修订 | 缺授权和错版本被拒绝，模拟发布与外部发布记录分离 | 真实授权快照和审批发布接口的身份、时效、撤销记录 |
| 日修与抢修 | 整单依赖、在施保护、延长授权和硬资质 | 实际剩余工时、确认人、人员占用及调用记录。未判定不能报零缺口 |
| 履历和工时 | 扫码参与、跨组归属、试验评分、班次和休息 | 实际调组历史、日历、资质有效期和推荐反馈。扫码不能自动推算个人施工工时 |
| 长短修与外部约束 | 合成移期、项目承接、前后版本和本地回环服务 | 厂部确认、真实完工日期、生产、物流、能介接口联调和断线恢复 |
| 共享设备与临时补交底 | 明示设备台账和已有准备时间的复核 | 实际吊运范围、预约、转场和现场交底记录，未声明的范围仍待核 |
| 排班复用与规模 | 历史试排重新验算、坏记录拒收、原有压力样本回放 | 同条件真实人工排班、执行实绩、V8 新入口另测及现场时效门槛 |

## 复跑

从当前 audit 目录运行。需相邻的第四轮 V7 完整目录，包括历史 results。只放 Python 文件无法回放归档。运行使用当前解释器，依赖见 [V7 依赖清单](../../调度引擎V7/requirements.txt)。可省略处理器参数。

~~~powershell
python -B -X utf8 run_audit.py --cpu 2
~~~

脚本在系统临时目录执行 tools.full_review --replay-only，后者调用 run.py --accept。完成后清理副本，只重建本页、CSV 和 JSON。任何断言失败均以非零退出，须查看错误，不能将上次成功证据当成本轮结果。

记录时间为 2026-12-27T15:17:03+08:00，本次全量验收及回放耗时 98.61 秒。其后另做的专项复跑和独立断言不包含在这个时间内。

## 逐条证据

各行均为样例通过。代表用例及一项补充用例可直接跳转到 V7 代码。其余用例全名、行号与复跑标记见 CSV 和 JSON。未标 C 编号的条目采用原项目回归和专项复跑验证。

### 计划、维标与委托搭接

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 1 | [按已确认计划和实际委托单测算](../../调度引擎V7/planner/forecast.py)  | [q01_read_only_confirmed_plan](../../调度引擎V7/tests/test_forecast.py#L41) | [q91_order_identity_retained_during_move](../../调度引擎V7/tests/test_forecast.py#L208)（共 3 项） | 正式计划和移期试算分列，保留最新单据，未接审批系统。 |
| 2a | [按停机窗口及当次项目优先级选单](../../调度引擎V7/planner/service.py)  | [optimize_against_all_legal_schedules](../../调度引擎V7/tests/test_oracle.py#L70) | [q23b_exchange_long_p1_recheck_and_opt_out](../../调度引擎V7/tests/test_round2_joint.py#L36)（共 3 项） | 在短班可穷举案例中按停机窗口验证入选单及优先级。 |
| 2b | [区分机组、计划号和委托单](../../调度引擎V7/planner/forecast.py)  | [q02_unique_ids_and_units](../../调度引擎V7/tests/test_forecast.py#L52) | [q03_versioned_standard_and_duplicate_rejection](../../调度引擎V7/tests/test_forecast.py#L61)（共 2 项） | 校验计划号唯一、委托单与机组一致，单量按次分开。 |
| 3 | [委托单引用指定设备的维标](../../调度引擎V7/planner/source.py)  | [q03_version_equipment_binding](../../调度引擎V7/tests/test_source.py#L26) | [q03_versioned_standard_and_duplicate_rejection](../../调度引擎V7/tests/test_forecast.py#L61)（共 3 项） | 从导出库按设备、机组、标准号和有效期选版。错设备、重号和重叠版本拦截。提供维标版本、有效日期和设备对应表。已支持离线导入，实时版本库接口另接。 |
| 4 | [固定维标的工种、人数与时长](../../调度引擎V7/planner/verify.py) C11 | [wrong_headcount_unknown_worker_and_artificial_wait_crew](../../调度引擎V7/tests/test_verify.py#L110) | [non_grid_duration_is_never_silently_shortened](../../调度引擎V7/tests/test_solver_audit.py#L78)（共 3 项） | 复核工种和人数，错误人数或无人等待派人被拒绝，工时按原维标。 |
| 5 | [同起点工序可并行](../../调度引擎V7/planner/dispatch.py)  | [q09_t02_join_and_two_orders](../../调度引擎V7/tests/test_joint.py#L50) | [all_outgoing_steps_wait_for_last_incoming](../../调度引擎V7/tests/test_verify.py#L49)（共 2 项） | 同起点可并行，人员能否兼用另查时间轴。 |
| 6 | [同一终点须等待全部入边](../../调度引擎V7/planner/verify.py)  | [all_outgoing_steps_wait_for_last_incoming](../../调度引擎V7/tests/test_verify.py#L49) | [q09_t02_join_and_two_orders](../../调度引擎V7/tests/test_joint.py#L50)（共 2 项） | 多入边取最晚完工，任何出边提前都会报错。 |
| 7 | [不同单之间遵守硬性先后](../../调度引擎V7/planner/dispatch.py) C11 | [dependency_and_mutex](../../调度引擎V7/tests/test_dispatch.py#L98) | [precedence_omission_is_not_a_free_start](../../调度引擎V7/tests/test_solver_audit.py#L71)（共 3 项） | 按跨委托单前置节点核时，逆序反例被拒。 |
| 8 | [用指定节点或最终汇合表达搭接](../../调度引擎V7/planner/intake.py) C11 | [final_waits_all_ends](../../调度引擎V7/tests/test_entry.py#L17) | [final_predecessor_with_two_completed_terminals](../../调度引擎V7/tests/test_short_regressions.py#L166)（共 2 项） | 节点可指定整数，JSON 的 final 取全部终点，最大编号先结束也不能提前开工。 |
| 9 | [一个节点可同时依赖多张单](../../调度引擎V7/planner/dispatch.py)  | [q09_t02_join_and_two_orders](../../调度引擎V7/tests/test_joint.py#L50) | [join_and_multiple_required_predecessors](../../调度引擎V7/tests/test_intake.py#L23)（共 2 项） | 同一节点同时等待两单前置和内部汇合。 |
| 10 | [同一起点的全部出边受搭接约束](../../调度引擎V7/planner/verify.py) C11 | [all_outgoing_steps_wait_for_last_incoming](../../调度引擎V7/tests/test_verify.py#L49) | [join_does_not_require_whole_predecessor_finished](../../调度引擎V7/tests/test_verify.py#L46)（共 3 项） | 搭接检查覆盖同一节点的全部出边，未缩小为单一工序。 |
| 11 | [维标搭接与本次调整分开保存](../../调度引擎V7/planner/change_log.py) C01 | [q11_revision_lifecycle_and_later_binding](../../调度引擎V7/tests/test_four_rules.py#L52) | [preview_and_plan_scope](../../调度引擎V7/tests/test_change_log.py#L45)（共 14 项） | 按角色验证当次新增与解除。模拟新增申请、驳回、批准、发布及新版本引用，检查错误前置与循环。待接正式授权名单、维标审批和发布记录。模拟发布不写入正式库。 |
| 12 | [同计划同标准项目不得重复开单](../../调度引擎V7/planner/intake.py)  | [duplicate_standard_step_and_self_loop](../../调度引擎V7/tests/test_intake.py#L101) | [q03_versioned_standard_and_duplicate_rejection](../../调度引擎V7/tests/test_forecast.py#L61)（共 2 项） | 同计划标准项目重复引用触发异常。 |
| 13 | [前置单缺失时提示点检员确认](../../调度引擎V7/planner/service.py) C01 | [one_use_link](../../调度引擎V7/tests/test_service.py#L84) | [q11_missing_prerequisite_never_auto_removed](../../调度引擎V7/tests/test_source.py#L100)（共 3 项） | 保留、仅当次解除、申请修订分别处理，永久修订仍归业务系统。 |
| 14 | [已提前完成的整单或部分工序不再排](../../调度引擎V7/planner/service.py)  | [pre_completed](../../调度引擎V7/tests/test_coordination.py#L25) | [completed_work_is_archived_instead_of_redispatched](../../调度引擎V7/tests/test_dispatch_regressions.py#L66)（共 3 项） | 明确标注已提前完成的整单和工序不再占用本次短班窗口，保留原始输入。 |
| 15a | [准备工作提前量不设统一时长](../../调度引擎V7/planner/service.py)  | [pre_completed](../../调度引擎V7/tests/test_coordination.py#L25) | [q14_q15b_keep_unfinished_steps_and_original_input](../../调度引擎V7/tests/test_round2_joint.py#L11)（共 3 项） | 输入给定准备工时，已完成时不再统一追加提前量。 |
| 15b | [停机前准备时间不计入停机](../../调度引擎V7/planner/service.py)  | [pre_completed](../../调度引擎V7/tests/test_coordination.py#L25) | [q15b_completed_preparation_and_explicit_briefing_share_one_order](../../调度引擎V7/tests/test_briefing_scope.py#L43)（共 4 项） | 已完成的 120 分钟准备工作不延长停机窗口，仍保留当次处理记录。 |

### 人员资格、履历与项目取舍

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 16 | [单机组使用净可用人员，公司占用只扣一次](../../调度引擎V7/planner/source.py)  | [q16_net_calendar_union](../../调度引擎V7/tests/test_source.py#L119) | [q16_occupation_requires_clock_and_identity](../../调度引擎V7/tests/test_source.py#L146)（共 3 项） | 净名单和全量名单分开。占用取并集，另计实际工时。前序地点缺失提示核实，补齐后再验。需人号、占用起止、是否计工、前后地点。未知占用不会自动推断，净名单须明确口径。 |
| 17 | [按工序岗位从可用库实名选人](../../调度引擎V7/planner/dispatch.py) C04 | [concurrent_crew_and_grade](../../调度引擎V7/tests/test_dispatch.py#L78) | [certificates_must_cover_whole_step_and_order](../../调度引擎V7/tests/test_dispatch_regressions.py#L44)（共 3 项） | 按工序工种人数和指定等级组合实名派人，反例拒绝降级。 |
| 18 | [允许跨班组选人并保留班组经验](../../调度引擎V7/planner/experience.py) C06 | [q18_memory_matches_regular_and_replays](../../调度引擎V7/tests/test_four_people.py#L74) | [q18_q77_default_unchanged](../../调度引擎V7/tests/test_experience.py#L25)（共 15 项） | 历史班组表按扫码日期核算人次和人天，缺历史显示提示。次数、天数和跨组偏好在常规与记忆搜索回放中核对。待核历史调组、扫码和标准号。缺失归属按当前组暂计并标记，未作现场标定。 |
| 19 | [扫码只证明参加过委托单](../../调度引擎V7/planner/forecast.py) C06 | [q19_phone_lookup_and_unknown_order](../../调度引擎V7/tests/test_forecast.py#L291) | [q18_scan_to_team_and_dispatch](../../调度引擎V7/tests/test_source.py#L155)（共 3 项） | 手机号或人员号关联委托单和标准项目，身份矛盾或未知单号报错。 |
| 20 | [多证可换岗，同一时段只占一个岗位](../../调度引擎V7/planner/rescue.py) C04 | [grade_slot_and_multitrade_matching](../../调度引擎V7/tests/test_rescue.py#L63) | [grades_and_multi_trade](../../调度引擎V7/tests/test_verify.py#L93)（共 3 项） | 多证人员承担稀缺岗位，多工种同一时刻按不同人员匹配。 |
| 21 | [合格为先，主工种适度优先，保护稀缺人选](../../调度引擎V7/planner/joint_support.py)  | [q21_prior_work_keeps_sole_welder_available_for_next_plan](../../调度引擎V7/tests/test_joint_support.py#L52) | [q21_only_welder_is_protected_across_roles](../../调度引擎V7/tests/test_joint_support.py#L34)（共 3 项） | 同岗及跨机组示例保护唯一合格焊工，主工种偏好不能挤掉必需资质。需主工种、多证有效期、岗位和特殊等级要求。给定小样验证资格及稀缺人员保护，未证明公司范围组合最优。 |
| 22 | [按本次委托单优先级选择项目](../../调度引擎V7/planner/exact.py)  | [optimize_against_all_legal_schedules](../../调度引擎V7/tests/test_oracle.py#L70) | [q23b_exchange_long_p1_recheck_and_opt_out](../../调度引擎V7/tests/test_round2_joint.py#L36)（共 3 项） | 按本次委托单优先级选单，小例与独立穷举对比。 |
| 23a | [委托单分必做、优先、允许延期三级](../../调度引擎V7/planner/intake.py)  | [optimize_against_all_legal_schedules](../../调度引擎V7/tests/test_oracle.py#L70) | [fixed_preserves_reported_priority](../../调度引擎V7/tests/test_solver_audit.py#L38)（共 3 项） | 对照包含三级优先级的入选组合，优先级随本次委托单输入。 |
| 23b | [P0 保底，再依次最大化 P1 与 P2 完成数](../../调度引擎V7/planner/exact.py)  | [optimize_against_all_legal_schedules](../../调度引擎V7/tests/test_oracle.py#L70) | [q23b_exchange_long_p1_recheck_and_opt_out](../../调度引擎V7/tests/test_round2_joint.py#L36)（共 3 项） | 短班模型先保必做再逐级优化，未将低优先级数量折算补偿高优先级。 |

### 工时、休息、夜班与班次

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 24 | [正常工作时间可按检修单位配置](../../调度引擎V7/planner/timeline.py)  | [eligible_shift_with_least_overtime](../../调度引擎V7/tests/test_timeline.py#L119) | [q24_separate_lunch_and_personal_override](../../调度引擎V7/tests/test_calendar_and_crew_policy.py#L39)（共 4 项） | 单位正常班、午休和个人覆盖按实际日历核对，另测弹性班次及抢修窗口。未连接考勤或人事系统。 |
| 25 | [单轮累计工作上限可配且绝不能连干 24 小时](../../调度引擎V7/planner/timeline.py) C09 C10 | [maximum_below_day](../../调度引擎V7/tests/test_timeline.py#L73) | [missing_rules_never_authorize_full_day_or_ignore_night_ban](../../调度引擎V7/tests/test_short_regressions.py#L52)（共 3 项） | 单轮上限须小于 1440 分钟，独立于滚动窗口。 |
| 26 | [达到最短有效连续休息时间才重置](../../调度引擎V7/planner/timeline.py) C10 | [rest_must_be_effective](../../调度引擎V7/tests/test_timeline.py#L62) | [short_breaks_never_pool](../../调度引擎V7/tests/test_timeline.py#L54)（共 3 项） | 满足有效连续休息才重置，明确不可用时段单独核实。 |
| 27 | [短休暂停累计，不清零](../../调度引擎V7/planner/timeline.py) C10 | [short_breaks_never_pool](../../调度引擎V7/tests/test_timeline.py#L54) | [rest_must_be_effective](../../调度引擎V7/tests/test_timeline.py#L62)（共 3 项） | 短休不算施工，也不能拼接为一次有效休息。 |
| 28 | [校验滚动 24 小时累计工作量](../../调度引擎V7/planner/timeline.py) C09 | [rolling_against_minute_oracle](../../调度引擎V7/tests/test_timeline.py#L99) | [q28_rolling_cap_includes_travel](../../调度引擎V7/tests/test_extended.py#L84)（共 3 项） | 滚动累计与逐分钟独立计算对照，跨零点不清零。 |
| 29 | [加班须落在当次允许时段](../../调度引擎V7/planner/timeline.py)  | [rows_origin_and_missing_rules](../../调度引擎V7/tests/test_timeline.py#L234) | [q29_no_implicit_grants_or_limit_relaxation](../../调度引擎V7/tests/test_calendar_and_crew_policy.py#L106)（共 6 项） | 核对正常班次外的人员及计划级加班授权，越界报错。 |
| 30 | [可选最短工期或按期最少加班，比较两案](../../调度引擎V7/planner/joint_support.py)  | [q30_time_and_overtime_comparable_roster_and_original_windows](../../调度引擎V7/tests/test_joint_support.py#L78) | [q30_overtime_on_transfer_and_plan_permission](../../调度引擎V7/tests/test_joint_support.py#L96)（共 3 项） | 固定同一人选和窗口，最短总跨度 150 分钟、加班 60 分钟，最少加班案 240 分钟、加班为零。需自然班、允许加班时段及实际停机窗口。整道对照限 24 工序、40 人，另有 240 工序分段换人启发式对照，两个目标可能同解。 |
| 31 | [计划级夜间施工开关](../../调度引擎V7/planner/dispatch.py) C09 | [night_and_wait](../../调度引擎V7/tests/test_dispatch.py#L116) | [ban_without_night_windows_cannot_be_bypassed_by_omitting_normal](../../调度引擎V7/tests/test_memory_hours_regressions.py#L25)（共 3 项） | 按计划禁止或开放夜间施工，纯工艺等待可跨夜。 |
| 32 | [正常夜班与加班分别计时](../../调度引擎V7/planner/timeline.py)  | [overtime_and_night_are_independent](../../调度引擎V7/tests/test_timeline.py#L133) | [eligible_shift_with_least_overtime](../../调度引擎V7/tests/test_timeline.py#L119)（共 3 项） | 夜间工作与加班分别归集，两者重叠不重复增加总工时。 |
| 33 | [指定白夜班与自动选班并存](../../调度引擎V7/planner/timeline.py)  | [eligible_shift_with_least_overtime](../../调度引擎V7/tests/test_timeline.py#L119) | [fixed_and_auto_shifts_use_one_calendar_for_all_tasks](../../调度引擎V7/tests/test_short_regressions.py#L129)（共 3 项） | 允许指定班次，未指定时从符合条件的模板中择优。 |
| 34 | [两班或三班模板可按施工需求调节](../../调度引擎V7/planner/timeline.py)  | [q34_two_shifts_and_hard_boundaries](../../调度引擎V7/tests/test_joint_policy.py#L83) | [q34_shift_translation_with_lunch](../../调度引擎V7/tests/test_joint_policy.py#L69)（共 3 项） | 班次可按授权步长提前或延后，保留午休。验证固定班、换班到场与请假。需各单位模板、可调幅度和固定班人员。按模板整体平移，不独立拉伸各段。 |

### 施工连续性、调动与设备

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 35 | [工序中断与中途换人分别控制](../../调度引擎V7/planner/dispatch.py)  | [no_split_individual_relief](../../调度引擎V7/tests/test_dispatch.py#L51) | [q36_default_split_and_replace](../../调度引擎V7/tests/test_joint_policy.py#L120)（共 3 项） | 不可中断工序可无缝换人，禁换开关独立校验。 |
| 36 | [两个开关缺省允许，纯工艺等待连续且不占人](../../调度引擎V7/planner/dispatch.py)  | [q36_wait_is_continuous_and_unmanned](../../调度引擎V7/tests/test_joint_policy.py#L102) | [q36_default_split_and_replace](../../调度引擎V7/tests/test_joint_policy.py#L120)（共 3 项） | 默认可中断、可换人。连续无人等待期间允许人员做其他单，伪造的中断会被拒绝。维标需标注纯等待、是否用人及两个开关。按标注执行。名称自动识别留在上游。 |
| 37 | [交接占用接班人的到场时间](../../调度引擎V7/planner/timeline.py)  | [handover_first_arrival_and_travel_feasibility](../../调度引擎V7/tests/test_timeline.py#L174) | [relief_after_briefing_even_if_same_order](../../调度引擎V7/tests/test_edge.py#L56)（共 3 项） | 接班人倒排到场，已算的赶路不重复增加交接占用。 |
| 38 | [转场按同机组、同厂部不同机组、跨厂部三档计](../../调度引擎V7/planner/timeline.py)  | [three_travel_tiers_and_order_exemption](../../调度引擎V7/tests/test_timeline.py#L157) | [confirm_history_location](../../调度引擎V7/tests/test_location.py#L10)（共 3 项） | 同机组不同设备、同厂跨机组、跨厂分别核算。 |
| 39 | [转场计入个人工时，明细与施工分开](../../调度引擎V7/planner/timeline.py)  | [wait_replaced_by_outbound_work_and_return](../../调度引擎V7/tests/test_timeline.py#L213) | [q28_rolling_cap_includes_travel](../../调度引擎V7/tests/test_extended.py#L84)（共 4 项） | 记录施工、转场和待命，转场进入个人总工时。 |
| 40 | [同单或同设备内部连续施工免转场](../../调度引擎V7/planner/timeline.py)  | [three_travel_tiers_and_order_exemption](../../调度引擎V7/tests/test_timeline.py#L157) | [relief_after_briefing_even_if_same_order](../../调度引擎V7/tests/test_edge.py#L56)（共 3 项） | 同一委托单或同设备连续作业免计转场。 |
| 41 | [首次开工已到场，中途接班需预留赶路](../../调度引擎V7/planner/timeline.py)  | [handover_first_arrival_and_travel_feasibility](../../调度引擎V7/tests/test_timeline.py#L174) | [first_arrival_after_full_rest_keeps_history](../../调度引擎V7/tests/test_policy_regressions.py#L140)（共 3 项） | 首次开工可按已到场，明确中途接班仍须留出赶路时间。 |
| 42 | [待命计工时，穿插时不得重复计算（107）](../../调度引擎V7/planner/timeline.py)  | [wait_replaced_by_outbound_work_and_return](../../调度引擎V7/tests/test_timeline.py#L213) | [round_trip_inside_standby_without_bookend_jobs](../../调度引擎V7/tests/test_edge.py#L30)（共 4 项） | 待命被穿插作业和往返转场覆盖的部分只计一次。 |
| 43 | [允许中断时可主动分段穿插](../../调度引擎V7/planner/dispatch.py)  | [q43_active_insertion_retains_mandatory](../../调度引擎V7/tests/test_joint_policy.py#L131) | [q43_round_trip_and_hard_window](../../调度引擎V7/tests/test_joint_policy.py#L144)（共 3 项） | 验证施工 120 分钟后插入 30 分钟紧窗口任务，再完成 60 分钟。另验往返与禁拆。需可中断标记、最短分段时长和任务窗口。按候选时间窗主动穿插，未穷尽全部拆法。 |
| 44 | [最短片段为硬限制，拆分次数为软偏好](../../调度引擎V7/planner/alternatives.py)  | [split_weight](../../调度引擎V7/tests/test_entry.py#L62) | [reject_fragment](../../调度引擎V7/tests/test_dispatch.py#L70)（共 2 项） | 拆分惩罚另计软分，短于下限的中间片段必须被拒绝。现场最短片段和惩罚权重仍需标定。 |
| 45 | [仅最后余量可短，原本短的工序一次完成](../../调度引擎V7/planner/dispatch.py)  | [split_short_tail](../../调度引擎V7/tests/test_dispatch.py#L59) | [reject_fragment](../../调度引擎V7/tests/test_dispatch.py#L70)（共 2 项） | 可在合格首段后一次完成短尾，禁拆时拒绝分段。 |
| 46 | [可只换一人，持续满足工种和等级组合（108）](../../调度引擎V7/planner/dispatch.py)  | [q46_t02_single_relief](../../调度引擎V7/tests/test_joint.py#L64) | [no_split_individual_relief](../../调度引擎V7/tests/test_dispatch.py#L51)（共 3 项） | 两人同时作业时保留原钳工，仅更换三级仪表工，关闭换人开关则拒绝该排班。 |
| 47 | [同单同工种优先沿用原施工人员](../../调度引擎V7/planner/dispatch.py)  | [q47_same_order_continuity](../../调度引擎V7/tests/test_joint.py#L108) | [shared_pool_compares_continuity_and_balance_on_original_objective](../../调度引擎V7/tests/test_dispatch_regressions.py#L12)（共 2 项） | 同单同工种优先沿用原施工者，原人班次结束后可换人。 |
| 48 | [在条件相近者之间平衡负荷](../../调度引擎V7/planner/dispatch.py)  | [q48_balance_comparable_workers](../../调度引擎V7/tests/test_joint.py#L121) | [q48_same_cohort_keeps_zero_load_and_excludes_disparate_staff](../../调度引擎V7/tests/test_calendar_and_crew_policy.py#L234)（共 4 项） | 条件相同时优先已派工时较少者，资格失效时不能为均衡换人，未证明全局均衡最优。 |
| 49 | [首版仅排人员，预留共享设备扩展](../../调度引擎V7/planner/resources.py)  | [q49_check_missing_joint_and_renegotiation](../../调度引擎V7/tests/test_third_delivery.py#L24) | [q49_off_is_personnel_only](../../调度引擎V7/tests/test_shared_resources.py#L29)（共 16 项） | 设备核验和联合排程可选。台账缺失仅供人员试排，冲突时可另测增调同型设备。需现场核准服务范围与日历。 |

### 人员统计与交底

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 50 | [固定窗口最少施工去重人数](../../调度引擎V7/planner/fixed.py)  | [fixed](../../调度引擎V7/tests/test_service.py#L27) | [q50_t03_people_lower_bound](../../调度引擎V7/tests/test_tiered_scale.py#L33)（共 2 项） | 短班固定项目和窗口下优化实际施工去重人数，示例为 4 人。 |
| 51 | [三条人数曲线、分工种峰值和时段](../../调度引擎V7/planner/timeline.py)  | [curves_are_not_additive](../../调度引擎V7/tests/test_timeline.py#L223) | [curve_and_details](../../调度引擎V7/tests/test_report.py#L18)（共 3 项） | 施工、施工加转场、待命按事件边界分别统计，分工种峰值另由 demand 计算。 |
| 52 | [交底默认半小时，不据此确定统一步长](../../调度引擎V7/planner/dispatch.py)  | [default_marked_briefing](../../调度引擎V7/tests/test_entry.py#L34) | [q52_q55_real_minutes_post_stop_and_relative_clock](../../调度引擎V7/tests/test_briefing_scope.py#L21)（共 3 项） | 已标交底而未给时长时取 30 分钟。不标交底就不生成，时间粒度由 tick 输入。 |
| 53 | [同计划同派工班组合并已有交底](../../调度引擎V7/planner/dispatch.py)  | [q53_t02_briefings](../../调度引擎V7/tests/test_joint.py#L78) | [shared_briefing](../../调度引擎V7/tests/test_dispatch.py#L40)（共 3 项） | 同计划、同派工班组的关联单共用一场交底。 |
| 54 | [交底覆盖相关单实际施工人员并集](../../调度引擎V7/planner/dispatch.py)  | [shared_briefing](../../调度引擎V7/tests/test_dispatch.py#L40) | [q55_members_attend_once_before_their_first_job](../../调度引擎V7/tests/test_round2_joint.py#L52)（共 3 项） | 实际施工人选取并集，删一人即不能通过复核。 |
| 55 | [交底须在停机窗口内且计参与者工时](../../调度引擎V7/planner/dispatch.py)  | [shared_briefing](../../调度引擎V7/tests/test_dispatch.py#L40) | [q52_q55_real_minutes_post_stop_and_relative_clock](../../调度引擎V7/tests/test_briefing_scope.py#L21)（共 3 项） | 在交付检修后排交底，参与人累计 120 分钟交底工时。 |
| 56 | [临时跨组补交底由现场并入已有到岗准备](../../调度引擎V7/planner/temporary_briefing.py)  | [q56_temporary_with_shared_resource_and_three_sources](../../调度引擎V7/tests/test_third_delivery.py#L86) | [regrouping_does_not_rebill_preparation](../../调度引擎V7/tests/test_temporary_briefing.py#L25)（共 9 项） | 临时跨组关联已留准备或转场，新增占时为零。准备不足待核，不代替现场补交底确认。 |
| 57 | [各组可独立交底，人员无冲突时允许并行](../../调度引擎V7/planner/dispatch.py)  | [shared_briefing](../../调度引擎V7/tests/test_dispatch.py#L40) | [early_group_retries_late_but_respects_explicit_strategy](../../调度引擎V7/tests/test_dispatch_regressions.py#L139)（共 3 项） | 不同组无人员冲突时可同刻交底，不要求全厂统一交底。 |
| 58 | [沿用维标交底记录，保持各单后续依赖](../../调度引擎V7/planner/dispatch.py)  | [marked_step_merged_once](../../调度引擎V7/tests/test_entry.py#L44) | [briefing_node_is_not_work_completion](../../调度引擎V7/tests/test_dispatch_regressions.py#L75)（共 3 项） | 带交底标记的首工序在同班组合并为一次，复核人员并集和后续正式作业，不从工序名称推断。 |

### 增援、延期与日修协调

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 59 | [固定工期测补人，固定人手测停机延长](../../调度引擎V7/planner/fixed.py)  | [unextendible](../../调度引擎V7/tests/test_service.py#L44) | [q59_q65_replay_each_tier_including_the_simulated_roster](../../调度引擎V7/tests/test_briefing_scope.py#L62)（共 4 项） | 同一清单校验增援与延时两条路径，同时复验不可行、未判定和跨班施工。 |
| 60 | [三个优先级范围分别测算缺口](../../调度引擎V7/planner/fixed.py)  | [gaps](../../调度引擎V7/tests/test_service.py#L34) | [all_nine_gap_scenarios_verified](../../调度引擎V7/tests/test_solver_audit.py#L180)（共 3 项） | 三种范围独立求解，每层均保留必要前置，结果不跨层相加。 |
| 61 | [按单一合格工种模拟增援](../../调度引擎V7/planner/fixed.py)  | [gaps](../../调度引擎V7/tests/test_service.py#L34) | [simulated_pool_is_disjoint_single_trade_and_planning_only](../../调度引擎V7/tests/test_joint_support.py#L201)（共 3 项） | 按工种生成单工种模拟人，输出分工种人数，不能抵作实名增援。 |
| 62 | [给出分工种、分时段的增援明细](../../调度引擎V7/tools/tiered_scale.py)  | [q62_t03_support_periods](../../调度引擎V7/tests/test_tiered_scale.py#L49) | [q63_three_people_two_orders_twelve_person_hours](../../调度引擎V7/tests/test_joint_support.py#L105)（共 3 项） | 150 单结构化场景核对每个模拟编号的增援时段、工种人数和总人分钟。异地往返须另用实名联合试算。 |
| 63 | [模拟人可跨时段复用，必须满足完整个人约束](../../调度引擎V7/planner/support_scale.py)  | [q63_shared_pool_replay](../../调度引擎V7/tests/test_support_scale.py#L10) | [q63_three_people_two_orders_twelve_person_hours](../../调度引擎V7/tests/test_joint_support.py#L105)（共 5 项） | 验证模拟人员的跨厂往返、接续与三条工时约束。240 工序试算中，6 名模拟人有 5 人跨单、4 人跨机组。需各层级转场参数和模拟人员可用班次。增援按给定单工种池联排，实名可调配性需再核。 |
| 64 | [先少补人，再少占用增援人时](../../调度引擎V7/planner/support_scale.py)  | [q64_people_then_minutes](../../调度引擎V7/tests/test_support_scale.py#L20) | [q64_headcount_precedes_minutes](../../调度引擎V7/tests/test_joint_support.py#L159)（共 4 项） | 先少补人，同人数再少占用。样例共 900 人分钟，施工 450、交底 270、转场 180，另验待命与空档。需明确待命时间、地点与可释放条件。有限候选最优，未证明全局最小。增援人时与加班成本交换后续再做。 |
| 65 | [对照原日历和调整加班的自然停机延长量](../../调度引擎V7/planner/fixed.py)  | [gaps](../../调度引擎V7/tests/test_service.py#L34) | [q59_q65_replay_each_tier_including_the_simulated_roster](../../调度引擎V7/tests/test_briefing_scope.py#L62)（共 3 项） | 对照两种日历的延长量，限定已给的最大停机窗口和许可加班时段。 |
| 66 | [同人跨任务承接工时并保护后续安排](../../调度引擎V7/planner/timeline.py) C10 | [past_future_and_midnight](../../调度引擎V7/tests/test_timeline.py#L79) | [q28_historical_work_raises_rolling_peak](../../调度引擎V7/tests/test_large_joint.py#L62)（共 3 项） | 同一人员跨既往和将来任务累计，过零点后继续复核。 |
| 67 | [日修、定年修、抢修优先级及锁定边界](../../调度引擎V7/planner/coordination.py) C02 | [q67_p2_chain_after_adjustment](../../调度引擎V7/tests/test_four_daily.py#L13) | [q67_grouped_daily_no_double_assignment](../../调度引擎V7/tests/test_joint_policy.py#L157)（共 11 项） | 日修调整按工序和整单前置顺序试排，复核完整日期、人员、后继，保护已开工实绩和锁定。需在施实绩、剩余分钟、锁定和允许换人条件。未明确的多段操作交管理组核实。 |
| 68 | [抢修优先，影响必做时只给建议并交管理组（102–104）](../../调度引擎V7/planner/disruption.py) C03 | [q68_extension_against_original_window](../../调度引擎V7/tests/test_four_external.py#L129) | [q68_protected_delay_measured_on_copy](../../调度引擎V7/tests/test_joint_policy.py#L206)（共 11 项） | 抢修试算保留原始窗口，禁止延长或锁定时不将违规建议作为可行延长。分项比较调人、暂缓、增援、调整和延长。需实名基线、人员和窗口授权。在施和未知时长不虚报延误，不自动下发。 |
| 69 | [已定项目延期仅提示，由管理组决定](../../调度引擎V7/planner/dispatch.py)  | [optional_rollback](../../调度引擎V7/tests/test_dispatch.py#L107) | [unselected_priority_is_not_a_deferral](../../调度引擎V7/tests/test_entry.py#L79)（共 3 项） | 候选单排不全则撤回试排并列为延期建议，原始业务数据不改。 |
| 70 | [推荐延期组合并支持人工换选后重算](../../调度引擎V7/planner/alternatives.py)  | [review](../../调度引擎V7/tests/test_alternatives.py#L31) | [q70_locks_cover_prerequisites_across_entry_points](../../调度引擎V7/tests/test_coordination_regressions.py#L164)（共 4 项） | 给出暂缓建议，按人工选定的可延期清单重新试算，列出原受影响工序和人员，不回写。 |

### 扫码和抢修推荐

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 71 | [按人记录日开工，区分当日完工和项目完工](../../调度引擎V7/planner/forecast.py) C06 | [q71_separate_day_and_project_completion](../../调度引擎V7/tests/test_forecast.py#L301) | [q72_two_orders_same_day_no_double_credit](../../调度引擎V7/tests/test_forecast.py#L309)（共 2 项） | 逐人开工，代表当日完工与整单完工分开记。 |
| 72 | [保留同日多单参与，返回原单不要求再扫](../../调度引擎V7/planner/forecast.py) C06 | [q72_two_orders_same_day_no_double_credit](../../调度引擎V7/tests/test_forecast.py#L309) | [q80_visits_and_days_across_orders](../../调度引擎V7/tests/test_forecast.py#L341)（共 3 项） | 同日多单分别保留，同人同单同日重复不加次数。 |
| 73 | [维标和实名排程核算工时，扫码只作对照](../../调度引擎V7/planner/forecast.py)  | [q73_no_hours_from_scan_or_future_entries](../../调度引擎V7/tests/test_forecast.py#L316) | [q18_q77_self_scans_not_history](../../调度引擎V7/tests/test_experience.py#L96)（共 3 项） | 扫码只作参与依据，未直接换算个人工时，排班工时另按实名时段核算。 |
| 74 | [有单读业务数据，无单可报抢修人力需求](../../调度引擎V7/planner/rescue.py) C04 | [order_or_direct_request](../../调度引擎V7/tests/test_rescue.py#L105) | [null_single_step_preserves_known_order_duration](../../调度引擎V7/tests/test_policy_regressions.py#L24)（共 3 项） | 有单取对应工序，未开单可直接给需求，多工序未指明时提示核对。 |
| 75 | [已知抢修时长查全段，未知时长报可用截止](../../调度引擎V7/planner/rescue.py) C04 | [unknown_duration_and_return_trip](../../调度引擎V7/tests/test_rescue.py#L150) | [travel_and_now](../../调度引擎V7/tests/test_rescue.py#L163)（共 3 项） | 已知时长校验完整时段，未知时长列最晚可用时刻及后续任务。 |
| 76 | [先通知后补单，推荐不自动占用](../../调度引擎V7/planner/rescue.py) C04 | [tiers_and_no_write](../../调度引擎V7/tests/test_rescue.py#L39) | [actual_people_only_and_grade_required](../../调度引擎V7/tests/test_rescue.py#L77)（共 3 项） | 只读推荐并提醒无单占用需核实，无自动占人操作。 |
| 77 | [抢修先核资格与时段，再比技能履历及班组协作](../../调度引擎V7/planner/rescue.py) C04 | [q77_trial_contributions_and_hard_limits](../../调度引擎V7/tests/test_four_people.py#L113) | [q77_cooperation_never_relaxes_hard_checks_or_releases_p2](../../调度引擎V7/tests/test_calendar_and_crew_policy.py#L282)（共 16 项） | 核实资格、分层和保护后试验五项归一化评分。反馈复演保留采纳、拒绝及原因。待核实际抢修与拒选反馈。试验权重须选择 trial，未据此改变实际派工。 |
| 78 | [个人履历优先，班组经历作为补充](../../调度引擎V7/planner/rescue.py) C06 | [team_history_as_supplement](../../调度引擎V7/tests/test_rescue.py#L192) | [q18_q77_self_scans_not_history](../../调度引擎V7/tests/test_experience.py#L96)（共 3 项） | 个人记录优先，班组经历补足，允许调权测试。 |
| 79 | [按参与人员所属班组累计人次](../../调度引擎V7/planner/forecast.py) C06 | [q79_team_is_worker_affiliation](../../调度引擎V7/tests/test_forecast.py#L334) | [q18_reassignment_tracks_first_visit_and_daily_affiliation](../../调度引擎V7/tests/test_calendar_and_crew_policy.py#L202)（共 4 项） | 支援者按个人所属班组记人次，不全计给派工班组。 |
| 80 | [个人及班组均保留参与次数和实际施工天数](../../调度引擎V7/planner/forecast.py) C06 | [q80_visits_and_days_across_orders](../../调度引擎V7/tests/test_forecast.py#L341) | [q72_two_orders_same_day_no_double_credit](../../调度引擎V7/tests/test_forecast.py#L309)（共 3 项） | 同人跨日参与同单记一次多天，个人与班组指标分别统计。 |

### 跨机组协同、预测与周期

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 81 | [跨机组共享人员，先调项目再建议移窗](../../调度引擎V7/planner/movements.py) C02 | [q81_multi_window_and_budget](../../调度引擎V7/tests/test_joint_policy.py#L281) | [q81_original_window_then_defer_then_move](../../调度引擎V7/tests/test_joint_policy.py#L262)（共 4 项） | 先在原窗口协调或建议暂缓，再联动移动、延长多台机组。锁定窗口不动，保留搜索停止原因。需不可动窗口、已维护的调节范围及厂部确认。在候选预算内提建议，不替生产端确认可行性。 |
| 82 | [区分禁移、限移和待协调窗口](../../调度引擎V7/planner/coordination.py) C03 C05 | [allowed_window](../../调度引擎V7/tests/test_coordination.py#L46) | [q81_shift_plus_extend_and_declared_bounds](../../调度引擎V7/tests/test_joint_policy.py#L297)（共 4 项） | 禁移、偏移限制和允许停机区间分别核对，窗口建议待厂部协调。 |
| 83 | [与生产、物流、能介系统交换约束结果](../../调度引擎V7/planner/external.py) C05 | [q83_cli_inherits_pending](../../调度引擎V7/tests/test_four_external.py#L68) | [q83_reject_original_then_check_5_to_6_hour_overlap](../../调度引擎V7/tests/test_external.py#L24)（共 19 项） | 已确认的有效限制跨快照保留。核验全量和增量、重复、待核、过期及本机模拟更新。生产、物流、能介实际接口及审批待联调。 |
| 84 | [按检修类别和开单节奏预测规模](../../调度引擎V7/planner/forecast.py) C07 | [q84_opening_and_classification](../../调度引擎V7/tests/test_forecast.py#L74) | [q85_day_plan_weekly_snapshot_and_adjustment](../../调度引擎V7/tests/test_forecast.py#L90)（共 3 项） | 年修提前两个月开单，分类例外需明确，年修转实单时点待业务输入。 |
| 85 | [按上次实际实施刷新项目周期，日修周排日调](../../调度引擎V7/planner/forecast.py) C07 | [q85_only_last_actual_resets_cycle](../../调度引擎V7/tests/test_forecast.py#L99) | [q85_day_plan_weekly_snapshot_and_adjustment](../../调度引擎V7/tests/test_forecast.py#L90)（共 2 项） | 项目周期只随实际实施刷新。日修周计划按上周四前制定，执行期按实际增减调整。 |
| 86 | [年修次数、定修类型与参考规模](../../调度引擎V7/planner/forecast.py)  | [q86_scale_is_advisory_and_history_is_grouped](../../调度引擎V7/tests/test_forecast.py#L126) | [q86_annual_frequency](../../调度引擎V7/tests/test_forecast.py#L136)（共 3 项） | 年修频次和定修类型独立核对，历史和年度规模作参考，不截断实单。 |
| 87 | [长短定修重合时暂按较长定修](../../调度引擎V7/planner/forecast.py) C08 | [q87_machine_and_order_dates_are_separate](../../调度引擎V7/tests/test_four_rules.py#L128) | [q87_exact_containment_and_approval_required_before_transfer](../../调度引擎V7/tests/test_second_coordination.py#L221)（共 7 项） | 完整覆盖、逐单承接、明确下次窗口并复核期限。按实际实施和管理确认区分机组替代周期与项目实绩。需真实机组周期、替代授权和完工单。未决与越期阻止确认，模拟不更新正式周期。 |
| 88 | [区分历史间隔与明确限制](../../调度引擎V7/planner/forecast.py)  | [q88_history_range_advisory_explicit_limits_binding](../../调度引擎V7/tests/test_forecast.py#L170) | [q86_scale_is_advisory_and_history_is_grouped](../../调度引擎V7/tests/test_forecast.py#L126)（共 3 项） | 历史间隔只提示，明示禁移、日期范围和间隔限制会阻止越界候选。 |
| 89 | [预测期改期重算，实单由点检员维护](../../调度引擎V7/planner/forecast.py)  | [q89_forecast_recalculated_before_cutover](../../调度引擎V7/tests/test_forecast.py#L182) | [q90_exact_cutover_and_rolling_substitution](../../调度引擎V7/tests/test_forecast.py#L199)（共 3 项） | 调整预测窗口重算周期候选，恢复实单抵扣估算量且不出现负余量。 |
| 90 | [滚动替换，到第 8 个工作日转实单](../../调度引擎V7/planner/forecast.py) C07 | [q90_exact_cutover_and_rolling_substitution](../../调度引擎V7/tests/test_forecast.py#L199) | [q90_calendar_holiday_and_weekend_makeup](../../调度引擎V7/tests/test_forecast.py#L191)（共 3 项） | 按工作日历切换，含节假日和补班。示例 150 项预测切至 126 张实单。现场日历仍需提供。 |
| 91 | [改期保留原计划关联及已开委托单](../../调度引擎V7/planner/forecast.py) C08 | [q91_order_identity_retained_during_move](../../调度引擎V7/tests/test_forecast.py#L208) | [q91_date_shift_changes_window_not_named_calendar](../../调度引擎V7/tests/test_second_coordination.py#L168)（共 3 项） | 正式改期释放原窗口，计划号和实单身份保留。 |
| 92 | [区分跨月迁移、模拟移期与实际撤销](../../调度引擎V7/planner/forecast.py) C08 | [q92_confirmed_successor](../../调度引擎V7/tests/test_source.py#L271) | [q92_trial_cross_month_vs_cancellation](../../调度引擎V7/tests/test_forecast.py#L215)（共 4 项） | 区分模拟移期、沿号改期、正式撤销。确认承接后逐单移动，未实施不重算周期。改号须给同次标记、新计划号、逐单去向和确认人。处理外部已确认结果。无去向仍列待确认，不替业务归档。 |

### 人员可用性、规模与复用

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 93 | [常规排程排除专门保驾，不强制预留](../../调度引擎V7/planner/heuristics.py)  | [grade_reserve_and_unavailable](../../调度引擎V7/tests/test_heuristics.py#L58) | [worker_unavailable_or_reserve](../../调度引擎V7/tests/test_verify.py#L104)（共 3 项） | 常规排程排除专门保驾人员，未标记者不强制预留。 |
| 94 | [抢修时保驾与空闲同批，属性空白按常规](../../调度引擎V7/planner/rescue.py)  | [reserve_has_same_rank](../../调度引擎V7/tests/test_rescue.py#L57) | [tiers_and_no_write](../../调度引擎V7/tests/test_rescue.py#L39)（共 3 项） | 专门保驾与空闲人员同批，调换履历次数可改变推荐顺序。 |
| 95 | [按具体区间扣除已知不可用时段](../../调度引擎V7/planner/timeline.py)  | [unavailable_and_duplicate_duty](../../调度引擎V7/tests/test_timeline.py#L149) | [raw_default_schedule_checks_without_explicit_availability](../../调度引擎V7/tests/test_solver_audit.py#L23)（共 4 项） | 明确不可用区间禁止派工，重叠时段不重复扣除。 |
| 96 | [同一需求比较单位自排与公司统筹](../../调度引擎V7/planner/dispatch.py)  | [company_vs_unit](../../调度引擎V7/tests/test_dispatch.py#L27) | [q96_original_unit_solution_beats_move](../../调度引擎V7/tests/test_coordination_regressions.py#L24)（共 4 项） | 相同需求并列单位与公司结果，单位未找到方案不等于证明无解。 |
| 97 | [空闲先借，再评估调出单位内部调整](../../调度引擎V7/planner/loans.py)  | [q97_direct_two_adjusted_four](../../调度引擎V7/tests/test_joint_policy.py#L317) | [q97_locked_people_and_predecessors_protected](../../调度引擎V7/tests/test_joint_policy.py#L333)（共 5 项） | 甲缺 5 人，乙直接可借 2 人，保护乙必做并调整后共可借 4 人，甲还缺 1 人。需调出方基准和调入方分时岗位需求。有限组合内试借，调入方完整网络需联合复核。两次结果不相加。 |
| 98 | [以真实规模分档验证，含多日年修和多机组](../../调度引擎V7/tools/extended_cases.py)  | [q113_disk_snapshots_pass_dispatch_verifier](../../调度引擎V7/tests/test_extended.py#L49) | [q98_t05_eight_day_headcounts](../../调度引擎V7/tests/test_extended.py#L27)（共 7 项） | 已复验八天年修、四机组与十二机组等合成排班。历史大样只回放原结果，本轮不重计生产性能。 |
| 99 | [复用历史并区分首解速度与方案质量](../../调度引擎V7/planner/memory_ga.py) C09 | [q99_renumber_partial_and_genetic_search](../../调度引擎V7/tests/test_ga_memory.py#L34) | [same_snapshot_revalidates_without_decoding](../../调度引擎V7/tests/test_ga_memory.py#L26)（共 31 项） | 保存最佳排班及对应基因。原样复核、改号部分复用、两路择优均有实跑记录。需同机组同类型的连续两次维标、排班及可用名单。遗传记忆限单作业面编制期。多机组保留原方案提示，不承诺提速。 |
| 100 | [编制、下发、在施阶段分别保护既有安排](../../调度引擎V7/planner/protection.py) C09 | [q100_prepared_issued_executing](../../调度引擎V7/tests/test_joint_policy.py#L392) | [execution_is_read_only_everywhere](../../调度引擎V7/tests/test_policy.py#L38)（共 11 项） | 编制、下发、在施分别处理。下发后统计变化，已有实绩时只读，漏填阶段也不重排。需已下发版本和实名工序实绩。只有委托单扫码时需人核实。不推算个人工序，不更改实际派工。 |

### 边界条件与交付约束

| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |
|---|---|---|---|---|
| 101 | [按交付至试车的完整停机窗口计算复机](../../调度引擎V7/planner/service.py)  | [dedup_buffers](../../调度引擎V7/tests/test_service.py#L96) | [window_tick_and_duration](../../调度引擎V7/tests/test_verify.py#L80)（共 3 项） | 交付与试车各自去重，已含于维标的环节不重复占窗。 |
| 102 | [按项目扫码状态只读推荐抢修人选](../../调度引擎V7/planner/rescue.py)  | [tiers_and_no_write](../../调度引擎V7/tests/test_rescue.py#L39) | [q77_scan_gates_rescue_release](../../调度引擎V7/tests/test_source.py#L196)（共 3 项） | 空闲及保驾优先，再未开工 P2、已开工 P2，已开工仍须确认。 |
| 103 | [仅允许延期项目可列为抢修抽调候选](../../调度引擎V7/planner/rescue.py) C03 | [priority_lock_unknown_and_transitive_protection](../../调度引擎V7/tests/test_rescue.py#L117) | [started_task_must_allow_interruption_and_change](../../调度引擎V7/tests/test_rescue.py#L130)（共 3 项） | P0、P1、锁定与必做前置不自动抽调，状态未知者也不直接推荐。 |
| 104 | [沿前置递归保留整单，按指定节点放行](../../调度引擎V7/planner/intake.py) C11 | [join_and_multiple_required_predecessors](../../调度引擎V7/tests/test_intake.py#L23) | [join_and_p0_ancestor_never_deferred](../../调度引擎V7/tests/test_heuristics.py#L41)（共 4 项） | 必做前置递归整单保留，节点放行无需等待独立后续工序。 |
| 105 | [延期可能超周期时提示点检员确认](../../调度引擎V7/planner/forecast.py)  | [q105_late_or_unknown_following_window_flags_risk](../../调度引擎V7/tests/test_forecast.py#L241) | [q105_company_recommendation_warns_before_manual_defer](../../调度引擎V7/tests/test_coordination_regressions.py#L118)（共 5 项） | 暂缓可能越限或下次窗口未知时提示核实，不改优先级，不越明确限制。 |
| 106 | [同设备默认可并行，明确干涉时互斥](../../调度引擎V7/planner/dispatch.py)  | [q106_t02_mutex](../../调度引擎V7/tests/test_joint.py#L95) | [mutex_allows_interleaving_but_forbids_wait_overlap](../../调度引擎V7/tests/test_verify.py#L72)（共 3 项） | 明示干涉关系时禁止重叠，不能从同设备直接推导先后。 |
| 107 | [待命计入工时，不能用来重置连续工作](../../调度引擎V7/planner/timeline.py)  | [wait_counts_despite_length](../../调度引擎V7/tests/test_timeline.py#L204) | [fully_occupied_standby_does_not_reset_rest](../../调度引擎V7/tests/test_edge.py#L74)（共 3 项） | 待命进入单轮工时，不能用作有效休息重置。 |
| 108 | [指定技能组合按人数硬校验，未填时择优](../../调度引擎V7/planner/dispatch.py) C04 | [grade_as_preference](../../调度引擎V7/tests/test_entry.py#L55) | [q108_grade_shortfall_and_duplicate_leg](../../调度引擎V7/tests/test_extended.py#L73)（共 4 项） | 显式最低等级和达标人数为硬条件。没有等级要求时再比较人员偏好，不能牺牲岗位覆盖。 |
| 109 | [按次设置重点机组，未设置则推荐整体影响小的方案](../../调度引擎V7/planner/coordination.py)  | [q109_two_other_moves_can_protect_key](../../调度引擎V7/tests/test_joint_policy.py#L462) | [q109_key_unit_or_least_change](../../调度引擎V7/tests/test_joint_policy.py#L451)（共 3 项） | 联动另外两台以保护重点机组。无重点时按变更台数、时移及工期等排序并列备选。重点保障计划可选，厂部核实移动建议。影响最小限已检查候选，保留搜索预算和停止原因。 |
| 110 | [切入实单后不因提前或延期恢复预测](../../调度引擎V7/planner/forecast.py)  | [q110_cutover_sticks_when_retimed_then_orders_change](../../调度引擎V7/tests/test_forecast.py#L265) | [q90_exact_cutover_and_rolling_substitution](../../调度引擎V7/tests/test_forecast.py#L199)（共 3 项） | 已切到实单即使提前或跨月也不回退，增二撤一后为 127 张。 |
| 111 | [隔离异常、提示影响，仅本次临时补值](../../调度引擎V7/planner/intake.py)  | [partial_then_patch](../../调度引擎V7/tests/test_service.py#L54) | [patch_does_not_change_source_or_erase_other_faults](../../调度引擎V7/tests/test_intake.py#L46)（共 5 项） | 异常及后继受阻可见，临时补值后重查且不修改原始输入。 |
| 112 | [同一输入输出主目标与容差内综合平衡两案](../../调度引擎V7/planner/service.py)  | [two_plans](../../调度引擎V7/tests/test_service.py#L17) | [bounded_tolerance](../../调度引擎V7/tests/test_alternatives.py#L12)（共 4 项） | 同一短班输入输出主目标与容差内平衡案，分开核对履约。 |
| 113 | [保留 V6，按六阶段及 T01–T07 独立交付 V7](../../调度引擎V7/tools/full_review.py)  | [q113_hours_controls_and_roster](../../调度引擎V7/tests/test_four_review.py#L11) | [q113_disk_snapshots_pass_dispatch_verifier](../../调度引擎V7/tests/test_extended.py#L49)（共 11 项） | 独立复验 T01 至 T07、含工时的 T03/T04 见证排班和历史大样。未重新执行两个 300 秒计时试验。 |
