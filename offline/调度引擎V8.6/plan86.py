"""Unified local CLI. The original employee roster and business records are read-only."""
from pathlib import Path
import argparse,json,gzip
import engine86 as engine
import samples86
from decide86 import coordinate,interruption,recommend,repair,shortage,support


def calculate(action,d,options):
    if action=='review':
        from review86 import review
        return review(d,**options)
    if action=='rescue':
        from rescue86 import run
        return run(d,options)
    if action=='forecast':
        from workflow86 import trial
        return trial(d,**options)
    return dict(solve=engine.solve,select=recommend,gaps=shortage,move=coordinate,
                impact=interruption,donor=support,repair=repair)[action](d,**options)

def main():
    p=argparse.ArgumentParser(description='定年修 V8.6 只读试算')
    p.add_argument('action',choices=['solve','select','review','rescue','forecast','gaps','move','impact','donor','repair'])
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--input',type=Path)
    group.add_argument('--sample',choices=['annual','pause','relief','large','optional','gap_input','100','500','1000'])
    p.add_argument('--options',type=Path,help='JSON 对象，字段与接口关键字参数相同')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.out.exists() or not a.out.name.endswith(('.json','.json.gz')):
        p.error('输出须为新建的 .json 或 .json.gz')
    d=engine.v.read(a.input) if a.input else (engine.base.sample(int(a.sample)) if a.sample.isnumeric() else getattr(samples86,a.sample)())
    options=engine.v.read(a.options) if a.options else {}
    mark=engine.v.stamp(d)
    r=calculate(a.action,d,options)
    if mark!=engine.v.stamp(d):
        raise ValueError('输入被改变，停止导出')
    content=json.dumps(r,ensure_ascii=False,allow_nan=False,indent=None if a.out.suffix=='.gz' else 2).encode()
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open('xb') as f:
        f.write(gzip.compress(content,mtime=0) if a.out.suffix=='.gz' else content)
    print(a.action,r.get('status',r.get('preferred','请查阅方案')),a.out)
    for x in r.get('options',[]):
        if 'm' in x:
            m=x['m']
            print(x['id'],'人数',m['people'],'借调',m['loans'],'工期台时',m['stop']/60,
                  '转场人时',m['travel']/60,'加班人时',m['overtime']/60)
    return 2 if r.get('status') in ('unknown','invalid','review','shortage') else 0

if __name__=='__main__':
    raise SystemExit(main())
