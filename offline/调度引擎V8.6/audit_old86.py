"""Frozen V8.5 gap diagnosis, with executable probes against the original engine.

Run python -B -X utf8 audit_old86.py from this folder in the full source tree.
The only output is evidence/87条原始缺口.csv. Historical code remains untouched.
"""
import ast
import csv
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OLD=ROOT/'调度引擎V8.5'
SOURCE=OLD/'evidence/116条新旧入口核对.csv'
OUTPUT=HERE/'evidence/87条原始缺口.csv'

CATEGORIES={
    'T':'已有逻辑，缺专项样例',
    'P':'部分实现，缺少逻辑',
    'N':'未接入或未实现',
    'E':'外部依赖',
    'H':'历史交付复核',
}

# First reference identifies the V8.5 path. V7 citations identify either a
# reachable verifier or an earlier implementation which V8.5 does not invoke.
FACTS="""2a|N|solve fixed.gaps|固定清单只能整批交付，不会从超窗委托中选取子集。|压缩窗口到只能容纳两张单，验证必做和优先项目入选。
3|P|init source._bind|原始输入直接带设备、标准号和工序，未核实设备绑定及生效版本。|同名减速机更换设备号、过期维标各应拒绝，正确版本可排。
9|T|init dispatch.validate_dispatch|按 requires 展开同一节点的多个前置，每道前置完成后才释放后续工序。|前置各需30及60分钟，后续不得在短前置完成时提前开工。
10|T|init dispatch.prepare|维标 requires 按起点逐条处理。界面追加的工序边只作用于所选工序，两者须区分。|同一起点设两道工序，两道均应等待最晚前置。
11|P|plan85.main change_log.record_changes|可传本次追加边并在结果保留，未提供维标版本审批及正式写回。|临时新增不污染原维标，批准后的长期关系可追溯版本并在下次生效。
12|T|audit intake.inspect_plan|按计划复验标准号唯一性，重复记录会被拦截。旧版错误摘要可能只显示非法工序。|同计划重复标准号应失败，不同计划复用应允许。
13|P|init intake.inspect_plan|缺少前置节点会报错，尚无按项目逐条确认保留、移除或补开的流程。|缺前置时定位单号及节点，确认移除仅作用于当次试算。
14|P|init short_scope.filter_completed|复验层会过滤已完成项，构造层仍向这些工序派工，可能导致整批被拒。|一整单及另一单的首工序已完成，仅排剩余工序并保留依赖。
15a|P|init dispatch.prepare|只消费停机后的输入，未在建图前按实际提前完成标记清理各自时长。|设15分钟与3小时两种已完成准备，不得统一扣半小时。
15b|P|audit short_scope.filter_completed|若上游已剔除准备则不计入停机。保留预完成工序时分工和总量复核仍按原表。|同一准备保留已完成标记或预先剔除，复机时刻与定修人分一致。
18|P|build experience.prepare_scoring|可跨班组借人，同场交底分组和个人履历都参与选人，未把班组历史经验纳入评分。|个人经验相同，交换所属班组经验，检查合格候选的排序变化。
19|T|build forecast._experience|调度按标准项目查询 history，无需工序级扫码。原始扫码汇入另见71至80题。|只给标准项目履历无工序扫码，匹配记录可参与排序，不得豁免证书。
21|T|build pool|先筛岗位等级、证书及有效时段，对主工种、稀缺岗位分别给出偏好和排队次序。|唯一兼焊工的钳工与普通钳工并存，同刻两岗应留出合格焊工。
22|N|solve dispatch.Builder.run|全单模式不按当次优先级淘汰可延项目。|把同一标准项目两次开单的优先级对调，验证当次选单随之改变。
23a|T|audit intake.inspect_plan|输入接受 P0、P1、P2，非法值在复验时会被拦截。排序优化另看23b。|三种合法枚举逐一验收，漏填或 P3 不得产生可交付班表。
23b|N|choose exact.optimize|候选比较只面对完整清单，未分层最大化已选 P1 和 P2 数量。|一个 P1 与两个 P2 争用同一岗位，应先保 P0 再保 P1。
24|T|init calendar_policy.apply_calendars|可通过 company_calendars 继承单位正常时段并允许个人明确覆盖，班次模板另看33和34。|省略个人正常时段，验证部门日历和个人例外均生效。
30|P|choose alternatives.alternatives|hours 限于最快候选并合计转场和加班，未独立提供窗口内最少加班目标。|两表都按期，快表多加班，切换目标应能选到慢表。
31|P|build timeline._worker_report|复验能拒绝禁止的夜间劳动，构造时未主动寻找白天的可行起点。|凌晨开窗且白天有余量时禁夜顺延，允许夜间则立即施工。
32|P|audit timeline._worker_report|旧时间轴已拆分夜间和加班，V8.5 导出的指标未保留夜间人分。|同一夜班跨出勤边界，正常夜间与夜间加班分别汇总且总工时不重复。
33|P|init timeline._calendars|旧校验支持指定及自由选班，构造直接索引 normal，纯 shifts 输入会出错。|固定白班、固定夜班和自由人员共排，保持固定人员班次。
34|P|init calendar_policy._worker|可生成模板日历但人员构造没有在两班、三班和许可平移范围内试排。|双班和三班模板分别运行，测试提前、推迟边界及未授权调整。
35|P|build dispatch.validate_dispatch|验证器分别识别 split 与 change，构造只生成整段，不尝试中途换人。|四种开关组合分别要求有间隙或无缝接班，检查可行与拒绝。
36|P|build dispatch.prepare|无人等待按整段不占人，普通工序缺省开关虽被复验器允许但构造不拆换。|缺省开关下完成跨班作业，等待段无人、连续且前后顺序正确。
37|P|build timeline._travel|复核时间轴可为后续接班人补赶路，原构造不生成分段接班人选。|接替者提前30分钟已被占用，禁止无准备直接接班。
41|P|build timeline._first_arrival|首次派工可免到场，构造缺少分段接班及跨日首工的完整场景。|普通首到免转场，中途接班和跨日首次接班均须预留赶路。
42|P|init timeline._prepare|旧复验会切除穿插和转场重叠的待命，构造把输入事件整体视作占用，未主动穿插。|待命中插入外单和往返，核实剩余待命工时且无重复计时。
43|P|build dispatch.Builder._try_step|V8.5 不生成中断后的第二段，无法利用两个分离的可用时段。|120分钟工序分两个60分钟时段完成，间隙可安排其他工作。
44|P|compact dispatch.validate_dispatch|旧复验会拦截非法短段，V8.5 未主动分段，也未在择优时计拆分惩罚。|强制非尾段过短应拒绝，同工期并存时优先少拆。
45|P|build dispatch.validate_dispatch|复验按中断前连续区间查最短时长，构造未尝试短尾段组合。|最小60分钟时验证60加30合法，30加60不合法，原始30分钟完整执行。
46|P|compact dispatch.validate_dispatch|可整段改派单人，无法在同一工序中只替换其中一人并逐段保证等级配比。|两名钳工只替换一人，异岗接班和等级不足各应拒绝。
47|T|build compact|构造会优先检查当前单已参与者并奖励熟悉度，属于偏好，后续压缩可改变人选。|两道同岗工序优先沿用人员，再让原人不可用验证可替换。
48|N|choose workload.load_groups|候选不比较同条件工人间的负荷差异，最大工时不能替代均衡偏好。|人数、工期相同时让两名同等资格工人分担工作，稀缺岗不强行均摊。
49|T|audit constraints.review|默认人员调度，继承资源附表入口可复核。主动搜索吊车调配不属于这条首版要求。|关闭设备项正常排，启用核验且设备不足时不可冒报联合可行。
50|P|choose fixed.solve_fixed|staff 在最快工期子集按全程工号去重择优，未比较窗口内稍晚但更少人的全部候选。|窗口能容纳顺序施工时，比较一人顺序与两人并行。
51|P|audit timeline._curves|导出施工、实借峰值与转场工时，未在本入口提供全部三类逐段人数及各工种分解。|同时有施工、赶路、待命，核各时段去重、峰值及分类交叉。
52|P|init dispatch.prepare|显式分钟数可用，只有 has_briefing 或标记工序时构造未先补默认半小时。|15分钟粒度下默认交底仍为30分钟，未标记不追加。
56|P|build temporary_briefing.review_temporary|旧复验能识别临时补交底，构造仍把实际参与工号一并放入集中交底名单。|转入人员已留准备时段则不重复占时，准备不足明确提示。
59|N|solve fixed.gaps|固定窗口、固定人员入口没有增援缺口与工期缺口两类独立反算。|同一不可排清单，分别固定窗口测补人、固定人员测延时。
60|N|solve fixed.gaps|无按必做、必做加优先、全部三个层次分别展开缺口的入口。|三层清单分别核对补人工种、人数、延时及前置闭包。
61|N|solve joint_support.compare_joint|实排明确拒绝模拟工号，尚未接入独立的单一合格工种虚拟增援试算。|实排拒绝模拟人，缺口试算每人仅一个工种且证书有效。
62|N|audit coordination.staffing_by_period|输出的是现有人员实际借调，未形成按工种、时间段和持续分钟分解的增援缺口。|两个不连续增援时段分别给出开始、结束和任务，空档可辨。
63|N|solve support_scale.search|实名人员可跨单，模拟增援池未接入同一时间轴和跨机组复用。|同一模拟工号先后干两单，检查跨厂路程、重叠和工时。
64|N|choose joint_support._metrics|实借人数和模拟增援人数口径不同，未按模拟人数、再占用人分排序。|同样增援人数选占用短者，增加一人但更短不得反超。
65|N|solve fixed._extend|现有人员按输入日历排，不试算原日历和另授权加班下的两套工期缺口。|在原日历及增加许可后分别测时，两者仍执行工时上限。
67|P|audit coordination._move_daily|已锁定日修事件受保护，尚未按任务级别及施工状态自动调整可移动日修。|抢修、定修、待开工日修相撞，已开工及人工锁定分别验收。
68|N|solve disruption.emergency_impact|没有抢修插入后对必做、复机及管理确认需求的测算入口。|抢修占用唯一焊工造成延时，出具受影响单和延时，不改正式计划。
69|N|solve protection.eligible_deferrals|本轮只读且整批交付，不输出可延期名单和管理确认建议。|仅列符合条件的非必做，原业务数据和已发布安排不变化。
70|N|solve alternatives.reconsider|不能推荐延期组合、按管理人员手工换选后重新求解。|交换两张可延单并重算，保留原清单、前置和时限。
71|N|plan85.main forecast._experience|消费已维护履历，未解析逐人开工、当日完工和项目完工扫码流。|跨两日施工，首日仅当日完工，第二日全单完工，按参与人核对。
72|N|plan85.main forecast._experience|没有把同人同日多次进入委托单归并为去重履历的步骤。|人员在 A、B、A 之间切换，A 无重扫或重扫均记一次。
73|T|audit forecast._experience|直接施工人分由维标岗位数乘时长算出，再与实名时间轴核对。无需用扫描跨度估算。|同维标同派工，仅改变扫码跨度，直接工时应保持不变。
74|N|plan85.main rescue._request|未接入抢修委托或直接按工种人数查询的双入口。|有单读取工序，无单输入岗位和起点，均按合格人员查询。
75|N|plan85.main rescue._certified_until|没有提供已知抢修时段覆盖与未知时长最迟可用时刻的区别。|插入后续锁定任务，未知时长须提前扣回程并列明下一任务。
76|N|plan85.main rescue.recommend_rescue|试算只读，但没有抽调推荐与后补委托的独立语义。|无单查询前后人员占用不变，补单后按正式数据计算。
77|N|build rescue_policy.score_people|普通定修实名匹配不等于抢修可用性及个人、班组经验综合排名。|不合格高履历人员必须排除，可行候选按技能和经验排序。
78|P|build rescue._experience|按个人标准号熟悉度加分，未按班组经历和个人记录多少补分。|比较个人记录丰富及稀疏两组，验证班组仅作补充。
79|N|plan85.main forecast._experience|没有根据人员实际所属班组累计扫码人次的处理步骤。|同班五人开工记五人次，外借人员算入原班组。
80|N|plan85.main forecast._experience|history 只用于是否熟悉，未输出个人和班组两套项目次数及天数。|跨日同单按一次、多天统计，两份班组归属分别汇总。
81|P|solve movements.scenarios|可跨机组联排，但固定本次清单和窗口，未在冲突后依次测延期、移窗。|先试可延清单，仍不足再建议移动机组，保留原计划。
82|P|audit dispatch.validate_dispatch|复验能拒绝越出 allowed_windows 的当前计划，不生成禁移、限移和待协调候选。|同时输入固定、有限范围和未指定机组，核建议及确认标志。
83|E|audit external.exchange|已有外部约束结果复核和旧交换接口，V8.5 未接通现场生产、物流及能介端点。|先模拟三端结果缺失、冲突和过期，真实口径、权限及联调需由现场确认。
84|N|plan85.main forecast._opening|读取已确认的停机和委托，不按检修类别和开单节奏滚动预测。|用工作日历核年修提前两个月、定修提前八工作日及日修周计划。
85|N|plan85.main forecast._cycles|尚未读取上一次实际实施时间或生成日修周排日调建议。|开单未施工不重置周期，上周四前生成本周日修并允许日内调整。
86|N|plan85.main forecast._scale|无按机组年度次数和定修类型分别测算建议规模的入口。|同机组两次年修须提示，16和20小时类型的均值分别对账。
87|N|plan85.main forecast._replacement|未根据机组定修类型和替代关系合并长短定修重合窗口。|16及20小时定修重合时按暂定规则保留长修，其他机组不受影响。
88|N|plan85.main forecast._span|未区分历史间隔参考和人工录入的强制周期上下限。|超历史值只提示，越明确上下限则拦截。
89|N|plan85.main forecast._versions|已确认计划按输入执行，无预测期移窗重估和实单确认提醒。|同样移期，预测量更新，已开委托原样保留并提示。
90|N|plan85.main forecast._actuals|没有从预测量逐步替换至真实委托清单的切换逻辑。|在第九、第八及第七个工作日分别测算，避免实单与预测重复。
91|N|plan85.main forecast._route_orders|输入保留计划号与委托号，未处理改期前后计划版本和委托继承。|改期两天后原计划号及已开单号不变，新窗口参与试算。
92|N|plan85.main forecast._resolve_windows|没有迁移、试算和正式撤销的事件状态，无法判断何时释放原资源。|比较跨月继承、未确认建议及取消三种情形，未实施周期不变。
94|N|init rescue._tiers|常规排程排除保驾人员，未接入抢修时与空闲人员同层推荐。|保驾和普通空闲在抢修同层，未维护人员按普通可调度处理。
97|P|solve loans.loan_capacity|可比较单位与公司整体改派，未单独固定调出方原案核空闲可借、再保护必做重排。|分别验证空闲直接借和内部调整后可借，两数不能相加。
98|P|run85.run tools.extended_cases.verify|已跑四机组大样例，可使用跨日绝对分钟，但缺多日年修跨班连续施工及日别统计。|七至八天多班接续，逐日核名单、连续工时、滚动24小时和复机。
99|P|history85.matches replan.solve_repair|同指纹可读取旧班表并复验，未实现变动工单后的局部冻结、记忆写入及冷热成对比较。|改一张单和一个可用时段，比较冷启动、精确回放和局部修复可行性及耗时。
100|P|solve protection._policy_errors|继承入口会拒绝在施自动重排，未把已下发变更代价和实绩保护做成三阶段调度。|同清单分别设编制、已下发、在施，核变更数以及锁定不动。
102|N|solve rescue._tiers|未根据是否已扫码开工生成只读的抢修抽调人选。|未开工可延项先于已开工，扫码状态不明应提示而不推断。
103|N|solve rescue._retained|未为抢修抽调筛出仅允许延期且不受必做依赖保护的项目。|P0、P1、P2 与必做链上的 P2 并存，只有孤立 P2 可以抽调。
104|P|init intake._reach|按节点约束排全部单，末端能检查必做链，尚未在选单时递归提升前置项目。|必做单两层前置原为 P2，本次全选，按指定节点开工，原优先级不改。
105|N|solve forecast._defer|无延期到下一窗口可能超周期时的风险提示。|下一窗口超周期或未知均要求确认，原优先级不改。
106|P|build dispatch.validate_dispatch|允许同设备并行，明确互斥仅在复验中拒绝重叠，尚缺主动错排。|同设备两单各30分钟，允许并行与设置互斥分别测完工。
107|T|cost timeline._limits|已有显式待命记录会计入工时，时间轴复核不会用它重置连续工时。主动插单见42。|待命前后各施工，待命超过有效休息阈值也不得清零，超限应拦截。
109|P|choose movements.impact_table|有分机组停机单价和累计工期筛选，未把重点时段保护及移期影响作为方案规则。|设重点机组后优先保护其窗口，未指定时比较总体影响。
110|N|plan85.main forecast._versions|重排读取输入清单，缺曾切实单状态，无法判断改期后应否保持实单口径。|已到第八工作日再延后，仍以原实单与新增减项为准。
111|P|init intake.inspect_plan|能拒绝异常记录，固定整表模式不隔离坏单并继续排其余单，临时补值须另行处理。|隔离异常和受阻项，必做异常不得报按期，临时补值不回写。
112|P|choose alternatives.alternatives|能展示多个目标候选，未依据主目标可配置容差搜索综合权重方案。|零容差与正容差各试一次，综合方案不得越过硬约束或容差。
113|H|regression85.publish tools.full_review.review|原版本留存及 T01 至 T07 属历史交付审查，不能当成 V8.5 缺失算法。|核旧版文件清单、原验收证据和未复跑的长测，不将归档记录当本次实测。"""

