"""Offline HTML. No telemetry, remote assets or executable data."""
from html import escape
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]


def demo(k):
    return json.loads((ROOT/f"results/demo/{k}.json").read_text("utf8"))


def h(s):
    return escape(str(s)) if s is not None else "—"


def table(head,rows):
    header="".join("<th>"+h(v)+"</th>" for v in head.split())
    data="".join("<tr>"+"".join("<td>"+h(x)+"</td>" for x in row)+"</tr>" for row in rows)
    return f'<div class="tab"><table><thead><tr>{header}</tr></thead><tbody>{data}</tbody></table></div>'


STYLE="""
:root{--ink:#122f36;--blue:#006963;--muted:#50666f;--line:#d8e2e4}*{box-sizing:border-box}
body{margin:0;background:#f1f5f5;color:var(--ink);font:15px/1.75 "Microsoft YaHei",system-ui,sans-serif}
main,header>div,nav>div{margin:auto;max-width:1180px;padding:0 28px}
header{color:white;background:#102f38;padding:36px 0 50px;border-top:5px solid #39c5a9}
header small{color:#94d8cc;letter-spacing:1px}h1{font-size:clamp(27px,4vw,46px);margin:9px 0;line-height:1.35}
header p{margin:0;color:#c0d4d9}h2{font-size:24px;line-height:1.4;margin:0 0 16px}
h3{margin:22px 0 8px;font-size:17px}p{margin:9px 0}a{color:var(--blue);text-decoration:underline;text-underline-offset:3px}
nav{background:white;border-bottom:1px solid var(--line)}nav div,.links{display:flex;flex-wrap:wrap;gap:9px 24px}
nav div{padding:15px 28px}nav a{text-decoration:none;font-weight:700}
section{margin:22px 0;background:white;padding:26px 30px;border:1px solid var(--line);border-radius:12px}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:22px 0}
.cards div{background:white;border:1px solid var(--line);padding:15px 22px;border-radius:10px}
.cards b{display:block;font:600 33px/1.3 system-ui;color:var(--blue)}
.tab{overflow:auto;margin:12px 0 14px}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:9px 11px;border-bottom:1px solid #e1e9e9;white-space:nowrap}
th{background:#edf4f4;font-weight:600}tbody tr:hover{background:#f3faf9}
.warn{background:#fff5df;color:#784a0c;border-left:4px solid #dfa64a;padding:12px 16px;margin:16px 0}
button,select,input{font:inherit;padding:6px 12px;background:white;color:var(--ink);border:1px solid #99afb4;border-radius:6px;max-width:100%}
#matrix td:nth-child(2),#matrix td:last-child{white-space:normal;min-width:180px}#matrix td:last-child{min-width:290px}
#matrix tr[data-scope="部分覆盖"] td:nth-child(3){color:#995209}
#matrix tr[data-scope="样例覆盖"] td:nth-child(3){color:#006963}
details summary{cursor:pointer;color:var(--blue);font-weight:600}small,footer{color:var(--muted)}footer{margin:28px 0 50px}
@media(max-width:730px){.cards{grid-template-columns:1fr 1fr}.cards div{padding:12px}main,header>div,nav>div{padding-left:14px;padding-right:14px}section{padding:18px 14px}}
@media print{nav,input,select{display:none}.tab{overflow:visible}body{background:white}th,td{white-space:normal;font-size:10px;padding:3px}tr{break-inside:avoid}}
"""
SCRIPT="""const query=document.querySelector('#query'), filter=document.querySelector('#filter');
function refresh(){let visible=0;for(const tr of document.querySelectorAll('#matrix tbody tr')){
tr.hidden=(filter.value!=='全部'&&tr.dataset.scope!==filter.value)||!tr.textContent.toLowerCase().includes(query.value.trim().toLowerCase());
if(!tr.hidden)visible++;}document.querySelector('#visible').textContent='显示 '+visible+' 条';}
query.oninput=filter.onchange=refresh;refresh();"""


