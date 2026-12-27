"""A single offline evidence page assembled from replayed schedules."""
from collections import Counter
from .dashboard import h,table,STYLE,ROOT
from .ga_study import dump,read,FOLDER
from .scope_delta import build
from .ga_verify import expect
from statistics import median


def expand(cases):
    from .ga_verify import audit
    from .ga_oracle import replay
    from .recheck_fit import run
    from .shared_probe import replay as common
    from .shared_scale import replay as scaled
    from .support_probe import replay as support
    from .furnace_probe import replay as furnace
    from .progress_probe import replay as progress
    from .hybrid_probe import replay as hybrid
    from .retention_probe import replay as repeat
    from .experience_study import study
    print("回验小样穷举、四机组人员池及增援明细",flush=True)
    delta=build(ROOT,cases)
    raw=study()
    dump(ROOT/"results/expansion/experience.json",raw)
    early=replay(reenumerate=True)
    fit=run()
    pool=common()
    big=scaled()
    add=support()
    blast=furnace()
    first=progress()
    expect(blast["ok"],"单机组五百单复核未通过")
    expect(pool["ok"] and big["ok"],"共享人员回放失败")
    structured=read(ROOT/"results/large_joint/summary.json")["cases"]
    print("逐条回放遗传搜索结果、记忆与长测检查点",flush=True)
    ga=audit()
    print("核查另 20 组变动数据的三路排班",flush=True)
    transfer=repeat()
    example=hybrid()
    return dict(delta=delta,fit=fit,early=early,pool=pool,big=big,groups=structured,
                support=add,ga=ga,transfer=transfer,experience=raw["selections"],furnace=blast,stream=first,example=example)


def outcome(stats):
    return " / ".join(str(stats.get(k,0)) for k in ("warm","tie","cold"))


def scores(a):
    return " / ".join(str(a[k]) for k in ("wins","ties","losses"))


def scrutiny(delta):
    counts="　".join(f"{h(k)} {v} 项" for k,v in delta["counts"].items())
    options="".join(f"<option>{h(k)}</option>" for k in delta["counts"])
    lines=[]
    for item in delta["rows"]:
        a={k:h(v) for k,v in item.items()}
        lines.append(f"""<article data-scope="{a['status']}" data-reason="{a['cause']}">
        <div class="id">#{a['id']}</div><div class="question"><strong>{a['title']}</strong>
        <div><span>{a['cause']}</span>　<em>{a['status']}</em></div><small>原记录　{a['prior']}</small></div>
        <div><b>本次核查</b>{a['done']}<div class="evi"><a href="{a['code']}">代码</a> · <a href="{a['file']}" title="{a['test']}">测试用例</a></div></div>
        <div><b>现场所需</b>{a['field']}<b>仍有限制</b>{a['limit']}</div></article>""")
    return f"""<section id="review"><h2>上次标记为部分覆盖的 22 项</h2>
    <p>{counts}。主因按原报告归类，每项只算一次。右侧分别列明数据要求和实现范围。</p>
    <div class="toolbar"><input placeholder="搜题号、工种或业务词" id="q" aria-label="搜索22项">
    <select id="filter" aria-label="原缺口"><option value="">全部原缺口</option>{options}</select>
    <select id="scope" aria-label="复验状态"><option value="">全部复验状态</option><option>部分覆盖</option><option>样例覆盖</option></select>
    <button id="clear">清除筛选</button><output aria-live="polite" id="shown">22 项</output></div>
    <div id="rows">{''.join(lines)}</div>
    <div class="links"><a href="results/expansion/22项复核.csv">22 项表格</a><a href="docs/原22项逐条复核.md">逐项说明</a>
    <a href="results/expansion/before.json">旧记录</a><a href="results/逐项核查.csv">全部 116 条</a>
    <a href="results/tests.txt">回归日志</a></div></section>"""


