"""V8.7 离线入口。每次以同一输入快照独立测算。"""
import argparse
from pathlib import Path
from bridge87 import v,engine86,HOME
import windows87, live87, memory87, exact87, curves87, links87


def execute(mode,data,*,catalog=None):
    case=data['case']
    req=data.get('request',{})
    if mode=='links':
        return links87.run(case,req,catalog=catalog)
    if mode=='solve':
        return engine86.solve(case,**req)
    modules=dict(windows=windows87,live=live87,memory=memory87,exact=exact87,curves=curves87)
    return modules[mode].run(case,req)


def example(mode):
    if mode in ('live','windows'):
        case,q=(live87 if mode=='live' else windows87).demo()
    elif mode=='exact':
        case,q=exact87.conflict(),{}
    elif mode=='links':
        return v.read(HOME/'evidence/搭接/临时搭接.json')
    else:
        z=v.read(HOME/'evidence/移窗/W01.json')
        case=z['case']
        q=z['request'] if mode=='curves' else dict(seconds=5)
        if mode=='memory':q['namespace']='W01'
    return dict(case=case,request=q)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['windows','memory','live','exact','solve','curves','links'])
    arg=p.add_mutually_exclusive_group(required=True)
    arg.add_argument('--input',type=Path,help='含 case 和 request 的 JSON 或 JSON.GZ')
    arg.add_argument('--demo',action='store_true')
    p.add_argument('--roles',type=Path,help='本地试验的授权名单')
    p.add_argument('--out',type=Path,required=True,help='新建的结果文件')
    args=p.parse_args()
    if args.out.exists() or not args.out.name.endswith(('.json','.json.gz')):
        p.error('请使用新的 .json 或 .json.gz 文件名')
    if args.roles and args.mode!='links':p.error('角色信息仅用于搭接审批')
    data=example(args.mode) if args.demo else v.read(args.input)
    store=links87.Catalog(HOME/'outputs/标准接续.sqlite',v.read(args.roles)) if args.roles else None
    r=execute(args.mode,data,catalog=store)
    v.save(args.out,r)
    print(args.mode,r.get('status',r.get('complete','已输出')),r.get('recommended',''),
          r.get('memory',{}).get('route',''),r.get('extension',''),args.out)
    if r.get('status') in ('unknown','review','infeasible','unsupported') or r.get('complete') is False:
        raise SystemExit(2)


if __name__=='__main__':
    main()
