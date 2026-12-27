"""Rebuild local demonstrations, run regressions, and independently replay benchmark rows."""
from collections import Counter
import unittest
from pathlib import Path
import re
from datetime import datetime
import traceback
import hashlib
import sys
import io
import platform
import csv
from statistics import median
import scipy
import numpy as np
import openpyxl
from run import read,write,save,demos,ROOT
from planner.verify import check_schedule
from planner.scoring import metrics,rank
from tools.compare import digest
from tools.coverage_map import EVIDENCE
from tools.verify_oracle import run as oracle
from tools.generate_cases import make_case
from tools.scale_probe import CASES,generate

OUT=ROOT/"results"


def require(cond,reason):
    if not cond:
        raise AssertionError(reason)


def question_index():
    questions={}
    for p in sorted((ROOT/"docs").glob("核对表-*.md")):
        for line in p.read_text("utf8").splitlines():
            if line.startswith("| ["):
                key=re.search(r"\[(\d+[ab]?)\]",line)[1]
                require(key not in questions,"题号重复 "+key)
                questions[key]=line.split("|")[2].strip()
    require(list(questions)==list(EVIDENCE) and len(EVIDENCE)==116,"题号、顺序或数量不一致")
    return questions


def regression():
    tests=unittest.defaultTestLoader.discover(str(ROOT/"tests"))
    stream=io.StringIO()
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(tests)
    log=stream.getvalue()
    write(OUT/"tests.txt",log)
    print(log[-450:],flush=True)
    require(result.wasSuccessful() and not result.skipped and not result.expectedFailures,"回归未通过，查看 results/tests.txt")
    return result.testsRun, log


