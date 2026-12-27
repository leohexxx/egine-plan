"""Create an offline interactive comparison and human-readable results from replayed evidence."""
from bench import ROOT,OUT,read,digest,SHORT,MAIN
from collections import Counter
from statistics import median
import json

LAB=dict(T01H="T01H · 短班 6 单",T02="T02 · 短班 30 单",S150="S150 · 150 单 / 12 秒",
    S150L="S150L · 150 单 / 60 秒", S500="S500 · 短班 500 单",S1000="S1000 · 短班 1000 单",
    S500N="S500N · 500 单变化 10%",S1000F="S1000F · 1000 单变化 40%",
    J30="J30 · 双机组 30 单",J100="J100 · 四机组 100 单",J100K="J100K · 100 单重点保障",
    J500="J500 · 四机组 500 单",J1000="J1000 · 四机组 1000 单",F500="F500 · 高炉 16 小时")
NAMES=dict(SGS="多起点 SGS",GA="遗传 GA",SA="模拟退火 SA",TS="禁忌 TS",ALNS="ALNS",CP="CP-SAT",
     MIP="MILP",GA_ALNS="GA＋ALNS",ALNS_CP="ALNS＋CP-SAT",GA_CP="GA＋CP-SAT",ALNS_MIP="ALNS＋MILP")


def table(header,rows):
    def line(r):
        return "| "+" | ".join("—" if x is None else str(x) for x in r)+" |"
    return "\n".join([line(header),line(["---"]*len(header))]+[line(r) for r in rows])


def substats(rows):
    out=[]
    for m in SHORT:
        rr=[x for x in rows if x['method']==m]
        if not rr:continue
        w=Counter(x['versus_ga'] for x in rr)
        out.append(dict(name=m,n=len(rr),ok=sum(r['ok'] for r in rr),scope=sum(r['top_scope'] for r in rr),
              time=sum(r['top_finish'] for r in rr),top=sum(r['top'] for r in rr),seed=sum(r['seed_only'] for r in rr),
              w=w['win'],t=w['tie'],l=w['loss'],na=w['both_missed']))
    return sorted(out,key=lambda q:(-q['top'],-q['scope'],-q['ok']))


def digest_results(data):
    return digest(dict(groups=data["groups"],evidence=data["evidence"],oracle=data["oracle"]))


def guidance(data):
    rows=data['evidence']
    cards=[]
    actions=[]
    for title,rr in [
        ("短班 · 150 至 1000 单",[x for x in rows if x["family"]=="short" and x["orders"]>=150]),
        ("联合 · 30 至 100 单",[x for x in rows if x["family"]=="joint" and x["orders"]<=100]),
        ("联合 · 500 至 1000 单",[x for x in rows if x["family"]=="joint" and x["orders"]>=500])
    ]:
        stats=substats(rr)
        best=stats[0]
        winners=[x for x in stats if x['top']==best['top']]
        word='、'.join(NAMES[x['name']] for x in winners) if len(winners)<4 else f"{len(winners)} 种方法并列"
        cards.append([title,word,f"完整目标最佳 {best['top']} / {best['n']} 组，含并列。"])
        actions.append([title,word+" 的完整目标最佳次数最多，请结合逐组结果选择。"])
    path=ROOT/'本次解读.json'
    if path.exists():
        interpretation=read(path)
        if interpretation["tested"]==digest_results(data):
            return interpretation["cards"],interpretation["actions"]
    return cards,actions


