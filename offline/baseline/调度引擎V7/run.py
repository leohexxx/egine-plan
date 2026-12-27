"""V7 单一入口。文件在本地读取，所有结果写到独立目录。"""
import argparse
from pathlib import Path
import json
from hashlib import sha256
import sys
from time import perf_counter
from planner.service import trial
from planner.fixed import gaps
from planner.report import render_html
from planner.forecast import forecast
from planner.timeline import audit_timeline
from planner.dispatch import dispatch
from planner.coordination import compare_units, _approved, _executing
from planner.rescue import recommend_rescue
from planner.alternatives import alternatives, reconsider
from planner.memory_ga import solve as ga_solve, save_record, load_record

ROOT=Path(__file__).resolve().parent
EXAMPLES=ROOT/"examples"
CASES={"timeline":"timeline","forecast":"forecast","rescue":"rescue",
       "source":"source","joint_support":"joint_support","memory":"memory",
       "multistart":"T02_joint","support_scale":"joint_support",
       "alternatives":"dispatch","defer":"defer",
       "gaps":"gaps","dispatch":"dispatch","company":"dispatch","unit":"dispatch"}


def read(path):
    path=Path(path)
    if path.suffix.lower()==".gz":
        import gzip
        with gzip.open(path,"rt",encoding="utf-8-sig") as stream:
            return json.load(stream)
    return json.loads(path.read_text("utf-8-sig"))


def write(path, text):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(text,encoding="utf-8")


def save(path,result):
    write(path,json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))


def compute(path, mode, *, seconds=10, patches=None, decisions=None, engine="auto",
            memory=None,seed=113,evaluations=240,replay=False,compare=False,retain=False,diversify=False,
            polish=False,on_best=None,attempts=4,briefing_strategy=None):
    if path.suffix.lower()==".xlsx":
        from planner.workbook import read_dispatch_workbook,read_workbook
        if mode=="source":
            from planner.fieldbook import read_fieldbook
            data=read_fieldbook(path)
        elif mode in ("dispatch","company","unit","alternatives","defer","multistart"):
            data=read_dispatch_workbook(path)
        elif mode in ("select","time","people","overtime"):
            data=read_workbook(path)
        else:
            raise ValueError("该专项使用对应 JSON 样例作为填报格式")
    else:
        data=read(path)
    if mode in CASES and (patches or decisions):
        raise ValueError("临时补值或搭接确认只适用于单机组试算")
    if mode in ("select","time","people","overtime"):
        result=trial(data,patches,mode=mode,decisions=decisions,seconds=seconds,engine=engine)
    elif mode=="source":
        from planner.source import prepare_source
        result=prepare_source(data)
        if not result.get("inspection",{}).get("errors"):
            result["trial"]=trial(result["plan"],seconds=seconds)
            result["status"]=result["trial"]["code"]
        else:
            result["status"]="review"
    elif mode=="multistart":
        from planner.multistart import solve
        if briefing_strategy is not None:
            data=dict(data,briefing_strategy=briefing_strategy)
        result=solve(data,seconds=seconds,seed=seed,on_best=on_best,attempts=attempts)
        result["briefing_strategy"]=data.get("briefing_strategy","early")
    elif mode=="support_scale":
        from planner.support_scale import search
        result=search(data,seconds=seconds,seed=seed,limit=176)
    elif mode=="joint_support":
        from planner.joint_support import compare_joint
        result=compare_joint(data,seconds=seconds)
    elif mode=="memory":
        opts=dict(record=load_record(memory) if memory else None,seed=seed,retain=retain,diversify=diversify,
                  evaluations=evaluations,seconds=seconds)
        if compare:
            from planner.memory_ga import compare as compare_ga
            if not memory or replay:
                raise ValueError("双路择优须提供历史，不能同时指定直接复用")
            result=compare_ga(data,**opts)
        else:
            result=ga_solve(data,**opts,replay_only=replay)
        if polish:
            from planner.polish import improve
            result=improve(data,result,seconds=min(seconds,5))
    elif mode=="gaps":
        result=gaps(data,seconds=seconds)
    elif mode=="forecast":
        result=forecast(data)
    elif mode=="rescue":
        result=recommend_rescue(data)
    elif mode=="timeline":
        result=audit_timeline(data)
    elif mode=="alternatives":
        result=alternatives(data,seconds=seconds)
    elif mode=="defer":
        result=reconsider(data,data.get("defer",[]))
    elif mode=="company":
        result=compare_units(data)
    else:
        scope="unit" if mode=="unit" else "company"
        if _executing(data):
            result=dict(status="review",verified=False,message="执行期仅允许核实和查询")
        else:
            result=dispatch(data,scope)
            if result["status"]=="feasible":
                _approved(data,result,scope)
    result["source"]=dict(file=path.name,sha256=sha256(path.read_bytes()).hexdigest(),
                          mode=mode,write_back=False)
    return result


