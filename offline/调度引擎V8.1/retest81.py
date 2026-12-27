"""Launch fresh matched pairs outside the sealed runs. Default to the eight previously lost cases."""
import argparse,subprocess,sys
from pathlib import Path
import v81base,bench,contest,compare,check
from v81base import V8,HOME
from contest import require,read,save,file,protocol,entries,ORIGINAL
from analyse81 import fmt,sheet


def choose(group):
    losses={(x['case'],x['seed']) for x in read(V8/'evidence/comparison.json')['groups'] if x['result']=='负'}
    if group=='all':return entries()
    if group=='main':return [x for x in entries() if x[0]=='cold']
    if group=='memory':return [x for x in entries() if x[0]!='hold']
    if group=='eight':return [x for x in entries() if x[0]=='cold' and x[1:3] in losses]
    return [x for x in entries() if x[0] in ('cold','repeat') and x[1]==group]


def child(args,tasks):
    import short_hybrid,joint_hybrid,short_exact,joint_exact
    if args.worker=='v81':
        import adaptive
        solve=adaptive.solve
    else:solve=contest.hybrid.solve
    env=bench.prepare()
    v=args.worker
    spec=dict(protocol(v),environment=env,tasks=[list(x) for x in tasks],retest=contest.sha(Path(__file__)))
    for k,z in contest.race.snapshots().items():require(ORIGINAL[k]==z,k)
    dest=contest.RUNS/v
    dest.mkdir(exist_ok=False)
    save(dest/'protocol.json',spec)
    for x in tasks:contest.run_one(v,x,spec,solve)


def report(tasks):
    import audit81
    a,b=[read(contest.RUNS/v/'protocol.json') for v in contest.LABELS]
    require(all(a[k]==b[k] for k in ('inputs','environment','history','runner','tasks','retest')),'different conditions')
    lines=[]
    end=''
    for v in contest.LABELS:
        from collections import Counter
        counts=Counter()
        for k,c,s,t in tasks:
            r=read(file(v,k,c,s))
            require(end<=r['start'],'overlap')
            end=r['end']
            d=contest.hybrid.context(contest.material(c))
            audit81.one(v,k,c,s,t,r,d,a['inputs'][c],counts)
    for k,c,s,t in tasks:
        x,y=[read(file(v,k,c,s)) for v in contest.LABELS]
        left,right=compare.rank(x),compare.rank(y)
        lines.append([k,c,s,t,fmt(left),fmt(right),compare.verdict(right,left),x['outer_seconds'],
                      y['outer_seconds'],x['business_verified'],y['business_verified']])
    sheet(contest.RUNS/'本机复测.csv','组别 样本 种子 时限 V8 V8.1 结果 原耗时 新耗时 原工时已核 新工时已核'.split(),lines)
    print('PASS',len(tasks),'pairs',contest.RUNS/'本机复测.csv')


def main():
    p=argparse.ArgumentParser(description='独立进程串行复测新旧两版，必须使用空白输出目标')
    p.add_argument('--group',default='eight',choices=['eight','main','memory','all',*bench.CASES])
    p.add_argument('--core',type=int,default=6)
    p.add_argument('--out',required=True,type=Path,help='位于本目录 outputs 下的新子目录')
    p.add_argument('--worker',choices=contest.LABELS,help=argparse.SUPPRESS)
    args=p.parse_args()
    output=args.out.resolve()
    if not output.is_relative_to(HOME/'outputs') or output==HOME/'outputs':p.error('请选择 outputs 下的子目录')
    if args.core<0:p.error('逻辑核编号不可为负')
    contest.RUNS=output
    contest.CORE=bench.CORE=args.core
    trials=choose(args.group)
    require(len(trials)>0,'empty comparison')
    if args.worker:return child(args,trials)
    output.mkdir(parents=True,exist_ok=False)
    for v in contest.LABELS:
        subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),'--group',args.group,
                  '--out',str(output),'--core',str(args.core),'--worker',v],check=True)
    report(trials)


if __name__=='__main__':main()