ALIASES={
    'solve':'engine85.solve','audit':'engine85.audit','choose':'engine85.choose',
    'init':'allocator85.Allocator.__init__','build':'allocator85.Allocator.build',
    'compact':'allocator85.Allocator.compact','cost':'allocator85.Allocator.cost','pool':'allocator85.Allocator.pool',
}

@lru_cache(None)
def parse_file(path):
    return ast.parse(path.read_text(encoding='utf-8-sig')).body

def locate(ref):
    parts=ALIASES.get(ref,ref).split('.')
    if parts[0].endswith('85'):
        version='V8.5'
        folder=OLD
    else:
        version='V7'
        sub=parts.pop(0) if parts[0]=='tools' else 'planner'
        folder=ROOT/'调度引擎V7'/sub
    path=folder/(parts.pop(0)+'.py')
    body=parse_file(path)
    for part in parts:
        node=next((n for n in body if getattr(n,'name',None)==part),None)
        if node is None:raise ValueError(f'{path} {part} 未找到')
        body=node.body
    return f"{version}/{path.relative_to(ROOT/('调度引擎'+version)).as_posix()} 第{node.lineno}行 {'.'.join(parts)}"

def create(notes):
    with SOURCE.open(encoding='utf-8-sig',newline='') as f:
        all_rows=list(csv.DictReader(f))
    rows=[r for r in all_rows if r['V8.5验证范围']!='本轮有直接证据']
    if len(all_rows)!=116 or Counter(r['V8.5验证范围'] for r in rows)!={
        '本轮仅覆盖部分':44,'本轮仅在继承模块复验':43}:
        raise ValueError('原始范围已改变')
    items={}
    for item in FACTS.splitlines():
        key,kind,refs,desc,accept=item.split('|')
        if key in items:raise ValueError('重复题号 '+key)
        evidence=' / '.join(locate(x) for x in refs.split())
        if key in notes:evidence+='。V8.5 实跑 '+notes[key]
        items[key]=[CATEGORIES[kind],evidence,desc,accept]
    if len(rows)!=len(items) or set(items)!={r['题号'] for r in rows}:
        raise ValueError('87条题号无法逐项对应')
    OUTPUT.parent.mkdir(exist_ok=True)
    cols=['题号','业务口径','V8.5验证范围','原缺口分类','代码依据','缺口说明','建议验收']
    with OUTPUT.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] for c in cols[:3]]+items[r['题号']])
    print('原始分类',dict(Counter(row[0] for row in items.values())))
    for scope in sorted({r['V8.5验证范围'] for r in rows}):
        print(scope,dict(Counter(items[r['题号']][0] for r in rows if r['V8.5验证范围']==scope)))