def matrix(log):
    cases=[]
    for k,title in question_index().items():
        src,test,status,comment=EVIDENCE[k]
        require((ROOT/src).is_file(),f"第 {k} 项源码缺失")
        location=""
        if test:
            files=[p for p in (ROOT/"tests").glob("test_*.py")
                   if "def "+test+"(" in p.read_text("utf8")]
            require(len(files)==1 and re.search(r"^"+re.escape(test)+r" \(.*\).*ok$",log,re.M),
                    f"第 {k} 项测试未成功执行 {test}")
            location="tests/"+files[0].name
        else:
            require(status=="边界保留",f"缺少第 {k} 项证据")
        cases.append(dict(id=k,title=title,source=src,test=test,file=location,
                          scope=status,result="通过" if test else "未测试",note=comment))
    with (OUT/"逐项核查.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f)
        w.writerow(["题号","业务口径","实现模块","代表性测试","测试文件","覆盖范围","用例结果","说明及限制"])
        w.writerows(row.values() for row in cases)
    lines=["# V7 逐项核查","",
      "113 个题号中 2、15、23 各有两问，共 116 条。通过仅指列出的用例。部分覆盖的项目仍有下列限制，边界保留的事项按首版范围处理。数字是题号。","",
      "[最初问题及现场答复](../../调度引擎V6/docs/定年修自动排程-业务规则与问答索引.md) · [回归日志](../results/tests.txt) · [筛选表](../results/逐项核查.csv)","",
      "| 题号 | 业务内容 | 覆盖范围 | 测试结果 | 代码与测试 | 已核内容和待办 |","|---|---|---|---|---|---|"]
    for row in cases:
        code=row["source"]
        ref=f"[{Path(code).stem}](../{code})"
        if row["file"]:
            ref+=f' · [{row["test"]}](../{row["file"]})'
        lines.append("| "+" | ".join([row["id"],row["title"],row["scope"],row["result"],ref,row["note"]])+" |")
    write(ROOT/"docs/V7逐项核查.md","\n".join(lines)+"\n")
    return cases


def replay_benchmarks():
    raw=read(OUT/"baseline/comparison.json")
    cases=raw["cases"]
    require([(x["size"],x["sample_seed"]) for x in cases]==[(6,i) for i in range(12)]+[(30,i) for i in range(5)],"算例选择发生变化")
    for c in cases:
        plan=c["data"]
        require(digest(plan)==c["inputs"]==digest(make_case(c["sample_seed"],c["size"])),"算例版本发生变化")
        require([r["method"] for r in c["runs"]]==["SGS","GA","GA","GA","MILP"],"缺少对照算法")
        ref=c["runs"][-1]
        require(ref["status"]=="optimal","此对照需要已证最优的参考")
        for r in c["runs"]:
            require(r["rows"] is not None and not check_schedule(plan,r["rows"]),c["case"]+" 复核失败")
            score=metrics(plan,r["rows"])
            require(all(score[k]==r[k] for k in score),"汇总指标与排班不一致")
            require(rank(score)>=rank(ref),"精确参考存在反例")
            for n,k in enumerate(("same_scope","same_finish","same_objective"),2):
                require((rank(score)[:n]==rank(ref)[:n])==r[k],"目标相等判断错误")
    summary=[]
    for n in [6,30]:
        for m in ["SGS","GA","MILP"]:
            group=[r for c in cases if c["size"]==n for r in c["runs"] if r["method"]==m]
            summary.append([n,m,len(group),*[sum(r[k] for r in group)
                            for k in ("same_scope","same_finish","same_objective")],
                            round(median(x["seconds"] for x in group),5)])
    timed=[]
    for spec in CASES:
        d,_=generate(*spec)
        label=spec[0]
        require(d==read(ROOT/f"examples/{label}.json"),"规模算例输入不一致")
        bench=read(OUT/f"timed/{label}.json")
        require(not check_schedule(d,bench["rows"]) and metrics(d,bench["rows"])==bench["best"],
                label+" 限时解复核失败")
        for mark in ("60","300"):
            point=next(v for v in reversed(bench["progress"]) if v["seconds"]<=int(mark))
            require(point==bench["checkpoints"][mark],"限时记录发生变化")
            timed.append([label,mark,round(bench["progress"][0]["seconds"],3),
                         sum(o["priority"]=="P0" for o in d["orders"])+point["p1"]+point["p2"],
                         point["p1"],point["p2"],point["people"],point["cost"]])
    return dict(baseline=summary,timed=timed,verified=85,environment=raw["environment"])


def check_demos(items):
    for k,item in items.items():
        if k=="source":
            s=read(OUT/"demo/source.json")
            require(item["status"]=="review" and any(" LOCATION " in line
                for x in s["trial"]["solutions"] for line in x["timeline"]["warnings"]),
                "前序地点未提供却没有要求核实")
        elif k=="impact":
            s=read(OUT/"demo/impact.json")
            a=s["impact"]
            row=a["plans"][0]
            require(item["status"]=="shortage" and s["selected"]==[] and s["shortage"]=={"焊工":1}
                    and a["status"]=="measured" and a["management_required"]
                    and (row["previous"],row["estimated"],row["required_extension"])==(540,570,30),
                    "保护必做及影响测算未通过")
        elif k=="T01_invalid":
            require(item["status"]=="partial","漏报异常")
        elif k=="unit":
            require(item["status"]=="unknown","本单位缺少必要工种")
        else:
            require(item["status"] in ("feasible","optimal","suggested","recommended","simulation",
                    "已测算","measured",True),f"{k} {item}")
        r=read(OUT/f"demo/{k}.json")
        if "solutions" in r:
            require(len(r["solutions"])==2 and all(x["verified"] for x in r["solutions"]),k+" 方案未复核")
    require(all(x["verified"] and x["timeline"]["ok"] for x in
                  read(OUT/"demo/source_confirmed.json")["trial"]["solutions"]),"补地点后时间轴未核过")
    loan=read(OUT/"demo/loans.json")["loan_capacity"]
    require(loan["status"]=="measured" and loan["direct"]["covered"]==2 and
            loan["adjusted"]["covered"]==4 and loan["adjusted"]["shortage"]==1 and
            loan["net_added"]==2,"跨单位借调口径")
    from planner.joint_support import replay_joint
    both=read(OUT/"demo/joint_support.json")
    require(both["verified"] and both["time"]["makespan"]==150 and both["time"]["overtime"]==60 and
            both["overtime"]["makespan"]==240 and both["overtime"]["overtime"]==0 and
            all(replay_joint(read(ROOT/"examples/joint_support.json"),both[k])["ok"]
                for k in ("support","time","time_balanced","overtime","overtime_balanced")),"小样两种方案失配")
    du=read(OUT/"demo/memory_next.json")["comparison"]
    require(du["history_applied"] and du["winner"] and du["total_attempts"]==480 and
            all(r["verified"] for r in du["runs"].values()),"双路比较未通过")
    gaps=read(OUT/"demo/gaps.json")["tiers"]
    require(len(gaps)==3 and all(r[m]["hours_status"]=="verified" for r in gaps
                  for m in ("support","normal","adjusted")),"分层增援或延时未通过工时复核")
    require(all(s["timeline"]["ok"] for name in ("T01_hours","T01_people","T01_time","T01_overtime")
                for s in read(OUT/f"demo/{name}.json")["solutions"]),"实名工时未过")
    tiered=read(OUT/"tiered/summary.json")
    require(tiered["selection"]["verified"] and len(tiered["tiers"])==3 and
            all(t[k]["verified"] for t in tiered["tiers"] for k in ("support","normal","adjusted")),
            "结构化 T03 复核失败")
    ext=read(OUT/"extended/summary.json")["cases"]
    require(len(ext)==3 and all(r["verified"] and not r["errors"] and len(r["negative_rejections"])==3
                                for r in ext),"大规模复核失败")
    return ext


def manifest():
    rows=[]
    for p in sorted(ROOT.rglob("*")):
        if "quick" in p.relative_to(ROOT).parts or p.name.endswith(".part"):
            continue
        if not p.is_file() or {"__pycache__","node_modules",".git","outputs","trials"} & set(p.parts):
            continue
        if p.name in ("manifest.sha256",) or p.name.startswith("~$"):
            continue
        rows.append(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.relative_to(ROOT).as_posix())
    write(OUT/"manifest.sha256","\n".join(rows)+"\n")


def accept():
    status=OUT/"acceptance.json"
    page=ROOT/"验收报告.html"
    detail=ROOT/"扩容复验.html"
    header=dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
                python=platform.python_version(),scipy=scipy.__version__,numpy=np.__version__,
                openpyxl=openpyxl.__version__)
    save(status,dict(header,status="running"))
    for path in (page,detail):
        write(path,'<meta charset="utf-8"><h1>正在重新验收，请等待结果</h1>')
    try:
        count,log=regression()
        cases=matrix(log)
        benchmark=replay_benchmarks()
        independent=oracle()
        save(OUT/"oracle.json",independent)
        require(independent["status"]=="passed" and independent["cases"]==60,"穷举校验失败")
        batch=demos(OUT/"demo")
        extended=check_demos(batch)
        from tools.expanded import expand,render_detail
        expansion=expand(cases)
        report=dict(header,status="passed",scope="合成样例及软件回归，非生产签收",expansion=expansion,
                    tests=count,coverage=dict(Counter(row["scope"] for row in cases)),demos=batch,
                    oracle={k:v for k,v in independent.items() if isinstance(v,int)},
                    benchmark=benchmark,extended=extended)
        from tools.dashboard import render
        html=render(report,cases)
        more=render_detail(report)
        for href in re.findall(r'href="([^"]+)"',html+more):
            if not href.startswith(("#","data:")):
                require((ROOT/href).is_file(),"报告缺失链接 "+href)
        write(page,html)
        write(detail,more)
        save(status,report)
        manifest()
        print(count,"项测试通过。报告",page)
        return 0
    except Exception as e:
        from html import escape
        save(status,dict(header,status="failed",reason=str(e),trace=traceback.format_exc()))
        for path in (page,detail):
            write(path,'<meta charset="utf-8"><h1>本轮验收失败</h1><pre>'+escape(str(e))+'</pre>')
        traceback.print_exc()
        return 1


if __name__=="__main__":
    sys.exit(accept())
