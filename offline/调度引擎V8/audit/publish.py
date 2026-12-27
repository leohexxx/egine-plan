"""Generate only relative links, test identifiers, aggregate metrics and synthetic assertions."""
from collections import Counter,defaultdict
import csv
import io
import json
from pathlib import Path
import re

from run_audit import require

OVERRIDE={
    "24":"单位正常班、午休和个人覆盖按实际日历核对，另测弹性班次及抢修窗口。未连接考勤或人事系统。",
    "44":"拆分惩罚另计软分，短于下限的中间片段必须被拒绝。现场最短片段和惩罚权重仍需标定。",
    "59":"同一清单校验增援与延时两条路径，同时复验不可行、未判定和跨班施工。",
    "85":"项目周期只随实际实施刷新。日修周计划按上周四前制定，执行期按实际增减调整。",
    "90":"按工作日历切换，含节假日和补班。示例 150 项预测切至 126 张实单。现场日历仍需提供。",
    "98":"已复验八天年修、四机组与十二机组等合成排班。历史大样只回放原结果，本轮不重计生产性能。",
    "108":"显式最低等级和达标人数为硬条件。没有等级要求时再比较人员偏好，不能牺牲岗位覆盖。",
    "113":"独立复验 T01 至 T07、含工时的 T03/T04 见证排班和历史大样。未重新执行两个 300 秒计时试验。"
}

BLOCKS=[
    ("计划、维标与委托搭接", "1"),
    ("人员资格、履历与项目取舍", "16"),
    ("工时、休息、夜班与班次", "24"),
    ("施工连续性、调动与设备", "35"),
    ("人员统计与交底", "50"),
    ("增援、延期与日修协调", "59"),
    ("扫码和抢修推荐", "71"),
    ("跨机组协同、预测与周期", "81"),
    ("人员可用性、规模与复用", "93"),
    ("边界条件与交付约束", "101")
]


def safe(text):
    require(not re.search(r"(?i)(?:[a-z]:[\\/]|file:|\\users\\|/(?:users|home|tmp|mnt)/|\b1[3-9]\d{9}\b)",text),
            "拒绝导出绝对路径或未脱敏的号码")
    return text


