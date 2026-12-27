"""Prior cause, evidence, remaining field inputs and implementation boundaries."""
from collections import Counter
import csv
from pathlib import Path
import json

CODE,FIELD,BOTH,TEST="代码缺口","现场数据或口径","两者都有","验证不足"
FULL,PART="样例覆盖","部分覆盖"
# Each tuple describes the previous blocker and the NEW scope, independently.
DELTA={
"3":(BOTH,FULL,"source","test_q03_version_equipment_binding",
"从导出库按设备、机组、标准号和有效期选版。错设备、重号和重叠版本拦截。",
"提供维标版本、有效日期和设备对应表。","已支持离线导入，实时版本库接口另接。"),
"11":(BOTH,PART,"change_log","test_confirmed_release_exact_version_and_future_plan",
"本次解除和长期修订分开留档。可核验业务侧已发布版本，后续按指定生效版本读取。",
"需正式审批记录、批准人和新维标生效版本。","本地留档已验证，未接生产标准库的审批、发布和回写。"),
"16":(FIELD,FULL,"source","test_q16_net_calendar_union",
"净名单和全量名单分开。占用取并集，另计实际工时。前序地点缺失提示核实，补齐后再验。",
"需人号、占用起止、是否计工、前后地点。","未知占用不会自动推断，净名单须明确口径。"),
"18":(FIELD,PART,"experience","test_q18_q77_sensitivity_by_dimension",
"扫码累计到个人和班组，跨组可选，验证个人经历优先以及冲突时替补。",
"需历次班组归属、标准号、扫码明细及调配评价。","常规试排可选次数、天数及跨组权重，未完成现场标定。记忆搜索仍按有无履历。"),
"21":(TEST,FULL,"joint_support","test_q21_prior_work_keeps_sole_welder_available_for_next_plan",
"同岗及跨机组示例保护唯一合格焊工，主工种偏好不能挤掉必需资质。",
"需主工种、多证有效期、岗位和特殊等级要求。","给定小样验证资格及稀缺人员保护，未证明公司范围组合最优。"),
"30":(CODE,FULL,"joint_support","test_q30_time_and_overtime_comparable_roster_and_original_windows",
"固定同一人选和窗口，最短总跨度 150 分钟、加班 60 分钟，最少加班案 240 分钟、加班为零。",
"需自然班、允许加班时段及实际停机窗口。","整道对照限 24 工序、40 人，另有 240 工序分段换人启发式对照，两个目标可能同解。"),
"34":(CODE,FULL,"timeline","test_q34_two_shifts_and_hard_boundaries",
"班次可按授权步长提前或延后，保留午休。验证固定班、换班到场与请假。",
"需各单位模板、可调幅度和固定班人员。","按模板整体平移，不独立拉伸各段。"),
"36":(TEST,FULL,"dispatch","test_q36_wait_is_continuous_and_unmanned",
"默认可中断、可换人。连续无人等待期间允许人员做其他单，伪造的中断会被拒绝。",
"维标需标注纯等待、是否用人及两个开关。","按标注执行。名称自动识别留在上游。"),
"43":(CODE,FULL,"dispatch","test_q43_active_insertion_retains_mandatory",
"验证施工 120 分钟后插入 30 分钟紧窗口任务，再完成 60 分钟。另验往返与禁拆。",
"需可中断标记、最短分段时长和任务窗口。","按候选时间窗主动穿插，未穷尽全部拆法。"),
"63":(CODE,FULL,"support_scale","test_q63_shared_pool_replay",
"验证模拟人员的跨厂往返、接续与三条工时约束。240 工序试算中，6 名模拟人有 5 人跨单、4 人跨机组。",
"需各层级转场参数和模拟人员可用班次。","增援按给定单工种池联排，实名可调配性需再核。"),
"64":(CODE,FULL,"support_scale","test_q64_people_then_minutes",
"先少补人，同人数再少占用。样例共 900 人分钟，施工 450、交底 270、转场 180，另验待命与空档。",
"需明确待命时间、地点与可释放条件。","有限候选最优，未证明全局最小。增援人时与加班成本交换后续再做。"),
"67":(BOTH,PART,"coordination","test_q67_started_pause_only_after_confirmation",
"验证未开工日修整组调整、已开工保留实绩、获确认后暂停或合格换人，锁定不动。",
"需开工状态、已做及剩余分钟、允许暂停换人和锁定记录。","多段未完且依赖不清时保留原安排，不能凭扫码猜测剩余工序。"),
"68":(BOTH,PART,"disruption","test_q68_protected_delay_measured_on_copy",
"假设抽调唯一焊工，复机从 09:00 推至 09:30。仍报缺人，保护必做项目，待管理组确认。",
"需基准排班、占用时段、可试延长量及管理组指定人选。","基准未开工才测算延时。已开工或时长不明仅核实已知影响。"),
"77":(FIELD,PART,"rescue","test_q77_direct_team_days_with_no_duplicate_credit",
"先筛时段、工种、等级和资质，再用个人、班组履历排序。扫码状态改变可延期项目释放顺序。",
"需抢修调用记录、拒选原因及合格候选人的实际反馈。","建议次序可复现，尚不能证明现场最优匹配。无单时不预占人员。"),
"81":(CODE,FULL,"movements","test_q81_multi_window_and_budget",
"先在原窗口协调或建议暂缓，再联动移动、延长多台机组。锁定窗口不动，保留搜索停止原因。",
"需不可动窗口、已维护的调节范围及厂部确认。","在候选预算内提建议，不替生产端确认可行性。"),
"87":(FIELD,PART,"forecast","test_q87_configured_replacement",
"重合时可配置长修替短修。保留短修原单，只有确认的项目转入，歧义不自动处理。",
"待确认各机组重合定义、项目承接及下次短修日期。","未确认不自动重置周期，按现有暂定口径演示。"),
"92":(FIELD,FULL,"forecast","test_q92_confirmed_successor",
"区分模拟移期、沿号改期、正式撤销。确认承接后逐单移动，未实施不重算周期。",
"改号须给同次标记、新计划号、逐单去向和确认人。","处理外部已确认结果。无去向仍列待确认，不替业务归档。"),
"97":(CODE,FULL,"loans","test_q97_direct_two_adjusted_four",
"甲缺 5 人，乙直接可借 2 人，保护乙必做并调整后共可借 4 人，甲还缺 1 人。",
"需调出方基准和调入方分时岗位需求。","有限组合内试借，调入方完整网络需联合复核。两次结果不相加。"),
"99":(CODE,FULL,"memory_ga","test_q99_renumber_partial_and_genetic_search",
"保存最佳排班及对应基因。原样复核、改号部分复用、两路择优均有实跑记录。",
"需同机组同类型的连续两次维标、排班及可用名单。","遗传记忆限单作业面编制期。多机组保留原方案提示，不承诺提速。"),
"100":(BOTH,FULL,"protection","test_q100_prepared_issued_executing",
"编制、下发、在施分别处理。下发后统计变化，已有实绩时只读，漏填阶段也不重排。",
"需已下发版本和实名工序实绩。只有委托单扫码时需人核实。","不推算个人工序，不更改实际派工。"),
"109":(CODE,FULL,"coordination","test_q109_two_other_moves_can_protect_key",
"联动另外两台以保护重点机组。无重点时按变更台数、时移及工期等排序并列备选。",
"重点保障计划可选，厂部核实移动建议。","影响最小限已检查候选，保留搜索预算和停止原因。"),
"113":(TEST,PART,"tools/large_joint","test_q113_replay_saved_500_and_1000_globally",
"保留原版，补 500、1000 单遗传搜索、四机组分组联合排程及故意破坏结果的反例。",
"需真实历史计划、原人工排班、完工结果和现场验收阈值。","结构化大样可复算。尚无真实全公司负载回放或业务签收。")
}