def write():
    d=read(OUT/'report.json')
    rows=d['evidence']
    assert len(rows)==306 and len(d["groups"])==30 and len({x["input"] for x in rows})==13
    assert set(x["case"] for x in rows)==set(LAB)
    cards,actions=guidance(d)
    oracle=d['oracle']
    rcp=oracle['results']['CP']['matched']
    rmip=oracle['results']['MIP']['matched']
    limit_late=max(max(x["elapsed"]-x["seconds"],0) for x in rows)
    checked=sum(x["verified_optimal"] for x in rows)
    targets=sum(g["optimal"] for g in d["groups"])
    checks=[
        f'复核 V7 清单中的 {d["files_checked"]} 份原文件和本次求解源码。每组使用完全相同的输入指纹、种子和时限，计时区间互不重叠。',
        f'{d["total"]} 次计时中 {d["verified"]} 次按时提交合格排班。重新检查每次首解和最终方案的工序、人员、时段与目标。{d["total"]-d["verified"]} 次未按时交出方案，不推断无解。',
        f'{checked} 次取得短班完整目标的最优证明，覆盖 {targets} 个配对组。局部最优、同质人员聚合与联合动作组合均不计为全局证明。',
        f'另对 39 个微型样例独立穷举 {oracle["legal"]:,} 种合法安排。限时 {oracle["budget"]} 秒，33 个可行样例中 CP-SAT 命中 {rcp} 个最优解，MILP 命中 {rmip} 个。6 个不可行样例未误报可行。',
        f'另用一份缺少合格焊工的联合清单做反例。{len(oracle["shortage"])} 种方法均未交出假可行排班。该组和 {oracle["runs"]} 次微型测试均未混入主赛成绩。',
        f'各方法累计计算 {d["elapsed"]/3600:.2f} 小时。{d["overrun"]} 次从函数返回时已比预算多用 0.05 秒以上，最大多用 {limit_late:.2f} 秒。仅比较截止前已提交的方案。',
    ]
    if (ROOT/"本次解读.json").exists() and read(ROOT/"本次解读.json")["tested"]==digest_results(d):
        checks.append("正式试验使用开跑时的 V7。期间同级源码有更新，用更新版独立复验 302 份首解和 302 份末解，604 次合法性、分数及用人等统计全部相符。没有在更新版重测速度。")
    limits=[
        '算法内部建模、构造、搜索和自检计时。读取输入、预载库、主控复验及写盘另计。计时上限控制可计分的提交时刻，未强制终止底层函数。中间提升仅存目标轨迹与摘要。',
        '短班和联合排程使用各自适用的 V7 规则。联合 CP-SAT、MILP 在构造解上组合调整动作，实际受限于候选生成。短班大模型可能采用人员聚合。各法同等预算，初始解策略和内部算法不同。',
        '大规模联合样例各一个种子。多种子只检验同一清单的搜索波动。受样本、目标和时间预算限制，不能推断真实年修的最优方法，也不能将当前排序套用于最少人数和最少加班目标。'
    ]
    rich=dict(d,**dict(lab=LAB,names=NAMES,cards=cards,actions=actions,checks=checks,limits=limits))
    body=json.dumps(rich,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    html=(ROOT/'展示模板.html').read_text(encoding="utf-8")
    assert html.count('__PAYLOAD__')==1
    (ROOT/'算法对照报告.html').write_text(html.replace('__PAYLOAD__',body),encoding="utf-8")
    md=['# V7 定年修算法选型实测','[可筛选报告](算法对照报告.html) · [逐次实测](逐次实测.csv) · [方法和试验协议](方法和试验协议.md) · [复现步骤](README.md)',
        '## 管理结论']+['**'+a+'**　'+b for a,b in actions]+[
        '## 如何读表',
        '13 份 V7 合成清单，其中一份做两种预算。按清单、随机种子、时限分为 30 组。每次先满足必做及前置，再依次比较优先实施数、允许延期实施数、停机分钟和罚分。数目取大，时间和罚分取小。同组并列都计入最佳，不把分钟与单据数相加。',
        '短班工期是相对于停机开始的复机分钟。联合工期将每个计划停机分钟相加，不代表最后一台机组的复机时刻。两类模型的软约束罚分定义不同。胜平负均相对于同组遗传算法。两边都未交解时单独标注。']
    for text,rr in [
         ('短班 6 与 30 单',[x for x in rows if x['family']=='short' and x['orders']<=30]),
         ('短班 150 至 1000 单，含 60 秒对照',[x for x in rows if x['family']=='short' and x['orders']>=150]),
         ('联合 30 与 100 单',[x for x in rows if x['family']=='joint' and x['orders']<=100]),
         ('联合 500 至 1000 单，含高炉',[x for x in rows if x['family']=='joint' and x['orders']>=500])]:
        md.extend(['## '+text,table(['方法','交解/组','项目最佳','含工期最佳','完整最佳','胜/平/负','双方未交'],[
          [NAMES[x["name"]],f"{x['ok']} / {x['n']}",x["scope"],x["time"],x["top"],f"{x['w']} / {x['t']} / {x['l']}",x["na"]] for x in substats(rr)])])
    md+=['## 每份清单实际排入的数量',
        '选固定种子 113 展示，未从多个种子挑最好成绩。每格按优先实施、允许延期、合计的顺序显示。粗体表示完整目标最佳，含并列。含同优先级的必要前置时，仍按委托单原优先级计数。',
        table(['清单','秒']+[NAMES[m] for m in ['GA','ALNS','CP','MIP','GA_ALNS','ALNS_CP']],[
            [c,next(q['seconds'] for q in rows if q['case']==c)]+[counts(next(q for q in rows if q['case']==c and q['method']==m and q['seed']==113))
            for m in ['GA','ALNS','CP','MIP','GA_ALNS','ALNS_CP']] for c in LAB])]
    md+=['## 多机组和高炉的时间表现',
        '下表的 60 秒与 300 秒列为长跑过程中的当时最佳入选总数。空白横杠表示预算覆盖时尚未取得合格解，“未设”表示原预算更短。该时点的中间改善只记录指标，不代替按该时限独立重跑。首解可能是规则构造，精修贡献另列。',
         table(['场景','方法','首解秒','60 秒','300 秒','最终合计','停机分','去重人数','转场人分','联合仅规则','精修提升次数'],[
           [c,NAMES[x['method']],fmt(x["first_at"]),at(x,60),at(x,300),x["count"],x["finish"],x["people"],x['transfer'],"是" if x["seed_only"] else ("否" if x['ok'] else "未交解"),x['exact_gain']]
           for c in ('J500','J1000','F500') for x in sorted([z for z in rows if z['case']==c],key=lambda j:(not j['ok'],j['rank'] or []))])]
    md+=['## 逐组结果',
        table(['样例','种子','限时秒','合格数','P1','P2','合计','分钟','罚分','完整最佳方法','有全局证明'],[
          [g["case"],g["seed"],g["budget"],str(g["valid"])+'/'+str(g['methods']),*([-g["best"][0],-g["best"][1],g["selected"],g["best"][2],g["best"][3]] if g["best"] else [None]*5),
           '、'.join([NAMES[k] for k in g['winners']]),'有' if g["optimal"] else '无'] for g in d["groups"]])]
    md+=['## 正确性与证据']+['- '+x for x in checks]+[table(['方法','可行中交解 / 33','全目标命中 / 33','证明无解 / 6'],[
        [NAMES[k],v.get('feasible',0),v.get('matched',0),v.get('proved_infeasible',0)] for k,v in oracle["results"].items()])]
    md+=['## 判断边界']+limits+['## 研究依据',
        '多技能、先后关系、日历及部分可中断的建模参考 [Povéda 等，CP 2023](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.CP.2023.31)。邻域破坏与修复参考 [Muller 等的资源受限项目调度研究](https://orbit.dtu.dk/en/publications/an-adaptive-large-neighborhood-search-algorithm-for-the-resource-/)。其余文献、开源接口与实际模型差异见[方法和试验协议](方法和试验协议.md)。',
        '本次环境为 '+d['environment']['cpu']+'，逻辑处理器序号 6。正式对照从 '+d['start']+' 至 '+d['end']+'。']
    (ROOT/'算法选型结论.md').write_text('\n\n'.join(md)+'\n',encoding='utf-8')
    print('已写入 HTML 和 Markdown',digest_results(d))


def counts(x):
    if not x["ok"]:return "未交"
    s=f"{x['p1']}/{x['p2']}/{x['count']}"
    return "**"+s+"**" if x["top"] else s


def fmt(t):return round(t,2) if t is not None else None
def at(x,t):
    if x['seconds']<t:return '未设'
    q=x['at'+str(t)]
    return q[0] if q else None

if __name__=="__main__":write()
