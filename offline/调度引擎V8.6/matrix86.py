"""Join evidence by the original question ID. Keep limitations explicit."""
from pathlib import Path
import csv,collections,html,json,re
P=Path(__file__).resolve().parent/'evidence'

def read(name):
    with (P/name).open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))

def save(name,rows):
    with (P/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)

def check(x,why):
    if not x:raise ValueError(why)

verdict={}
A='样例已验证'
B='仍部分覆盖'
X='待外部联调'
H='历史交付复核'
def put(ids,scope,how,ev):
    for n in ids.split():
        check(n not in verdict,n)
        verdict[n]=[scope,how,ev]

def test(ids,how,names,scope=A):
    put(ids,scope,how,'本轮测试.txt / '+'、'.join('test_'+t for t in names.split()))

test('2a 22 104','选单独立于固定清单，保留必做及递归前置，可在副本重新给出取舍。','priority')
test('23b','对已找到的合格候选按必做、优先、允许延期逐层比较。多机组启发式搜索没有逐层数量最优证明。','priority',B)
test('30 112','输出工期、允许窗口内低加班、容差内加权平衡选择。实测容差改变借调选择，尚未做现场权重标定。','tolerance choices night')
test('31 32','禁夜主动避让；允许夜间施工时，夜班与额外加班分钟各自核对。','night')
test('33 34','两班或三班模板、指定及自由选择和授权平移。班次按个人日历整体选择，跨日轮换可预先列明。','flex annual')
test('35 36','中断、替换四种组合各验证；无人等待连续不派人。','switches segments')
test('37 41','首次开工、同岗接班、跨厂接班和有效休息后再接班分别核算，已转场不叠加。','single_relief travel_once after_rest_arrival annual')
test('42 107','扣除穿插工作后剩余的显式待命计工时，不能重置连续计时。','wait')
test('43','检验中断复工、等待期别单穿插及完工节点。','pause switches')
test('44','最小段硬限与可调拆分罚分并用。相同30分钟容差下，罚分从0调至20可切换为无中断班表。','segments split_penalty')
test('45','末段可短；首段不足拒收；本就短的工序整段施工。','segments')
test('46','两人连续施工只替换一人，每段工种人数及等级均须符合；换人代价参与综合评分。','single_relief switches')
test('48','按相似可用期及技能分组，在同工种条件相同的样例轮派。','priority_pressure')
test('50','保留同工期低投入候选。与可手算小例核对，未穷举大样本最少人员。','priority_pressure',B)
test('51','输出工种峰值和施工、转场占用、待命时间轴，未验全部工种与历史三曲线图形联动。','pause wait priority_pressure',B)
test('52','标志有交底即默认30分钟，15分钟网格独立，按实际名单合并。','brief')
test('56','临时跨组只复用已存在且地点正确的到岗准备段；缺记录不得凭空假设。','temporary')
test('59 60 61 62 63 64 65','接入单计划三档缺口、模拟单工种增援、分段复用、补人及占用分钟、原班与授权加班延期；未找到解不当作零缺口。','thresholds support_again')
test('67','日修查询服从定修与锁定，抢修按对象优先推荐。未直接移动已排日修或打断在施任务。','return emergency',B)
test('68','指定抢修人员及占用时间后，试算单机组未开工计划的停机延长。未知时长、多机组或在施仍转管理确认。','emergency',B)
test('69 70','在副本列出延期推荐、其他备选与依赖链，管理人员可保留或排除后重算。','priority')
test('81 82','先试原窗口和选单，必要时按候选偏移逐机组测算、尊重硬限制。未自动枚举无限制的移期范围或联合移动多台。','units priority',B)
put('83',X,'保留已有外部结果校验和异常拦截。未接生产、物流、能介系统的实际 API，需测接口时效、权限及回传。','单日补测/V85单日逐条补测.csv / test_83_external')
test('97','锁住调出方班表先试空闲支援，再评估内部调整。原必做单始终保留，两个场景不相加。','donor')
put('98',A,'单日四机组500/1000单独立复跑，年修按7天、405人实排并独立验算，仍为合成规模。','年修审计/独立核算.csv / 扩量/500.json / 扩量/1000.json')
test('99','同输入历史复核，改一单尝试保留其他工序，原人失效退回全算。未做持续记忆库训练和冷热成对速度试验。','choices repair',B)
test('100','锁定人员和时段、统计下发后变更并在综合评分扣分，执行阶段拒绝自动重排。实际施工超前滞后的全流程未联调。','donor repair',B)
test('106','同设备并行与明确互斥后自动调整先后均验证。','mutex')
test('109','有重点机组时优先保障，移期候选保留替代方案。未对所有方案做整体生产影响估价。','units',B)
put('113',H,'旧版本交付条目依原验收记录复核。本轮另存 V8.5 并在独立目录开发。','回归/regression/原116项逐条复验.csv / 回归/回归汇总.json')