def export(out,name,result):
    if result.get("record"):
        memory_path=out/(name+".record.json")
        save_record(memory_path,result["record"])
        result={k:v for k,v in result.items() if k!="record"}
        result["record_file"]=memory_path.name
    save(out/(name+".json"),result)
    if "solutions" in result:
        write(out/(name+".html"),render_html(result))


def demos(out):
    examples=[("T01","T01","select"),("T01_invalid","T01_invalid","select"),
              ("T01_patch","T01_invalid","select"),("T01_people","T01_hours","people"),
              ("T01_time","T01_hours","time"),("T01_overtime","T01_hours","overtime"),
              ("T02","T02","select"), ("T03","T03","select"), ("T04","T04","select")]
    examples.extend([("T01_hours","T01_hours","select"),("T02_joint","T02_joint","dispatch")])
    examples.extend((mode,name,mode) for mode,name in CASES.items())
    result={}
    for name,source,mode in examples:
        start=perf_counter()
        path=EXAMPLES/(source+".json")
        if name=="T01":
            path=ROOT/"data/T01填写示例.xlsx"
        if name=="source":
            path=ROOT/"data/现场回放填写示例.xlsx"
        if name=="company":
            path=ROOT/"data/联合调度填写示例.xlsx"
        patch=read(EXAMPLES/"T01_patch.json") if name=="T01_patch" else None
        r=compute(path,mode,patches=patch,seconds=15)
        export(out,name,r)
        status=r.get("code",r.get("status",r.get("ok","已测算")))
        result[name]=dict(file=path.name,seconds=round(perf_counter()-start,4),status=status)
        print(name,status,flush=True)
    for sample,mode in (("memory_next","memory"),("forecast_routes","forecast"),
                        ("source_confirmed","source"),("loans","company"),("impact","rescue")):
        args=dict(memory=out/"memory.record.json",compare=True,retain=True,diversify=True) if mode=="memory" else {}
        start=perf_counter()
        r=compute(EXAMPLES/(sample+".json"),mode,**args)
        export(out,sample,r)
        result[sample]=dict(file=sample+".json",seconds=round(perf_counter()-start,4),
                            status=r.get("status","已测算"))
    save(out/"index.json",result)
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description="定年修 V7 只读排程与验收")
    p.add_argument("input",nargs="?",type=Path,help="JSON 或对应的 Excel 工作簿")
    p.add_argument("--mode",choices=["select","time","people","overtime",*CASES],default="select")
    p.add_argument("--seconds",type=float,default=10,help="每轮整数求解上限秒数，不含建模")
    p.add_argument("--engine",choices=["auto","exact","ga","sgs"],default="auto")
    p.add_argument("--patches",type=Path)
    p.add_argument("--decisions",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--progress",action="store_true",help="联合多次试排时，及时写出已核验的较好候选")
    p.add_argument("--briefing-strategy",choices=["early","release"],help="仅调整交底候选的尝试顺序，保留交底和人员约束")
    p.add_argument("--attempts",type=int,default=4,help="联合试排次数上限，1 到 100，默认 4")
    p.add_argument("--memory-in",type=Path,help="从已有 .record.json 读取上一轮遗传搜索结果")
    p.add_argument("--replay",action="store_true",help="相同输入重验通过即返回，变化时自动搜索")
    p.add_argument("--compare",action="store_true",help="分别在同一预算下从头排、带记忆排，另行复核后择优。总预算为两倍")
    p.add_argument("--evaluations",type=int,default=240,help="记忆遗传算法最多评估多少个候选")
    p.add_argument("--seed",type=int,default=113)
    p.add_argument("--polish",action="store_true",help="择优后另用至多 5 秒尝试在原工期内改善人员匹配")
    p.add_argument("--retain",action="store_true",help="分批放开旧安排，另存尽量保留原班表的备选方案")
    p.add_argument("--diversify",action="store_true",help="交替试验不同配人偏好，给跨工种稀缺人员留出机会")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--demo",action="store_true")
    group.add_argument("--accept",action="store_true")
    args=p.parse_args(argv)
    if not 0<args.seconds<86400:
        p.error("每轮求解上限须大于 0 且小于 86400 秒")
    if (args.progress or args.attempts!=4 or args.briefing_strategy) and (args.mode!="multistart" or args.demo or args.accept):
        p.error("阶段输出或试排次数仅用于 --mode multistart")
    if args.demo or args.accept:
        if args.input or args.out or args.patches or args.decisions:
            p.error("批量示范与验收使用内置输入及 results 目录")
        if args.accept:
            from tools.acceptance import accept
            return accept()
        demos(ROOT/"results/demo")
        return 0
    if args.retain and (not args.memory_in or args.replay):
        p.error("分批保留需要历史，不能指定原样直接复用")
    if args.mode!="memory" and (args.memory_in or args.replay or args.compare or args.retain or args.diversify or args.polish):
        p.error("记忆参数用于 --mode memory")
    if args.replay and not args.memory_in:
        p.error("直接复用须给 --memory-in")
    if args.memory_in and not args.memory_in.is_file():
        p.error("指定的历史文件不存在")
    path=args.input or EXAMPLES/(CASES.get(args.mode,"T01")+".json")
    out=args.out or ROOT/"results/trials"
    name=path.stem+"-"+args.mode
    targets={(out/(name+ext)).resolve() for ext in (".json",".html",".record.json",".record.json.part")}
    if any(x and x.resolve() in targets
           for x in (path,args.patches,args.decisions,args.memory_in)):
        p.error("输出不得覆盖输入")
    on_best=None
    if args.progress:
        from uuid import uuid4
        session=out/(name+"-"+uuid4().hex[:12])
        session.mkdir(exist_ok=False,parents=True)
        print("本次中间方案目录",session.resolve(),flush=True)
        def on_best(candidate):
            dest=session/f"verified-{candidate['best_attempt']:03d}.json"
            tmp=dest.with_suffix(".part")
            save(tmp,dict(candidate,briefing_strategy_override=args.briefing_strategy))
            tmp.replace(dest)
            print("已核验",len(candidate["selected"]),"张，耗时",candidate["elapsed_seconds"],"秒",dest,flush=True)
    r=compute(path,args.mode,seconds=args.seconds,engine=args.engine,on_best=on_best,attempts=args.attempts,
              memory=args.memory_in,seed=args.seed,evaluations=args.evaluations,replay=args.replay,compare=args.compare,
              retain=args.retain,diversify=args.diversify,polish=args.polish,briefing_strategy=args.briefing_strategy,
              patches=read(args.patches) if args.patches else None,
              decisions=read(args.decisions) if args.decisions else None)
    export(out,name,r)
    print(r.get("status", r.get("ok","已测算")), (out/(name+".json")).resolve())
    if "comparison" in r:
        print("择优分支",r["comparison"]["winner"],"实际使用历史",r["comparison"]["history_applied"])
    if r.get("record"):
        print("记忆文件", (out/(name+".record.json")).resolve())
    elif args.mode=="memory":
        print("未保存记忆，请核对机组类型、临时例外和排程状态")
    if "solutions" in r:
        print((out/(name+".html")).resolve())
    status=r.get("code",r.get("status"))
    if status in ("invalid","partial","shortage","unknown","review","infeasible") or r.get("ok") is False:
        return 2
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,KeyError,FileNotFoundError,TypeError,PermissionError) as e:
        print("本次输入或输出需核实",e,file=sys.stderr)
        sys.exit(2)
