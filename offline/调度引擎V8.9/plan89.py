"""Offline quoting and optional cost-driven improvement for a single feasible case."""
from pathlib import Path
import argparse,json
from bridge89 import upper88,v
from compare89 import path,schedules
from prices89 import compare,verified,rates,require,yuan,SCOPES,DEFAULT
from local89 import run


def calculate(d,reference,variants,price,scope='保限',iterations=0):
    variants=list(variants)
    if price is not None:rates(price)
    rows=verified(d,reference,variants)
    lookup={'S27':reference,**{k:x for k,_,x in variants}}
    before=compare(rows,price,scope)
    if iterations:
        require(price is not None,'报价未提供，不能按金额优化')
        limit=len(d['workers']) if scope=='放开' else rows[0]['m']['loans']
        search=run(d,reference,lookup[before['recommended']],price,cap=limit,rounds=iterations)
        extra=[('NEW'+str(i),'成本寻优',x) for i,x in enumerate(search['options'],1)]
        require(all(k not in lookup for k,_,_ in extra),'NEW 编号冲突')
        rows.extend(verified(d,reference,extra)[1:])
        lookup.update({k:x for k,_,x in extra})
    result=compare(rows,price,scope)
    winner=result['recommended']
    return dict(source=v.stamp(d),rows=rows,comparison=result,previous=before['recommended'],
                selected=selection(lookup[winner]) if winner else None)


def selection(x):
    return {k:x[k] for k in ('rows','briefings','cap') if k in x}


def replay(n,price,scope):
    # Quick mode rechecks the winning schedule against the original input and labor ledger.
    data=v.read(path(n))
    rows=data['rows']
    a=compare(rows,price,scope)
    target=a['recommended'] or a['smallest']
    d,ref=upper88.read(n)
    require(v.stamp(d)==data['source'],'样例变更，请先重新验证全量方案')
    if target=='S27':
        x=ref
        batch=[]
    else:
        k,g,x=next(z for z in schedules(n,d,ref) if z[0]==target)
        batch=[(k,g,x)]
    for r in verified(d,ref,batch):
        require(r==next(z for z in rows if z['id']==r['id']),'班表核验不符')
    return dict(source=data['source'],rows=rows,comparison=a,selected=selection(x) if price else None)


def main():
    cli=argparse.ArgumentParser(description='V8.9 同一批委托单、各机组不晚于基准复机的比价与派工')
    src=cli.add_mutually_exclusive_group(required=True)
    src.add_argument('--size',type=int,choices=(500,1000))
    src.add_argument('--input',type=Path,help='包含 case, source, candidates 的 JSON')
    cli.add_argument('--scope',choices=SCOPES,default='保限')
    fees=cli.add_mutually_exclusive_group()
    fees.add_argument('--prices',type=Path)
    fees.add_argument('--demo',action='store_true')
    cli.add_argument('--optimize',type=int,choices=range(1,9),default=0,help='按给定单价重新寻优的轮数')
    cli.add_argument('--verify-all',action='store_true')
    cli.add_argument('--out',type=Path,help='新建 JSON，不覆盖现有文件')
    args=cli.parse_args()
    price=DEFAULT if args.demo else json.loads(args.prices.read_text(encoding='utf-8-sig')) if args.prices else None
    if args.input:
        x=v.read(args.input)
        cand=[(o['id'],'自备候选',o) for o in x.get('candidates',[])]
        res=calculate(x['case'],x['source'],cand,price,args.scope,args.optimize)
    elif args.optimize or args.verify_all:
        d,ref=upper88.read(args.size)
        res=calculate(d,ref,schedules(args.size,d,ref),price,args.scope,args.optimize)
    else:
        res=replay(args.size,price,args.scope)
    res['cost_unit']='1/6000 元'
    res['price_source']='示例单价' if args.demo else '未报价' if price is None else '传入单价'
    a=res['comparison']
    if a['recommended']:
        for r in a['results']:
            r.update(yuan=yuan(r['cost']),saving_yuan=yuan(r['delta']))
        r=a['results'][0]
        print(res['price_source'],args.scope,r['id'],r['people'],'人，候选最低',r['yuan'],'元，较原班表少',r['saving_yuan'],'元')
    else:print('缺少报价，仅输出技术指标，最少人数候选',a['smallest'])
    if args.out:
        with args.out.open('x',encoding='utf8') as f:json.dump(res,f,ensure_ascii=False)


if __name__=='__main__':main()