def build():
    old=read('87条原始缺口.csv')
    answers=dict(verdict)
    full=read('回归/regression/原116项逐条复验.csv')
    check(len(old)==len({r['题号'] for r in old})==87,'范围')
    check(len(full)==len({r['题号'] for r in full})==116 and all(r['用例结果']=='通过' for r in full),'旧条目')
    software=(P/'本轮测试.txt').read_text(encoding='utf8')
    check(software.strip().endswith('OK'),'新测试')
    for name in ['开单/V86开单验收.csv','计划/计划扫码验收.csv','抢修/抢修验收.csv']:
        for x in read(name):
            k=x['题号']
            check(x['结果'].startswith('通过'),name)
            if k not in answers:
                desc=x.get('核查范围') or x.get('验收范围') or x['结果'].replace('通过 · ','')
                note=x.get('限制') or ''
                answers[k]=[A,desc+('。'+note if note else ''),name+' / '+(x.get('用例') or x.get('测试') or x.get('证据'))]
    for k,desc in {
            '11':'临时节点依赖、隔离、撤销与修订申请已试算。正式维标写回仍由维护端完成。',
            '13':'区分保留、临时授权解除及申请修订，不自动删除维标。',
            '18':'按标准项目记录经历，保留个人及班组统计，同等条件下再择优。',
            '105':'超周期风险提醒，保留原优先级。'}.items():
        answers[k]=[B if k=='11' else A,desc,answers[k if k!='18' else '78'][2] if k!='18' else '计划/计划扫码验收.csv / 抢修/抢修验收.csv / 单日补测/V85单日逐条补测.csv']
    for k in ['21','23a','24','47','49']:
        x=next(r for r in old if r['题号']==k)
        answers[k]=[A,x['代码依据'].split('V8.5 实跑')[-1].strip(),'87条原始缺口.csv / audit_old86.py']
    updated=[]
    for x in old:
        k=x['题号']
        state,how,ev=answers[k]
        if ev.startswith('本轮测试'):
            for fn in ev.split(' / ')[1].split('、'):
                check(fn+' (' in software,fn)
        check((P/ev.split(' / ')[0]).exists(),ev)
        updated.append({'题号':k,'业务口径':x['业务口径'],'原覆盖范围':x['V8.5验证范围'],'原缺口分类':x['原缺口分类'],
                        '原缺口说明':x['缺口说明'],'本轮结果':state,'处理和剩余边界':how,'复核证据':ev,
                        '原代码依据':x['代码依据'],'验收方法':x['建议验收']})
    save('87条逐项处置.csv',updated)
    index={x['题号']:x for x in updated}
    save('116条合并复核.csv',[{'题号':x['题号'],'业务口径':x['业务口径'],'历史用例':x['用例结果'],
                         '本轮范围':index[x['题号']]['本轮结果'] if x['题号'] in index else '原29条直接证据与回归',
                         '说明':index[x['题号']]['处理和剩余边界'] if x['题号'] in index else x['核实内容及限制'],
                         '凭证':index[x['题号']]['复核证据'] if x['题号'] in index else '回归/regression/原116项逐条复验.csv / '+x['代表测试']}
                         for x in full])
    print(collections.Counter(x['本轮结果'] for x in updated))
    print('待完善',','.join(x['题号'] for x in updated if x['本轮结果']==B))
    return updated

if __name__=='__main__':
    build()