def render(report,cases):
    n=report["tests"]
    counts=report["coverage"]
    cards="".join(f'<div><b>{h(v)}</b>{h(t)}</div>' for t,v in [
        ("回归测试通过",n),("样例覆盖",counts.get("样例覆盖",0)),("部分覆盖",counts.get("部分覆盖",0)),("按首版边界保留",counts.get("边界保留",0))])
    rows=[]
    for name,i,title in [("T01_hours",0,"逐级选单后最早复机"),("T01_hours",1,"综合平衡 · 容差 30 分钟"),
                         ("T01_people",0,"6 单全做 · 去重人数最少")]:
        r=demo(name)["solutions"][i]
        rows.append([title,len(r["selected"]),r["resume"],r["people"],r["peak"],r["cost"],
                     "已核" if r["timeline"]["ok"] else "未配置"])
    t1=table("方案 完成单数 复机分钟 去重人数 同时施工峰值 匹配罚分 个人工时",rows)
    fixed=demo("gaps")["tiers"]
    gt=table("累计目标清单 新增焊工 增援人分钟 原日历延长分钟 放宽加班后延长分钟",
           ([label,r["support"]["primary"]["added"],r["support"]["primary"]["added_minutes"],
             r["normal"]["extension"],r["adjusted"]["extension"]]
            for label,r in zip(("必须实施","再含优先实施","再含允许延期"),fixed)))
    support=table("目标清单 模拟人员 单号 到岗分钟 释放分钟",
           ([r["scope"],wid,s["order"],s["begin"],s["finish"]]
            for r in fixed for wid,w in r["support"]["primary"]["support"].items() for s in w["periods"]))
    tiered=json.loads((ROOT/"results/tiered/summary.json").read_text("utf8"))
    gt_large=table("委托单数 最少人数 增援人数 原日历延长分钟 调整加班后延长分钟",
         ([x["bounds"]["orders"],x["support"]["people"],x["support"]["added"],x["normal"]["extension"],x["adjusted"]["extension"]] for x in tiered["tiers"]))
    company=demo("dispatch")
    duty=table("人员 起始分钟 结束分钟 作业 单号 岗位",
          ([e["worker"],e["begin"],e["finish"],dict(work="施工",briefing="交底",transfer="转场").get(
               e["kind"],e["kind"]),e.get("order"),e.get("trade","—")]
           for e in sorted(company["timeline"]["events"],key=lambda x:(x["worker"],x["begin"]))))
    chart=table("起始分钟 结束分钟 施工含交底 施工及转场 待命 其中转场",
           ([r[k] for k in ("begin","finish","construction","occupied","wait","transfer")]
            for r in company["timeline"]["curves"]))
    emergency=table("推荐人 工种 来源 最早出发分钟 可用至分钟 需核实",
           ([p["worker"],p["trade"],("保驾或空闲","未开工可延期","已开工可延期")[p["tier"]],
             p["depart"],p["available_until"],"是" if p["needs_confirmation"] else "—"]
            for p in demo("rescue")["selected"]))
    fore=table("计划号 机组 类别 日期 阶段 单据数 需求量 提示",
         ([p["plan"],p["unit"],p["category"],p["date"],p["phase"],p.get("actual_count"),
           p.get("demand_count")," / ".join(p["notes"])] for p in demo("forecast")["plans"].values()))
    ext=table("样例 机组数 人员库 实际人数 委托单 工序 负例拒绝数 核验秒",
        ([r["code"],len(r["plans"]),r["pool"],r["participants"],r["orders"],r["steps"],
         len(r["negative_rejections"]),round(r["seconds"]["audit"],3)] for r in report["extended"]))
    bench=table("每例单数 算法 运行数 分级完成数相同 再同复机 全目标相同 中位秒",report["benchmark"]["baseline"])
    timing=table("样例 预算秒 首解秒 已排单数 P1 P2 施工人数 匹配罚分",report["benchmark"]["timed"])
    matrix=""
    for row in cases:
        target=(f'<a href="{h(row["file"])}" title="{h(row["test"])}">{h(row["result"])}</a>'
                if row["file"] else "未测试")
        matrix+=f"""<tr data-scope="{h(row['scope'])}"><td>{h(row['id'])}</td>
        <td>{h(row['title'])}</td><td>{h(row['scope'])}</td><td>{target}</td>
        <td><a href="{h(row['source'])}">{h(Path(row['source']).stem)}</a></td><td>{h(row['note'])}</td></tr>"""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<link rel="icon" href="data:,"><meta name="viewport" content="width=device-width,initial-scale=1"><title>定年修排程 V7 · 验收记录</title><style>{STYLE}</style></head>