def line_plot(points):
    # All points represent actual saved and verified snapshots.
    minutes=[p["limit"]//60 for p in points]
    counts=[p["count"] for p in points]
    low=min(counts)-6
    high=max(counts)+8
    xx=[62+804*(t-1)/19 for t in minutes]
    yy=[30+138*(high-c)/(high-low) for c in counts]
    path=" ".join(f"{x:.1f},{y:.1f}" for x,y in zip(xx,yy))
    labels="".join(f'<circle cx="{x}" cy="{y}" r="6" fill="#006963"/><text x="{x}" y="{y-16}">{c} 单</text>'
                   f'<text x="{x}" y="199">{t} 分</text>' for x,y,c,t in zip(xx,yy,counts,minutes))
    return f"""<div class="tab"><svg class="chart" viewBox="0 0 938 220" aria-label="首轮历史搜索在各个时间点的已排单量" role="img">
    <path d="M50 170 H891" stroke="#bfcece"/><polyline points="{path}" fill="none" stroke="#007e70" stroke-width="3"/>{labels}</svg></div>"""


def bench(ga):
    old={ (r["n"],r["evaluations"]):r for r in ga["original"] }
    duration=table("输入单数 工序 旧版8次·秒 已排 旧版60次·秒 已排 新版1200次·秒 已排 原样读盘复核·秒",
       [[n,n*5,round(old[n,8]["seconds"],3),old[n,8]["count"],round(old[n,60]["seconds"],3),old[n,60]["count"],
         round(g["train"],3),g["retained"],round(g["reload"],3)] for g in ga["repeat"] for n in [g["n"]]])
    group=table("单数 变动 记忆胜/平/负 从头排入 带记忆排入 从头秒数 带记忆秒数 可匹配 可先固定 最终完全相同",
        [[r["n"],str(r["change"])+"%",scores(r),r["cold"]["count"],r["warm"]["count"],
         round(r["cold"]["seconds"],2),round(r["warm"]["seconds"],2),r["warm"]["matched"],
         r["warm"]["pinned"],r["warm"]["same_orders"]] for r in ga["groups"]])
    return f"""<section id="ga"><h2>100 多张为什么跑得很快</h2>
    <p>原先 150 单的快速试排只解码了 <strong>8 个候选</strong>，其中 6 次交叉。每张单 5 道工序，时间粒度 30 分钟，停机 8 小时，交付和试车各占 30 分钟。150 单的已排量为 {old[150,8]['count']}，余下的单没有纳入该方案。</p>
    {duration}
    <p>原 V7 的 8 次和 60 次共享输入与随机种子，种群大小不同。新版按工种和时段预先筛选可用人员，用整数位集合快速排除冲突。训练阶段每次评估 1200 个候选，含 1176 次交叉，种子不同，不能据此分离单项改动的提速倍数。原样复核含读入方案、读入记忆与再验，取三次中位数，不跑遗传搜索。</p>
    <p class="warn">“输入 1000 单”表示参与取舍的清单。必做及其前置须全部满足。先最多排优先实施单，再最多排允许延期单，然后比复机时间与匹配罚分。单作业面实验不含跨区、交底及拆分换班。结果没有全局最优保证。</p>
    <div class="links"><a href="results/ga/control.json">原始对照</a><a href="results/ga/paired/1000/input-0.json">千单输入</a>
    <a href="results/ga/paired/1000/parent_checked.json">可复验记忆</a><a href="docs/记忆排程与复算.md">复算说明</a></div></section>
    <section id="pairs"><h2>把上次结果带到下一次定修</h2>
    <p>同一清单、种子与预算逐对比较。从头排和带记忆各评估 1200 个候选。每行 5 个种子。前 60 次时，记忆胜 / 平 / 负为 <strong>{outcome(ga['short_outcome'])}</strong>，搜满 1200 次时为 <strong>{outcome(ga['outcome'])}</strong>。平局按完整目标判定，其余数据取中位数。</p>{group}
    <p>每张委托单都改号。10% 或 40% 的项目更换标准号或版本并改工时，另有约 5% 或 20% 的人员替换或临时不可用。可匹配按标准及依赖核对，可先固定还要满足人员、时段和前置要求。最终完全相同按整单每道工序的开始、结束及实名分工逐一复算。</p>
    <p>早期方案有时能保留大部分旧班表，继续搜索可能重新分工。同一输入的五次运行只改变随机种子，不能代表五次独立现场定修。</p>
    <div class="links"><a href="results/ga/pairs.csv">30 对原始胜负</a><a href="results/ga/runs.csv">60 次运行与逐档目标</a><a href="results/ga/summary.json">算法汇总</a></div></section>"""


def long_runs(ga):
    details=ga["endurance"]
    history=details[0]["checkpoints"]
    trial=table("变动 种子 启动方式 1分钟 5分钟 10分钟 20分钟 最终优先/可延期 评估次数 交叉次数",
      [[str(d["change"])+"%",d["seed"],"历史" if d["name"]=="history" else "记忆" if d["warm"] else "从头",
        *(c["count"] for c in d["checkpoints"]), " / ".join(str(-k) for k in d["checkpoints"][-1]["rank"][:2]),
        d["attempts"],d["crossovers"]] for d in details])
    vals=[v["count"] for v in history]
    notes=[]
    for d in details:
        for a,b in zip(d["checkpoints"],d["checkpoints"][1:]):
            if a["count"]>b["count"]:
                p1=a["rank"][0]-b["rank"][0]
                p2=b["rank"][1]-a["rank"][1]
                arm="记忆" if d["warm"] else "从头排"
                notes.append(f'{d["change"]}% 变动、种子 {d["seed"]} 的{arm}组，'
                    f'第 {a["limit"]//60} 到 {b["limit"]//60} 分钟从 {a["count"]} 张降到 {b["count"]} 张。'
                    f'多排 {p1} 张优先单，少排 {p2} 张允许延期单，按业务优先级属于改进。')
    why="".join(f'<p class="warn">{t}</p>' for t in notes)
    return f"""<section id="long"><h2>连续运行 3 小时，1000 单在各时点能排进多少</h2>
    <p>首轮历史计划从第 1 分钟的 {vals[0]} 张增至第 20 分钟的 {vals[-1]} 张。图上纵轴聚焦单量变化，标签为当时已验证的排入数量。</p>{line_plot(history)}
    {trial}{why}
    <p>共 9 次单进程串行搜索，每次限时 20 分钟。首轮建立记忆，再做四对同种子比较。各点均保留了排班明细，验收时按输入和时间戳重放。10% 组先跑从头，40% 组先跑记忆，部分时段另有测试并行。耗时受进程负载影响。</p>
    <a href="results/ga/endurance/history-marks.json">首轮检查点与摘要</a> · <a href="results/ga/endurance/finished.json">完整任务清单及完成时间</a></section>"""



def extra_runs(transfer,early,fit,example):
    choices=table("1000单复跑 已排 优先 可延期 整单人和时段未变 复机分钟 匹配罚分",
         [[name,*[example["stages"][key][k] for k in ("count","p1","p2","same","resume","cost")]]
          for key,name in (("cold","从头排"),("warm","分批放开旧安排"),("stable","保留更多旧安排"),("final","主案微调后"))])
    out=transfer["outcomes"]
    detail=table("单数 变动 从头排入 原记忆排入 分批放开排入 稳定案可得 稳定案实际保留 稳定案排入 分批与从头胜/平/负",
        [[g["n"],str(g["rate"])+"%",m["cold_count"],m["warm_count"],m["retain_count"],str(g["stable"])+"/5",
          m["stable_same"],m["stable_count"],outcome(g["outcomes"]["retain_vs_cold"])]
         for g in transfer["groups"] for m in [g["med"]]])
    elapsed=table("单数 变动 从头·秒 原记忆·秒 分批放开·秒 可尝试固定 实际固定 主案同人同时段 稳定案同人同时段",
        [[g["n"],str(g["rate"])+"%",*(round(m[k+"_seconds"],2) for k in ("cold","warm","retain")),
          m["eligible"],m["fixed"],m["retain_same"],m["stable_same"]]
         for g in transfer["groups"] for m in [g["med"]]])
    return f"""<section id="retain"><h2>只改动一部分，原班表能保留多少</h2>
    <p>首轮发现两类问题。保留旧单后，新增必做项目可能排不进来。多能工如果先做钳工，还可能导致唯一的焊工岗位无人可用。新增的做法会逐批放开原有安排，并交替尝试优先使用专职人员等配人方式。</p>
    <p>另造 20 组变动输入，每组比较三种做法，每路 1200 次。三路启用相同的配人策略。按完整业务目标，分批放开对从头排为 <strong>{outcome(out['retain_vs_cold'])}</strong>，对原记忆为 <strong>{outcome(out['retain_vs_warm'])}</strong>。数字顺序均为胜、平、负。</p>{detail}
    <p>分批放开在 {transfer["faster"]} / {transfer["total"]} 组用时更短。配对节省时间中位数为 {transfer["median_saved_seconds"]:.2f} 秒。这里的计算时间包含新一轮读取历史，不含上一次建立历史的费用。</p>{elapsed}
    <p>每行 5 组分别取中位数。实际固定与同人同时段的计数单位都是整张委托单。固定部分不再搜索，其余部分仍可能重新排成同人同时段。主案按履约目标选，稳定案优先固定更多经验证的旧安排。稳定案有 {transfer["stable_priority_loss"]} 组比对应主案少排优先项目，因此仅供比较。新变动数据仍沿用相同的合成机组与历史计划。</p>
    <p><a href="results/ga/retention/runs.csv">20 组三路比较</a> · <a href="results/ga/retention/summary.json">分组汇总</a></p>
    <h3>实例　保留更多旧安排会少排哪些项目</h3>
    {choices}
    <p>取千单变动 10% 的第一份新样本，种子 1021。双路顺序运行共 {example["seconds"]:.2f} 秒，微调另外 {example["polish"]["seconds"]:.2f} 秒。稳定案尝试固定 {example["fixed"]} 单，最终有 509 单沿用原人、原工序和时段，但比主案少排 2 张优先单和 7 张可延期单。主案保持工期和清单不变，在可用空档中改善匹配。该例已计入上方 20 组，不重复计胜负。</p>
    <a href="results/ga/hybrid/summary.json">四种结果对照</a> · <a href="results/ga/hybrid/input-memory.record.json">新记忆文件</a>
    <h3>多能工反例用穷举再验</h3>
    <p>{early["pairs"]} 组小样穷举出 {early["legal_schedules"]:,} 个合法排布。其中 {early["infeasible"]} 组无解。另 {early["feasible"]} 组中，原始搜索完整目标命中 {early['runs']['best']['optimal_hits']} 组，交替调整配人顺序后命中 {fit['diverse_hits']} 组，最后在原工期内微调开工时间，命中 {fit['polished_hits']} 组。已知反例用于改进和回归，不能当作未见数据的准确率。</p>
    <a href="docs/小样记忆对照.md">原反例</a> · <a href="results/ga/adapted.json">修正后的实际排班</a></section>"""


def pools(d):
    p=d["pool"]
    info=d["support"]
    stream=d["stream"]
    blast=d["furnace"]["cases"]
    single=table("窗口 原顺序 改交底候选后 全部必做含前置 实际施工人数 首案秒数 四轮秒数",
            [[key+" 小时",a["original"]["status"],r["selected"],r["required"],r["assigned"],
              round(r["first_seconds"],2),round(r["seconds"],2)]
              for key,a in blast.items() for r in [a["release"]]])
    big=d["big"]["cases"]
    common=table("订单数 人员库 必做含前置 状态 已排 跨机组人数 跨厂人数 试排次数 合格候选 实测秒",
          [[z["orders"],z["workers"],z["required"],"有可行解" if z["status"]=="feasible" else h(z["status"]),
           z["selected"],z["crossed_units"],z["crossed_plants"],z["attempts"],z["accepted"],round(z["seconds"],2)]
           for z in [big["500"],big["1000"]]])
    fixed=table("订单数 机组 工序 在册 实际投入 联排调用 冲突搭档 拆分 换人 实测秒",
        [[a[k] for k in ("orders","plans","steps","workers","assigned_workers","dispatch_calls","conflict_pairs",
          "splits","replacements","elapsed_seconds")] for a in d["groups"]])
    return f"""<section id="company"><h2>四机组共同用人，时间花在哪里</h2>
    <h3>一台高炉，500 张单、700 人</h3>
    <p>默认把交底安排在 08:30，四种顺序均未找到合格解。乙区 13:30 才能开工，改为优先尝试 13:00 交底，晚班电工就能参与。全员交底、资格、三条工时硬约束都保留。下表为专项对照计时。</p>
    {single}
    <p>两档都包含所有必做和优先项目，预计 22:00 复机。延长 4 小时没有让该批候选多排一张。剩余 9 张是本次未选中，不能据此自动延期。</p>
    <a href="docs/单机组五百单.md">交底反例和验证</a> · <a href="results/furnace_probe/summary.json">16 与 20 小时对照</a>
    <h3>共用人员池，不按班组预先切分</h3>
    <p>100 单、180 人，其中 50 人有前序日修占用。原顺序没找到合格排班，优先安排证照要求高的单后排进 {p['base']['selected']} 张，包含全部 {p['base']['required']} 张必做及前置单。指定精轧为重点后排入 {p['focus']['selected']} 张，转场增加 1395 人分钟，加班增加 990 人分钟。</p>
    {common}<p>500 单和 1000 单的首轮候选分别用了 {big['500']['trials'][0]['seconds']:.2f} 秒和 {big['1000']['trials'][0]['seconds']:.2f} 秒。表内是四轮合计。1000 单共 5000 道工序，2000 人中 {big['1000']['assigned']} 人实际施工，施工、交底及转场等占用峰值的口径详见共享大样。</p>
    <p>此处变换委托单的构造顺序，共用同一份人员库和硬约束。未知表示在给定候选中没找到合格排班。不能据此断言缺人，更不能直接取消项目。</p>
    <a href="docs/共享池实测.md">100 单共池</a> · <a href="docs/共享大样.md">共池扩容</a> · <a href="results/shared_probe/summary.json">原序、重点与紧缺反例</a>
    <h3>先交付合格初案</h3>
    <p>单独复测主程序的中间文件输出。千单共池在 {stream['stream']['first']:.2f} 秒形成首份合格结果，四轮合计 {stream['stream']['total']:.2f} 秒。16 小时高炉在 {stream['furnace']['first']:.2f} 秒形成 490 张的首案，最终 491 张。计时截至每次核验，落盘另计。两份初案已从磁盘重新打开，核对了最终记录与全体人员时段。</p>
    <a href="results/progress_probe/summary.json">主入口首案与终版</a> · <a href="docs/记忆排程与复算.md">使用步骤</a>
    <h3>三级焊工资格不足时怎样补</h3>
    <p>在另一个 100 单反例中，必做部分需要 570 个三级焊工人分钟，现有合格时间至多 390 人分钟，必然差至少 180 人分钟。仅保留 48 张必做及其前置，仍需排 240 道工序。给定 8 名不同日历的模拟焊工，尝试 {info['trials']} 种组合及次序，{info['accepted']} 次合格。找到补 6 人的可行方案，其中 5 人跨单、4 人跨机组。</p>
    <p>模拟增援共占用 900 人分钟，含施工 450、交底 270、转场 180。资格缺口的下界与实际占用的计算范围不同。6 人是已验证可行的上界，未证明再少一个人一定排不出。</p>
    <div class="links"><a href="results/support_probe/input.json">实际输入</a><a href="results/support_probe/solution.json">增援个人明细</a><a href="docs/跨机组增援与工期对照.md">小样工期对照</a><a href="docs/联合调度九项复核.md">借人与抢修</a></div>
    <h3>预分组快速构造</h3>{fixed}<p>这里每 5 张单划为一组，先分组求解，再修复共享人员冲突，最后统一验算。与上面的不分区试算、单作业面遗传搜索是三种不同问题，不能直接按秒数排名。</p>
    <a href="docs/多机组扩容.md">分组构造与反例</a></section>"""


EXTRA="""
article{display:grid;grid-template-columns:50px 1fr 1fr 1.13fr;gap:18px;padding:21px 6px;border-bottom:1px solid #d7e2e1;align-items:start}
article[hidden]{display:none}article b{display:block;font-size:13px;color:#46736d;letter-spacing:.05em}
article b:not(:first-child){margin-top:7px}.question strong{font-size:16px;line-height:1.5}
article span,article em{font-size:13px;color:#416167;font-style:normal}
article em{color:#006963;font-weight:bold}article[data-scope="部分覆盖"] em{color:#a05205}
.id{font-size:18px;font-weight:700;color:var(--blue);font-variant-numeric:tabular-nums}
.toolbar{position:sticky;top:0;display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:#f4f8f8;padding:12px;border-block:1px solid #c4d8d8;z-index:2}
.evi{margin-top:8px;font-size:13px}.chart{display:block;width:100%;min-width:560px;max-height:254px}
.chart text{fill:#174752;text-anchor:middle;font-weight:bold;font-size:17px}button{cursor:pointer}
@media(max-width:850px){article{grid-template-columns:50px 1fr}article>div:nth-child(n+3){grid-column:2}.toolbar{position:static}}
@media print{article{display:block;break-inside:avoid}article[hidden]{display:block}.toolbar,button{display:none}}
"""
FILTER="""
const box=document.getElementById('q'), original=document.getElementById('filter'), state=document.getElementById('scope')
function update(){
 let n=0
 document.querySelectorAll('#rows article').forEach(a=>{
  const ok=(!original.value||a.dataset.reason===original.value)&&(!state.value||a.dataset.scope===state.value)&&a.textContent.toLowerCase().includes(box.value.trim().toLowerCase())
  a.hidden=!ok
  if(ok)n++
 })
 document.getElementById('shown').value=n+' / 22 项'
}
for(const x of [box,original,state])x.addEventListener('input',update)
document.getElementById('clear').onclick=()=>{box.value=original.value=state.value='';update()}
update()
"""


def render_detail(report):
    data=report["expansion"]
    ga=data["ga"]
    scope=data["delta"]["scopes"]
    cards="".join(f'<div>{label}<b>{value}</b></div>' for label,value in [
        ("原 22 项转样例覆盖",scope["样例覆盖"]),("仍部分覆盖",scope["部分覆盖"]),
        ("等预算对照组数",ga["pairs"]),("本轮自动化测试",report["tests"])])
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>V7 扩容复验与记忆排程</title><style>{STYLE}{EXTRA}</style></head>
    <body><header><div><small>钢铁设备检修　 /　 调度引擎 V7　 /　 {h(report['time'][:10])}</small>
    <h1>22 项复核与千单排程实测</h1>
    <p>合成数据　·　结果独立复核　·　不写回生产系统</p></div></header>
    <nav><div><a href="验收报告.html">← 验收总表</a><a href="#review">原 22 项</a><a href="#ga">速度</a>
    <a href="#pairs">记忆对照</a><a href="#long">20 分钟搜索</a><a href="#retain">保留原安排</a><a href="#company">四机组</a><a href="#field">现场验证</a></div></nav>
    <main><div class="cards">{cards}</div><section><h2>什么时候该用上次的排班</h2>
    <p>输入完全相同，先读档复核。项目或人员变化时，用上一轮作为候选，同时保留从头排的结果。30 对同预算试验中，记忆组 {ga['outcome'].get('warm',0)} 胜、{ga['outcome'].get('tie',0)} 平、{ga['outcome'].get('cold',0)} 负。两路都运行，预算约为单路的两倍。</p>
    <p>原 22 项里仍部分覆盖的题号为 <strong>{'、'.join(x['id'] for x in data['delta']['rows'] if x['status']=='部分覆盖')}</strong>。现场接口、用户确认和真实负载验证分别列明。</p></section>
    {scrutiny(data["delta"])}{bench(ga)}{long_runs(ga)}{extra_runs(data["transfer"],data["early"],data["fit"],data["example"])}{pools(data)}
    <section id="field"><h2>换现场数据复核</h2>
    <p>先对照同一机组相邻两次定修。上一次用实际版本、可用人员和完工记录建立基准，下一次只给排程当时可知的数据。用实际结果核对必做漏排、工种缺口、转场、加班、预计复机偏差与管理人员的调整原因。</p>
    <p>示例中 W2 有两段前序工作缺少地点。系统保留待核提示，地点补全后再算，示例复机时间为停机后 90 分钟。现场回放表用于业务数据核实，单作业面遗传算法另用记忆示例输入。</p>
    <div class="links"><a href="data/现场回放采集表.xlsx">采集空表</a><a href="data/现场回放填写示例.xlsx">填写示例</a>
    <a href="docs/现场回放采集.md">字段与操作</a><a href="docs/搭接变更留档.md">搭接留档</a>
    <a href="docs/履历权重对照.md">履历权重</a><a href="docs/记忆排程与复算.md">命令和验证范围</a></div></section>
    <footer>复验于 {h(report['time'])}　·　所有报告数据均保存在本地　·　<a href="results/acceptance.json">验收摘要</a></footer>
    </main><script>{FILTER}</script></body></html>"""
