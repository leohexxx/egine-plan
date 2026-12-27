"""Reconcile each of the eleven open issues with new test identifiers and archive links."""
from collections import Counter
from html import escape as esc
from verify87 import original,read
from build87 import E,HOME,write,v

S='本轮样例验证'
P='仍部分覆盖'
T='待外部联调'
R={
'11':(T,'本地标准修订与审批缺口','临时边只进本次。标准关系由点检提交、另一角色批准，按设备和版本复用，可撤销、追溯。试排工期 60 → 120 → 60 分。','正式授权名单、维标发布和写回要与维护系统联调。','test_local test_version test_dual_role test_reject','搭接/历史.json'),
'23b':(P,'缺分级最优性证据','先固定 P0 与必要前置，依次求 P1、P2 件数和最少人数。50 单筛选得到 1、10、9 单，5 人，三个目标界均闭合。7 单与穷举比对。','精确模型只适用受支持的时间网格。大规模联合选单仍在有限候选中比较。','test_priorities test_priority_dependency','精确/分层及人数界.csv'),
'50':(P,'缺人数下界','固定 8 单证实最少 2 人。核验大例班表并计算独立下界。500 单原窗为 209–742 人，1000 单为 414–1440 人。','大例上下界尚未闭合，不能承诺区间差均可释放。','test_staff test_bound','精确/分层及人数界.csv'),
'51':(S,'缺联动展示与对账','三套排程均按人员事件切片。施工含交底、占用含转场、待命三条曲线可查时段、工种峰值和个人安排。样例施工 960、转场 90、待命 150 人分。','已登记的待命单列，空白时段不自动认作待命。工种峰值只统计实际施工。','test_wait test_lifecycle','移窗/逐时人数.csv'),
'67':(P,'日修冲突处理缺口','单人独立日修可调时或换人，在施按已确认实绩、可中断和换人属性试排。未开工的整组日修可整体平移，锁定一人则整组不动。','整组平移需声明全员名单。多人在施或有关联工序时需提供完整计划，无法从简单占用还原。','test_daily test_joint_daily test_locked test_in_progress_daily test_no_change test_hours','动态/日修移位.json'),
'68':(S,'缺在施抢修影响试算','允许空闲与保驾优先，保留必做前置。双机组实绩后调人抢修 60 分钟，精轧延后 60 分钟，卷取不延。原停机基准和外部限制重新校验。','已知时长才给定量影响。未知时长或无法续排需人工协调。任何延长都只出建议。','test_parallel test_preferred test_protected test_external_limits test_same_unit_extension','动态/双机组抢修.json'),
'81':(S,'缺多机组联合移窗','先试原窗口、再试可延期选单，仍放不下才联动多台。四机组固定一台、另三台错峰，16 单保留，转场 90 人分。','按时间步、搜索时域和试排预算给出可行建议。达到预算仍找不到，不判定无解。','test_skip test_multi test_extension test_priority_dependency','移窗/机组逐案对照.csv'),
'82':(S,'缺联合窗口边界','禁移、限移、允许及禁止区间、外部有效版本、相对工序时间、同机组冲突均核对。未维护范围时按可配置时域试算。','无明确范围时默认在前后各 24 小时探索。试算范围不代表厂部许可。','test_bounds test_external test_relative test_same_unit test_safety','移窗/联合排程.json'),
'99':(S,'缺持久化、变更修复和成对实测','跨进程保存。逐次重验资质、工时和转场。500 单人员停用后保留 499 单。两轮冷热顺序互换，另测 3 组人员变更，共回放 18 份结果。','冷热比较针对相同输入，变化大时修复加重算可能更慢。固定清单且未下发才允许自动复用。','test_altered_order test_persistence test_previous_work test_metadata_repair test_two_plants','记忆/冷热实测.csv'),
'100':(S,'缺在施进度保护','编制可复用历史，下发保留原安排，施工后冻结实绩、转场和已交底人员，按实际进度安排余量。早完、延误、临时抽调均复核。','需要已确认的实绩片段。现场接口未接入，扫码不推算工序工时。','test_snapshot test_real_progress test_handover test_lifecycle','动态/动态验收.csv'),
'109':(S,'缺调整影响比较','支持逐次重点保障。按提前、推迟、延长和单次移动设置影响分，保留多方案。示例得分 450、540、540，另验无重点和重点可保留情形。','权重为试算参数，并非损失金额。需厂部给出权重与最终决策。','test_protect test_multi','移窗/机组逐案对照.csv')}


def main():
    original()
    old=read(HOME.parent/'调度引擎V8.6/evidence/116条合并复核.csv')
    legacy=read(E/'回归/regression/原116项逐条复验.csv')
    tests=read(E/'V8.7专项验收.csv')
    assert len(tests)==v.read(E/'本轮复验.json')['total'] and all(t['结果']=='通过' for t in tests)
    assert len(R)==11 and {x['题号'] for x in old if x['本轮范围']=='仍部分覆盖'}==set(R)
    headings=['题号','业务口径','V8.6范围','V8.7核查','原用例复验','原代表用例','原缺口','本轮核查内容','限制与待办','专项测试或既有凭证','本轮证据']
    rows=[]
    for before,prev in zip(old,legacy,strict=True):
        n=before['题号']
        assert n==prev['题号'] and prev['业务口径']==before['业务口径']
        if n in R:
            now,gap,work,left,ids,path=R[n]
            assert (E/path).is_file()
            names=[x['测试名'] for x in tests if x['测试名'].split('.')[-1] in ids.split()]
            assert {s.split('.')[-1] for s in names}==set(ids.split()),n
            evidence=' / '.join(names)
        else:
            now='既有样例复验' if before['本轮范围'] in ('原29条直接证据与回归','样例已验证') else before['本轮范围']
            gap='—'
            work=before['说明'] if n!='113' else '既有交付记录核实。本轮另存 V8.6，独立开发 V8.7。'
            left=prev['核实内容及限制']
            evidence='V8.6 归档相对路径　'+before['凭证']
            path='回归/regression/原116项逐条复验.csv'
        rows.append([n,prev['业务口径'],before['本轮范围'],now,prev['用例结果'],prev['代表测试'],gap,work,left,evidence,path])
    write(E/'116条合并复核.csv',headings,rows)
    write(E/'11条逐项处置.csv',headings,[r for r in rows if r[0] in R])
    counts=Counter(r[3] for r in rows)
    print(counts)
    doc=(HOME/'report87.tpl').read_text(encoding='utf8')
    fragments=[]
    for n,name,previous,now,ok,rep,gap,work,left,tests,path in rows:
        style='seen' if now==S else 'pending' if now in (P,T) else ''
        fragments.append(f"""<details data-id="{n}" data-status="{now}" data-focus="{int(n in R)}">
<summary><b>{n}</b><span>{esc(name)}</span><i class="{style}">{esc(now)}</i></summary>
<section><p>{esc(work)}</p><aside>{esc(left)}</aside>
<p>V8.6　{esc(previous)}　·　{esc(gap)}<br>原用例 {esc(rep)}　{ok}</p>
<small>{esc(tests)}</small><p><a href="evidence/{esc(path)}">查看本轮证据 ↗</a></p></section></details>""")
    rendered=doc.replace('@@ROWS@@','\n'.join(fragments)).replace('@@COUNT@@',str(len(read(E/'V8.7专项验收.csv'))))
    rendered=rendered.replace('@@OPTIONS@@',''.join(f'<option value="{k}">{k}　{v}</option>' for k,v in counts.items()))
    (HOME/'V8.7业务验收.html').write_text(rendered,encoding='utf8')


if __name__=='__main__':main()