<body><header><div><small>钢铁设备检修　/　调度引擎 V7　/　{h(report['time'][:10])}</small>
<h1>定年修排程验收记录</h1><p>合成样例回归通过　·　正式派工前仍需现场回放　·　原业务数据未写回</p></div></header>
<nav><div><a href="#choose">方案比较</a><a href="#units">联合调度</a><a href="#evidence">算法实测</a><a href="#check">116 条核查</a><a href="#files">底表与复跑</a></div></nav>
<main><div class="cards">{cards}</div>
<section><h2>原 22 项业务复核与千单实测</h2>
<p>原 22 项中，{report['expansion']['delta']['scopes']['样例覆盖']} 项已有样例覆盖，{report['expansion']['delta']['scopes']['部分覆盖']} 项仍部分覆盖。逐项可查原先缺什么、这次改了什么、现场还需提供哪些信息。</p>
<div class="links"><a href="扩容复验.html">查看 22 项与遗传算法实测 →</a><a href="results/expansion/22项复核.csv">22 项对照表</a><a href="data/现场回放采集表.xlsx">现场回放采集表</a><a href="data/现场回放填写示例.xlsx">填写示例</a><a href="docs/现场回放采集.md">填报说明</a></div></section>
<section id="choose"><h2>6 张单全做，最快复机和最省人相差 1 小时</h2>
<p>冷轧样例的停机窗口为 360 分钟，交付和试车各留 30 分钟。A 是必须实施项目，B、D 是必要前置。时刻按停机后经过的分钟数显示。</p>
{t1}<p>最快方案与平衡方案都安排了 6 人。多留 30 分钟可把匹配罚分从 2 降到 0。若以去重人数最少为目标，短班算例用 4 人、300 分钟完成。匹配罚分只反映样例履历和主工种偏好。</p>
<div class="links"><a href="results/demo/T01_hours.html">双方案甘特图</a><a href="results/demo/T01_people.html">最少人数明细</a>
<a href="results/demo/T01_invalid.html">必做前置缺工时</a><a href="results/demo/T01_patch.html">临时补值后重算</a></div>
<h3>另一组 3 单样例，窗口固定为 180 分钟</h3>{gt}
<p>三行是三个独立问题，人数不能相加。三种范围分别验过补人、原日历延长和调整加班后延长，共九次个人工时复核。模拟焊工只表示缺口，未承诺有人可借。</p>
<details><summary>查看增援到岗和释放时间</summary>{support}<a href="results/demo/gaps.json">分层排班及日历复核</a></details>
<h3>150 单、150 人，缺口取决于工种</h3>{gt_large}
<p>这组等长工序样例按工种算出用人下界，再用完整班表实现下界。120 单总人数看似只差 10 人，但实际要增援 12 人，因为并非所有人都能顶替紧缺工种。维持原人员和窗口最多完成 105 单。这批数据与下方的随机限时试验不同。</p>
<div class="links"><a href="docs/T03分层.md">手算与核验</a><a href="results/tiered/summary.json">分层测算摘要</a></div></section>
<section id="units"><h2>两台机组共用人员时，谁可以支援</h2>
<p>各单位单独试排时，甲单位的常规人员没有可用焊工。公司统筹后，乙单位 W3 可在 660 至 720 分钟支援 B 单。这里从当天零点计时。W3 在 630 分钟出发，不能到 660 分钟才释放。</p>
{duty}<details><summary>分时查看占用人数和待命人数</summary>{chart}<p>施工及转场人数已包含施工人数。三列不能直接相加。</p></details>
<div class="links"><a href="results/demo/company.json">单位与公司对照</a><a href="results/demo/alternatives.json">联合双方案</a><a href="results/demo/T02_joint.json">30 单联合排班</a><a href="results/demo/defer.json">暂缓试算</a></div>
<h3>抢修用人查询</h3><p>另一组样例需要 4 名焊工。备选单据和已扫码状态需现场核实，推荐结果不会直接占用人员。</p>
{emergency}<a href="results/demo/rescue.json">查看候选、淘汰原因和保护清单</a>
<h3>计划预测和实单切换</h3>{fore}<a href="results/demo/forecast.json">查看周期、履历和移期建议</a></section>
<section id="evidence"><h2>什么时候值得继续计算</h2>
<p>小规模采用整数规划校准。60 个穷举样例中 46 个可行，主案与平衡案目标均匹配，另外 14 个在该模型下确认不可行。另用 17 份输入比对三种算法，遗传算法每例跑三个种子。</p>
{bench}<p>SGS 是确定性串行排程，GA 是随机键遗传搜索，MILP 是混合整数规划。相同指和该例整数规划参考值相同，先比较 P1 和 P2 的完成数，再比较复机时间及匹配罚分。三次种子运行共用同一份输入。</p>
<h3>150 单与 400 单的限时搜索</h3>{timing}
<p>此处 60 / 300 秒实验用多次构造和扰动搜索。新增的遗传交叉、记忆复用与 20 分钟连续搜索在<a href="扩容复验.html">扩容复验</a>中单独列出。</p>
<p>同一台机器上两项并行计时。150 单样例多排入 2 张允许延期的单，代价是人员匹配罚分变高。400 单样例的完成数保持不变，使用人数从 669 人降到 667 人。均为短班模型，未证明全局最优。</p>
<div class="links"><a href="results/baseline/comparison.csv">85 次算法对照</a><a href="results/oracle.json">穷举记录</a><a href="results/demo/T02.html">T02 明细</a><a href="results/demo/T03.html">T03 快速试排</a><a href="results/demo/T04.html">T04 快速试排</a></div>
<h3>8 天年修与同期多机组</h3>{ext}
<p class="warn">大场景从预设班组构造班表，再独立复核工序和个人时间轴。每组都故意漏排、提前开工、重复派人，检查能否报错。所列秒数是复核时间，不能用来承诺真实全约束求解速度。</p>
<a href="results/extended/summary.json">查看三套大场景的工时、峰值和反例</a></section>
<section id="check"><h2>逐项核查业务规则</h2>
<p>113 个题号中，第 2、15、23 题各保留两次问答。每条展示一个代表性测试，点击结果可打开所在文件。部分覆盖仍有未验证环节。三项保留边界涉及共享设备、临时补交底和外部系统接口。</p>
<p><input id="query" placeholder="搜题号、规则或模块" aria-label="搜索业务规则"> <select id="filter" aria-label="按范围筛选"><option>全部</option><option>部分覆盖</option><option>边界保留</option><option>样例覆盖</option></select> <small id="visible"></small></p>
<div class="tab"><table id="matrix"><thead><tr><th>题号</th><th>业务内容</th><th>范围</th><th>用例</th><th>实现</th><th>说明与限制</th></tr></thead><tbody>{matrix}</tbody></table></div>
<div class="links"><a href="results/逐项核查.csv">用 Excel 筛选</a><a href="docs/V7逐项核查.md">含测试名称的核查表</a><a href="results/tests.txt">完整测试日志</a></div></section>
<section id="files"><h2>换一批数据再验</h2>
<p>单地点短班用定年修底表。涉及班次、转场、交底和换人时用联合调度底表。建议先另存填写示例，改一个条件检查排班和告警是否相应变化。</p>
<div class="links"><a href="data/定年修数据底表.xlsx">短班空表</a><a href="data/T01填写示例.xlsx">短班示例</a><a href="data/联合调度数据底表.xlsx">联合空表</a><a href="data/联合调度填写示例.xlsx">联合示例</a></div>
<p>在项目目录运行 <code>python -B -X utf8 run.py --accept</code>。命令重跑测试、穷举和演示，复核已存的算法比较与限时证据。</p>
<div class="links"><a href="README.md">使用说明</a><a href="docs/底表说明.md">底表字典</a><a href="docs/定年修自动排程-最终业务需求.md">业务需求</a><a href="docs/算法结论与实施方案.md">方法选择与局限</a><a href="results/acceptance.json">验收数据</a></div></section>
<footer>验证时间 {h(report['time'])}　·　Python {report['python']}　·　SciPy {report['scipy']}　·　仅在本机生成</footer></main><script>{SCRIPT}</script></body></html>"""