def probes():
    """Exercise unchanged V8.5 in memory. Negative results characterize the old
    entry point on these inputs, not mathematical infeasibility."""
    sys.path.insert(0,str(OLD))
    from test_engine85 import tiny
    from engine85 import solve
    notes={}
    def fixture():
        d=tiny(5,1)
        p=d['plans'][0]
        p['window']=300
        o=p['orders'][0]
        return d,p,o,o['steps'][0]
    def run(case,expected=True):
        z=solve(case,seconds=2,cap=0)
        if expected:
            if z['status']!='feasible':raise ValueError(z['trace'][:2])
            return next(r for r in z['options'] if r['id']==z['choices']['fast'])
        if z['status']!='unknown' or z['options']:raise ValueError('旧版反例出现新结果，请重新审查')
        return z['trace']
    def check(keys,ok,msg):
        if not ok:raise ValueError(keys+' 与冻结预期不符')
        for k in keys.split():notes[k]=msg

    d,p,o,s=fixture()
    a,b=deepcopy(o),deepcopy(o)
    a.update(id='A',standard='S1')
    b.update(id='B',standard='S2')
    b['steps'][0]['minutes']=60
    o['requires']=[dict(at=1,node=2,order=x) for x in ('A','B')]
    o['steps'].append(dict(s,id='并行'))
    p['orders'].extend([a,b])
    rows=run(d)['rows']
    check('9 10',sorted(x['finish'] for x in rows if x['order']!=o['id'])==[540,570]
          and [x['begin'] for x in rows if x['order']==o['id']]==[570,570],
          '两前置09:00、09:30完成，两条后续均于09:30启动。')
    a['standard']=o['standard']
    trace=run(d,False)
    check('12',any(t['status']=='rejected' for t in trace),'同计划重复标准号，候选遭复验拒收。')
    a['standard']='S1'
    for level in ['P0','P1','P2']:
        o['priority']=level
        run(d)
    o['priority']='P3'
    trace=run(d,False)
    check('23a',any(t['status']=='rejected' for t in trace),'P0、P1、P2 均可输入，P3 无合格输出。')
    o['priority']='P2'
    d['company_calendars']={'检修一部':dict(normal=[[540,720]])}
    for w in d['workers']:del w['normal']
    check('24',min(row['begin'] for row in run(d)['rows'])==540,'移除个人正常班，按09:00起的单位日历开始。')
    d['company_calendars']['检修一部']=dict(shifts={'早':[[540,720]],'晚':[[750,920]]})
    try:
        run(d)
    except KeyError as exc:
        check('33 34',exc.args==('normal',),'只传早晚 shifts，出现 KeyError normal。')
    else:
        raise ValueError('旧版 shifts 行为变化')

    d,p,o,s=fixture()
    d['workers'][0]['history']=[o['standard']]
    worker=run(d)['rows'][0]['crew']['钳工'][0]
    check('19',worker=='W001','仅 W001 有标准项目履历，不传工序扫码即获选。')
    o['steps'].append(dict(s,id='试验',start=2,end=3))
    result=run(d)
    check('47',result['rows'][0]['crew']==result['rows'][1]['crew'],'相同工种的两道连续工序沿用原人。')
    d['scans']=[dict(worker='W001',order=o['id'],begin=0,finish=1439)]
    check('73',run(d)['m']['work']==result['m']['work']==60,'加入跨度1439分钟的扫码字段，维标直接施工仍为60人分，原始扫码不参与计算。')
    d,p,o,s=fixture()
    d['workers'][0]['trades']['焊工']=1
    p['orders'].append(dict(o,id='A',standard='S2',steps=[dict(s,id='施焊',crew={'焊工':1})]))
    rows=run(d)['rows']
    check('21',any(x['crew']=={'焊工':['W001']} for x in rows) and len({x['begin'] for x in rows})==1,
          '唯一兼证人 W001 分配施焊，另选钳工同时开工。')

    d,p,o,s=fixture()
    s['minutes']=120
    for w in d['workers']:w['normal']=[[510,570],[600,660]]
    trace=run(d,False)
    check('35 43',any(x['status']=='unfilled' for x in trace),'可用60分钟两段共120分钟，旧构造无法完成120分钟工序。')
    d,p,o,s=fixture()
    s.update(pre_completed=True)
    o['steps'].append(dict(id='后续',crew={'钳工':1},start=2,end=3,minutes=30))
    trace=run(d,False)
    check('14 15a 15b',any(x['status']=='rejected' for x in trace),
          '首道已完成仍生成施工行，复验拒收。')
    d,p,o,s=fixture()
    del o['briefing']
    o['has_briefing']=True
    trace=run(d,False)
    check('52',any('缺少班组交底' in x.get('why','') for x in trace),'只标需要交底且未填时长，构造缺少班组交底。')
    d,p,o,s=fixture()
    p.update(begin=240,allow_night=False)
    trace=run(d,False)
    p['allow_night']=True
    check('31',any('NIGHT' in x.get('why','') for x in trace) and run(d)['rows'][0]['begin']==270,
          '04:00开窗，许可夜间时04:30开工，禁夜时有白天余量仍未出表。')
    d,p,o,s=fixture()
    p['orders'].append(dict(o,id='A',standard='S2'))
    concurrent=run(d)['rows']
    p['mutex']=[[o['id'],'A']]
    trace=run(d,False)
    check('106',len({x['begin'] for x in concurrent})==1 and any('干涉' in x.get('why','') for x in trace),
          '同设备两单可并排，加互斥后虽有顺排余量仍未出表。')

    d,p,o,s=fixture()
    s['resource_needs']=[dict(pool='吊车',count=1)]
    run(d)
    d['resource_mode']='joint'
    trace=run(d,False)
    d['resources']=[dict(id='吊车1',pool='吊车',units=[p['unit']],available=[[0,1440]])]
    check('49',any('设备' in x.get('why','') for x in trace) and bool(run(d)['rows']),
          '关闭共享资源可排，开启联合且缺台账拒绝，补吊车后可排。')
    d,p,o,s=fixture()
    d['workers']=d['workers'][:1]
    p.update(begin=570,window=90)
    loc=dict(unit=p['unit'],plant=p['plant'],equipment=o['equipment'],worker='W001')
    d['events']=[dict(order='待命1',step='待命',kind='wait',begin=480,finish=600,**loc),
                 dict(order='日修',step='日修',kind='work',begin=450,finish=480,locked=True,trade='钳工',**loc)]
    d['rules'].update(max_work=180,rest=60)
    run(d)
    d['rules']['max_work']=150
    trace=run(d,False)
    d['events']=d['events'][1:]
    check('107',bool(trace) and bool(run(d)['rows']),
          '30分日修、120分待命、30分定修在上限180分时可排，150分时拒绝，去掉待命后恢复。')
    print('实跑关联行数',len(notes))
    return notes

if __name__=='__main__':
    create(probes())
