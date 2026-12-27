"""V8.2 CLI. Scheduling and opt-in diagnostics have separate clocks and files."""
from __future__ import annotations
import argparse,sys
from pathlib import Path
import base82
from base82 import HOME,V7,V8,V81
import plan81
from bench import read
from adaptive import solve


def main(argv=None):
    p=argparse.ArgumentParser(add_help=False,allow_abbrev=False)
    p.add_argument('--analyze',action='store_true',help='排程后生成工期、利用率、预警与时间去向')
    p.add_argument('--saved',type=Path,help='只读分析已保存的 V8.1 或 V8.2 result.json')
    p.add_argument('--assignment',type=Path,help='投入名册、期初日期及证据 JSON')
    p.add_argument('--release-seconds',type=float,default=0,help='每份不同班表的减员试算秒数，默认关闭')
    p.add_argument('--simulation',type=Path,help='作业面、设备增容或增员的隔离试算 JSON')
    p.add_argument('--only',choices=['primary','balanced'],help='只分析指定方案，默认两个方案均核算')
    argv=list(sys.argv[1:] if argv is None else argv)
    opts,rest=p.parse_known_args(argv)
    if '-h' in argv or '--help' in argv:
        print('定年修 V8.2 人效诊断。排程引擎 V8.1。以下参数可选。')
        p.print_help()
        return plan81.main(['--help'])
    if not 0<=opts.release_seconds<=86400:p.error('减员预算超出范围')
    extras=bool(opts.analyze or opts.saved or opts.assignment or opts.release_seconds or opts.simulation or opts.only)
    # Only extract destination and input settings. Preserve all V8.1 arguments on pass-through.
    a=argparse.ArgumentParser(allow_abbrev=False)
    a.add_argument('--out',type=Path,required=True)
    a.add_argument('--form',default='short',choices=['short','joint'])
    a.add_argument('--seed',default=113,type=int)
    a.add_argument('--mode',default='hybrid')
    a.add_argument('--strict',action='store_true')
    if not opts.saved:
        for flag in ('history','v7-source','external','previous','resources','decisions','patches'):
            a.add_argument('--'+flag,type=Path)
        a.add_argument('--goal')
        a.add_argument('--scope')
        a.add_argument('--tolerance')
        a.add_argument('--seconds')
    a.add_argument('input',type=Path)
    args,unknown=a.parse_known_args(rest)
    out=args.out.resolve()
    if out.exists() or any(out.is_relative_to(q) for q in (V7,V8,V81,HOME/'evidence',HOME.parent/'baseline')):
        a.error('请选择新的输出目录，不可覆盖封存版本或历史证据')
    if not extras:return plan81.main(rest)
    if args.mode!='hybrid':a.error('专项业务无统一班表，请使用其原入口。人效分析适用于混合排程')
    if opts.saved and unknown:a.error('只读回放不支持调度输入变更')
    if opts.saved:
        data=plan81.load_input(args.input,args.form)
        result=read(opts.saved)
        rc=0
    else:
        rc=plan81.main(rest)
        result=read(out/'result.json')
        data=plan81.load_input(args.input,args.form)
        if args.resources:data=plan81.attach_resources(data,read(args.resources))
        for key,path in [('external',args.external),('external_before',args.previous)]:
            if path:data[key]=plan81.load_external(path)
    from efficiency82 import analyze
    from export82 import export
    report=analyze(data,result,assignment=read(opts.assignment) if opts.assignment else None,
        simulation=read(opts.simulation) if opts.simulation else None,release_seconds=opts.release_seconds,
        seed=args.seed,choices=[opts.only] if opts.only else None)
    export(out/'人效',data,report)
    print(report['status'],out/'人效'/'人效诊断.html')
    if args.strict and report['status']!='ok':return 2
    return rc


if __name__=='__main__':
    try:sys.exit(main())
    except (KeyError,ValueError,OSError,TypeError) as exc:
        print('输入或输出待核',str(exc),file=sys.stderr)
        sys.exit(2)
