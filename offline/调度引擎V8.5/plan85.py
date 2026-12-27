"""Run a sample or a local multi-plan JSON file. Never write to an input file."""
import argparse
import json
import gzip
from pathlib import Path
from engine85 import solve,sample,v
from history85 import matches


def main():
    parser=argparse.ArgumentParser(description='按输入计划和可用名册联合试算')
    test=parser.add_mutually_exclusive_group(required=True)
    test.add_argument('--input',type=Path,help='V7 多机组格式 .json 或 .json.gz')
    test.add_argument('--sample',type=int,choices=[100,500,1000])
    parser.add_argument('--seed',type=int,default=113)
    parser.add_argument('--cap',type=int)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--edges',type=Path,help='额外搭接数组')
    parser.add_argument('--prices',type=Path,help='非负单价对象')
    parser.add_argument('--memory',action='store_true',help='若专题指纹相同，复验历史班表')
    parser.add_argument('--out',type=Path,required=True,help='新建 .json 或 .json.gz 文件')
    args=parser.parse_args()
    if args.out.exists() or not args.out.name.endswith(('.json','.json.gz')):
        parser.error('请指定未被占用的 .json 或 .json.gz 文件名')
    data=sample(args.sample) if args.sample else v.read(args.input)
    read=lambda file:json.loads(file.read_text(encoding='utf-8-sig'))
    res=solve(data,seconds=args.seconds,cap=args.cap,seed=args.seed,
              edges=read(args.edges) if args.edges else [],prices=read(args.prices) if args.prices else None,
              history=matches(data) if args.memory else None)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    payload=json.dumps(res,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    with args.out.open('xb') as f:
        f.write(gzip.compress(payload,mtime=0) if args.out.suffix=='.gz' else payload)
    print(res['status'],args.out)
    for k,w in res['choices'].items():
        m=next(x['m'] for x in res['options'] if x['id']==w)
        print(k,w,'实借',m['loans'],'投入',m['people'],'台时',m['stop']/60,
              '转场人时',m['travel']/60,'加班人时',m['overtime']/60,'估算费用',res['estimates'][w])
    return 0 if res['options'] else 2


if __name__=='__main__':
    raise SystemExit(main())
