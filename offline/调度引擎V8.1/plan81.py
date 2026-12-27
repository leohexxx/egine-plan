"""Public V8.1 CLI, with V8's audited facilities for specialist business operations."""
import argparse,sys
from pathlib import Path
import v81base
from v81base import V8
from bench import V7,read,save
from run import (export_csv,load_input,passes_strict,legacy_module,attach_resources,load_external)
from adaptive import solve,context,planned_reserves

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
    p=argparse.ArgumentParser(description="定年修 V8.1 自动选算法试排。无业务写回。")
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
    if a.out.resolve().is_relative_to(V8.resolve()):p.error("V8 基准目录只读，请另选输出目录")
    if a.mode!='hybrid' and (a.decisions or a.patches or a.improve):p.error("专项入口不支持这些选项")
    result,data=execute(a)
    a.out.mkdir(parents=True,exist_ok=False)
    if a.mode=="hybrid":
        decision=result.get("decision",{})
        print("路径",decision.get("route"),decision.get("reason",""))
        print("历史",decision.get("memory"),decision.get("memory_reason",""))
        if "affected" in decision:
            print("受影响单数",decision['affected'],"/",decision["orders"])
        record=result.pop('memory',None)
        if record:
            save(a.out/'history.json.gz',record)
        if result['verified'] and result.get('primary'):
            for key,name in [('primary','主方案'),('balanced','平衡方案')]:
                export_csv(a.out/name,planned_reserves(data),result[key],a.scope,result['objective'])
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