def evidence():
    return {k:(("planner/" if "/" not in p else "")+p+".py",test,scope,done+need+gap)
            for k,(_,scope,p,test,done,need,gap) in DELTA.items()}


def build(root,cases):
    old=json.loads((root/"results/expansion/before.json").read_text("utf-8"))
    current={c["id"]:c for c in cases}
    if list(old)!=list(DELTA) or len(DELTA)!=22 or not all(v[2]==PART for v in old.values()):
        raise AssertionError("原 22 项条目不一致")
    rows=[]
    for k,(cause,status,p,test,done,need,gap) in DELTA.items():
        now=current[k]
        if now["scope"]!=status or now["test"]!=test or now["result"]!="通过":
            raise AssertionError("复核缺少证据 "+k)
        rows.append(dict(id=k,title=now["title"],cause=cause,prior=old[k][3],done=done,
                        status=status,field=need,limit=gap,code=now["source"],file=now["file"],test=test))
    headers=["题号","要求","原缺口主因","原说明","这次实测","复验后","仍需现场提供","代码边界","实现文件","测试文件","代表用例"]
    with (root/"results/expansion/22项复核.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(headers)
        w.writerows(r.values() for r in rows)
    counts=dict(Counter(r["cause"] for r in rows))
    scopes=dict(Counter(r["status"] for r in rows))
    out=["# 原 22 项部分覆盖逐条复核","",
         "按上次报告逐项对照，每项只算一次。主因是上次的阻塞点，现场所需字段另列。样例覆盖指有可复查的合成正例或反例。部分覆盖表示业务要求还有未实现的范围或未核实的关键口径。","",
         "、".join(f"{k} {v} 项" for k,v in counts.items())+"。本轮转为样例覆盖 "+str(scopes[FULL])+" 项，仍部分覆盖 "+str(scopes[PART])+" 项。","",
         "[扩容复验](../扩容复验.html) · [表格筛选](../results/expansion/22项复核.csv) · [旧记录](../results/expansion/before.json) · [全部 116 条](V7逐项核查.md)",""]
    for r in rows:
        out+=["## 第 "+r["id"]+" 题　"+r["title"],"",
              "**"+r["cause"]+" → "+r["status"]+"**","",
              "- 原记录　"+r["prior"],"- 已核实　"+r["done"],"- 现场所需　"+r["field"],
              "- 范围限制　"+r["limit"],f'- [实现](../{r["code"]}) · [{r["test"]}](../{r["file"]})',""]
    (root/"docs/原22项逐条复核.md").write_text("\n".join(out),"utf8")
    return dict(counts=counts,scopes=scopes,rows=rows)
