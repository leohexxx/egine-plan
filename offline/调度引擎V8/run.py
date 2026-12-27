"""Offline CLI. Only write new files to a new output directory."""
from __future__ import annotations
import argparse,csv,json,importlib.util,sys
from pathlib import Path
import boot
from bench import V7,read,save


def initialize_solver():
    """Use one shared HiGHS thread pool for V7 services and V8 in this worker.

    SciPy/HiGHS keeps the size of its first scheduler for the process.
    The legacy V7 solver uses automatic sizing. On a multi-core host, calling
    it first prevents later single-thread V8 models from running (status 4).
    Initialise once through the public API, without resetting a live pool.
    """
    import warnings
    from scipy.optimize import milp
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",message="Unrecognized options detected.*threads.*",category=RuntimeWarning)
        probe=milp([1.0],integrality=1,options={"threads":1})
    if not probe.success or probe.fun!=0:
        raise RuntimeError("无法初始化单线程 HiGHS，请在新的 Python 工作进程中先加载 run 模块。")


initialize_solver()
from hybrid import solve,context,score
from planner.timeline import audit_rows
from planner.multistart import _score
from planner.service import demand
from planner.constraints import attach_resources
from planner.external import load_external


def legacy_module():
    spec=importlib.util.spec_from_file_location("v7_services",V7/"run.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def export_csv(dest,data,choice,scope,objective):
    d=context(data)
    if "plans" in d:
        s=_score(d,objective,scope,choice['rows'],choice["briefings"])
        timeline=s["timeline"]
        start=0
        resume=s['resume']
    else:
        timeline=audit_rows(d,choice["rows"]) if d.get("rules") else None
        start=d.get("start_minute",0)
        resume={d["plan"]:choice["resume"]+start}
    by_id={o['id']:(p,o) for p in d.get("plans",[d]) for o in p['orders']}
    def csv_table(suffix,head,rows):
        def safe(v):
            if isinstance(v,str) and v.lstrip().startswith(("=","-","+","@")):return "'"+v
            return v
        with (dest.parent/(dest.name+suffix+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            tab=csv.writer(f)
            tab.writerow(head)
            for row in rows:tab.writerow([safe(v) for v in row])
    selected=set(choice['selected'])
    csv_table('委托单',['计划号','机组','委托单','标准项目','原优先级','本次必做含前置','已排入','可建议延期','计划复机分钟'],
        ([p.get('plan'),p.get('unit'),k,o['standard'],o['priority'],k in choice['required'],k in selected,
          k in choice['suggest_defer'],resume.get(p['plan'])] for k,(p,o) in by_id.items()))
    csv_table('工序',['单号','工序','开始分钟','结束分钟','工种','人员编号'],
        ([r['order'],r['step'],r['begin']+start,r['finish']+start,trade,w]
          for r in choice['rows'] for trade,w in ([(t,w) for t,crew in r["crew"].items() for w in crew] or [("无人占用","")])))
    save(dest.parent/(dest.name+"工种需求.json"),demand([dict(r,begin=r["begin"]+start,finish=r["finish"]+start)
                                                        for r in choice["rows"]]))
    if timeline:
        save(dest.parent/(dest.name+"人员曲线.json"),dict(curves=timeline["curves"],totals=timeline["totals"]))
        names={"work":"施工","wait":"等待","transfer":"转场","busy":"其他占用","briefing":"交底"}
        csv_table('人员时间轴',['人员','类别','开始分钟','结束分钟','单号','工序','岗位','正常分钟','加班分钟','夜间分钟','转场来源'],
                  ([e['worker'],names.get(e['kind'],e['kind']),e['begin'],e['finish'],e.get("order"),e.get("step"),
                    e.get("trade"),e.get("normal_minutes"),e.get("overtime_minutes"),e.get("night_minutes"),e.get("from_order")]
                  for e in sorted(timeline['events'],key=lambda e:(e["worker"],e["begin"]))))


def load_input(path,form="auto"):
    if path.suffix.lower()!='.xlsx':return read(path)
    from planner.workbook import read_dispatch_workbook,read_workbook
    if form=="joint":return read_dispatch_workbook(path)
    return read_workbook(path)


def execute(a):
    if a.mode!="hybrid":
        if a.history or a.v7_source or a.fixed or a.goal or a.tolerance is not None or a.scope!="company":
            raise ValueError("专项业务入口不接收混合算法专属选项")
        return legacy_module().compute(a.input,a.mode,seconds=a.seconds,seed=a.seed,
                external_in=a.external,external_before=a.previous,resource_in=a.resources),None
    data=load_input(a.input,a.form)
    if a.resources:data=attach_resources(data,read(a.resources))
    for key,path in (("external",a.external),("external_before",a.previous)):
        if path:
            if key in data:raise ValueError("不能重复提供外部条件")
            data[key]=load_external(path)
    if a.v7_source and not a.history:raise ValueError("迁移时需同时提供 V7 原始输入及历史文件")
    history=a.history
    if a.v7_source:
        history=dict(v7_data=load_input(a.v7_source,a.form),v7_record=read(a.history))
    def show(z,rows,talks):
        print(f"{z['at']:.3f} 秒　{z['source']}　入选 {z['count']}　目标 {z['rank']}",flush=True)
    import short_hybrid,joint_hybrid
    res=solve(data,seconds=a.seconds,seed=a.seed,scope=a.scope,objective=a.goal,tolerance=a.tolerance,
            fixed=a.fixed,history=history,repeat='improve' if a.improve else 'reuse',
            progress=show,decisions=read(a.decisions) if a.decisions else None,
            patches=read(a.patches) if a.patches else None,keep_memory=not a.no_save)
    if "external" in data or "external_before" in data:
        try:res['external_snapshot']=context(data)['external']
        except (ValueError,KeyError):pass
    return res,data


def passes_strict(result,mode):
    """Do not treat mere completion of a query or a proposal as a verified schedule."""
    if mode=="hybrid":
        return (result.get("verified") is True and result.get("business_verified") is True
                and not result.get("solver_error") and result.get("status") not in ("partial","review","unknown"))
    if mode=="timeline":
        return result.get("ok") is True and not result.get("errors") and not result.get("warnings")
    return (result.get("verified") is True and result.get("status")=="feasible"
            and result.get("ok",True) and result.get("constraints_verified",True)
            and not any(result.get(k) for k in ("errors","warnings","temporary_review","defects")))


def main(args=None):
    p=argparse.ArgumentParser(description="定年修 V8 离线试排。无业务写回。")
    p.add_argument('input',type=Path)
    p.add_argument('--out',type=Path,required=True,help="必须为新的输出目录")
    p.add_argument('--mode',default='hybrid',choices=('hybrid','forecast','source','timeline','gaps','rescue',
            'company','unit','joint_support','support_scale','defer','dispatch','alternatives'))
    p.add_argument('--form',choices=('short','joint'),default='short',help="Excel 表类型")
    p.add_argument('--goal',choices=('time','people','overtime'))
    p.add_argument('--scope',choices=('unit','company'),default='company')
    p.add_argument('--tolerance',type=int)
    p.add_argument('--fixed',action='store_true',help="清单全选，每张视为必做")
    p.add_argument('--seconds',type=float,default=30)
    p.add_argument('--seed',type=int,default=113)
    p.add_argument('--improve',action='store_true',help="对完整命中的历史继续择优")
    p.add_argument('--no-save',action='store_true',help="不写入 V8 记忆")
    p.add_argument('--strict',action='store_true',help="仅业务验算明确通过才返回成功，普通查询也按未验算处理")
    for name in ('history','v7-source','external','previous','resources','decisions','patches'):
        p.add_argument('--'+name,type=Path)
    a=p.parse_args(args)
    if a.out.exists():p.error("目标目录已存在，请另选目录以保留历史")
    if a.out.resolve().is_relative_to(V7.resolve()):p.error("V7 源目录只读，请指定独立目录")
    if a.mode!='hybrid' and (a.decisions or a.patches or a.improve):p.error("专项入口不支持这些选项")
    result,data=execute(a)
    a.out.mkdir(parents=True,exist_ok=False)
    if a.mode=="hybrid":
        record=result.pop('memory',None)
        if record:
            save(a.out/'history.json.gz',record)
        if result['verified'] and result.get('primary'):
            for key,name in [('primary','主方案'),('balanced','平衡方案')]:
                export_csv(a.out/name,data,result[key],a.scope,result['objective'])
    save(a.out/'result.json',result)
    print(result.get("status","已计算"),result.get("reason",""),a.out/'result.json')
    if a.strict and not passes_strict(result,a.mode):
        print("未取得业务校验通过的排班或时间轴，请查看结果明细。",file=sys.stderr)
        return 2
    return 0 if a.mode!='hybrid' or result.get('verified') and result.get('status')!='partial' else 2


if __name__=='__main__':
    from zipfile import BadZipFile
    try:
        sys.exit(main())
    except (ValueError,KeyError,TypeError,OSError,BadZipFile,EOFError) as exc:
        print("输入或输出异常，请检查文件、列名和参数。",str(exc),file=sys.stderr)
        sys.exit(2)