def publish(here,copy,matrix,methods,stats,detail):
    index=detail["by_method"]
    rerun=set(detail["rerun"])
    fourth=set(detail["fourth"])
    require(set(index)==set(methods) and fourth<=rerun,"全量测试与静态定义不一致")
    for name,row in index.items():
        test_id=".".join([row["module"],row["cls"],name])
        require(methods[name]==test_id,"测试方法与运行日志不一致 "+name)
    require(len(detail["expanded"])==22,"原 22 项复验条目不完整")
    distinct={r["代表性测试"] for r in matrix}
    counts=Counter(r["代表性测试"] for r in matrix)
    stat=dict(stats,related_rerun=len(rerun),other_related=len(rerun-distinct),
              rules=len(matrix),fourth_tests=len(fourth),expanded_rules=len(detail["expanded"]),
              shared_representatives=sum(n>1 for n in counts.values()),probe_pairs=len(detail["probes"]))
    # The files list only public identifiers, with no stdout, trial data or host paths.
    probes=detail["probes"]
    by_question=defaultdict(list)
    for i,probe in enumerate(probes,1):
        probe["id"]=f"C{i:02}"
        for q in probe["questions"]:
            by_question[q].append(probe["id"])

    def link(n):
        row=index[n]
        return f"[{n.removeprefix('test_')}](../../调度引擎V7/tests/{row['module']}.py#L{row['line']})"

    tests={}
    for name,src in index.items():
        tests[name]=dict(file=f"tests/{src['module']}.py",line=src["line"],case=src["cls"],
                         regression="passed",rerun=name in rerun,fourth=name in fourth)

    rows=[]
    for r in matrix:
        q=r["题号"]
        t=r["代表性测试"]
        others=detail["related"][q]
        require(others and {t,*others}<=rerun,"证据未复跑 "+q)
        require(tests[t]["file"]==r["测试文件"] and (copy/r["实现模块"]).is_file(),"缺失文件 "+q)
        rows.append(dict(id=q,title=r["业务口径"],module=r["实现模块"],primary=t,other=others,
                         scope=r["覆盖范围"],status="passed",probes=by_question[q],
                         limit=OVERRIDE.get(q,r["说明及限制"])))
    require(len(rows)==116 and {r["id"] for r in rows}.issuperset(by_question),"条目不完整")
    data=dict(stats=stat,probes=probes,rules=rows,tests=tests)
    out=io.StringIO()
    w=csv.writer(out,lineterminator="\n")
    w.writerow(["题号","业务口径","V7 范围","用例结果","V7 实现模块","代表测试","代表测试文件",
                "补充断言所在测试","补充数","独立边界组","核实内容及限制"])
    for r in rows:
        fields=[r["id"],r["title"],r["scope"],"通过",r["module"],r["primary"],
                tests[r["primary"]]["file"]," / ".join(r["other"]),str(len(r["other"])),
                " ".join(r["probes"]),r["limit"]]
        require(not any(str(x).startswith(("=","-","+","@")) for x in fields),"导出内容存在公式风险")
        w.writerow(fields)
    stats=stat
    lines=[
        "# V7 第四轮业务规则继承复验",
        "",
        f"本轮使用 {stats['source_files']} 份文件的相邻 V7 快照。全量软件回归 **{stats['tests']} 项通过**，"
        f"原 113 个题号中的 **116 条业务规则均有通过的样例**。第 2、15、23 题分别保留 a、b 两问。",
        "",
        "**本报告只核验 V7 继承逻辑。** V8 的调度入口、不同求解器的决策质量和执行耗时须另行测试。"
        "数据全部为合成样例，未连接生产服务，未取得现场人员或生产实绩签收。",
        "",
        "[逐条筛选表](rules.csv) · [测试目录与证据](evidence.json) · [补充用例映射](supplement.json) · [第四轮口径](../../调度引擎V7/docs/四轮验收与现场接入.md)",
        "",
        "## 做了哪些复验",
        "",
        f"- 在临时副本执行 V7 的全量验收、演示及归档回放，退出码为 0，核对 {stats['manifest_entries']} 条产物摘要。运行前后逐文件比对，V7 源目录保持不变。",
        f"- 直接调用原问题索引和最终生效的覆盖映射，包含原 22 项扩容修订。核查题号顺序、实现模块、类名、方法和真实回归日志。"
        f"共 {stats['representatives']} 个不同代表用例，其中 {stats['shared_representatives']} 个对应多条规则。",
        f"- 再单独执行这 {stats['representatives']} 个代表用例及 {stats['other_related']} 个额外相关用例，共 {stats['related_rerun']} 个不同方法，均通过。包含第四轮 {stats['fourth_tests']} 个新增专项方法。"
        "这些用例已经计入全量回归，不能再次相加。",
        f"- 原验收另含 {stats['oracle']['cases']} 个小样穷举和 {stats['benchmark_rows']} 条历史对照回放。"
        "本轮检查 T03、T04 的工时和硬条件，未重跑两个 300 秒长测，历史用时不作当前机器性能结论。",
        f"- 在原测试以外，另跑下表 {len(probes)} 组正反例。各组均实际调用对应的 V7 函数并断言结果。",
        "",
        "## 独立正反例",
        "",
        "| 编号 | 涉及题号 | 条件 | 正例 | 反例 |",
        "|---|---|---|---|---|",
    ]
    for p in probes:
        lines.append(f"| {p['id']} | {'、'.join(p['questions'])} | {p['title']} | {p['positive']} | {p['negative']} |")
    lines.extend([
        "",
        "## 仍需核实的范围",
        "",
        "| 范围 | 本次核实到哪里 | 仍需的现场证据 |",
        "|---|---|---|",
        "| 搭接权限与长效修订 | 缺授权和错版本被拒绝，模拟发布与外部发布记录分离 | 真实授权快照和审批发布接口的身份、时效、撤销记录 |",
        "| 日修与抢修 | 整单依赖、在施保护、延长授权和硬资质 | 实际剩余工时、确认人、人员占用及调用记录。未判定不能报零缺口 |",
        "| 履历和工时 | 扫码参与、跨组归属、试验评分、班次和休息 | 实际调组历史、日历、资质有效期和推荐反馈。扫码不能自动推算个人施工工时 |",
        "| 长短修与外部约束 | 合成移期、项目承接、前后版本和本地回环服务 | 厂部确认、真实完工日期、生产、物流、能介接口联调和断线恢复 |",
        "| 共享设备与临时补交底 | 明示设备台账和已有准备时间的复核 | 实际吊运范围、预约、转场和现场交底记录，未声明的范围仍待核 |",
        "| 排班复用与规模 | 历史试排重新验算、坏记录拒收、原有压力样本回放 | 同条件真实人工排班、执行实绩、V8 新入口另测及现场时效门槛 |",
        "",
        "## 复跑",
        "",
        "从当前 audit 目录运行。需相邻的第四轮 V7 完整目录，包括历史 results。只放 Python 文件无法回放归档。"
        "运行使用当前解释器，依赖见 [V7 依赖清单](../../调度引擎V7/requirements.txt)。可省略处理器参数。",
        "",
        "~~~powershell",
        "python -B -X utf8 run_audit.py --cpu 2",
        "~~~",
        "",
        "脚本在系统临时目录执行 tools.full_review --replay-only，后者调用 run.py --accept。"
        "完成后清理副本，只重建本页、CSV 和 JSON。任何断言失败均以非零退出，须查看错误，不能将上次成功证据当成本轮结果。",
        "",
        f"记录时间为 {stats['generated']}，本次全量验收及回放耗时 {stats['wall_seconds']} 秒。"
        "其后另做的专项复跑和独立断言不包含在这个时间内。",
        "",
        "## 逐条证据",
        "",
        "各行均为样例通过。代表用例及一项补充用例可直接跳转到 V7 代码。其余用例全名、行号与复跑标记见 CSV 和 JSON。"
        "未标 C 编号的条目采用原项目回归和专项复跑验证。",
    ])
    titles={key:title for title,key in BLOCKS}
    for row in rows:
        q=row["id"]
        if q in titles:
            lines.extend(["",f"### {titles[q]}","","| 题号 | 业务口径与实现 | 代表测试 | 补充测试举例 | 核实内容及限制 |",
                          "|---|---|---|---|---|"])
        sample=row["other"][0]
        primary=row["primary"]
        tag=" ".join(row["probes"])
        lines.append(f"| {q} | [{row['title']}](../../调度引擎V7/{row['module']}) {tag} | "
                     f"{link(primary)} | {link(sample)}（共 {len(row['other'])} 项） | {row['limit']} |")
    artifacts={"README.md":safe("\n".join(lines)+"\n"),
               "evidence.json":safe(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n"),
               "rules.csv":safe(out.getvalue())}
    for name,body in artifacts.items():
        path=here/name
        require(not path.is_symlink(),"不能覆盖链接")
        path.write_text(body,encoding="utf-8-sig" if name.endswith(".csv") else "utf8",newline="")
