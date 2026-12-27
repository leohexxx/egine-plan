"""Single-core runs. Independent CPU budgets; input checked before and after each run."""
import os,sys,subprocess,argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
HOME=Path(__file__).resolve().parent
os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',MKL_NUM_THREADS='1')
def run(n,core,budget,folder,cap=None):
    from engine85 import solve,sample,v
    import bench
    bench.bind(core)
    d=sample(n)
    original=v.stamp(d)
    folder.mkdir(exist_ok=True,parents=True)
    prefix=str(n)+('-unit' if cap==0 else '-company')
    with (folder/(prefix+'.txt')).open('w',encoding='utf-8') as f:
        def report(info):
            print(info,file=f,flush=True)
        result=solve(d,seconds=budget,seed=113,cap=cap,progress=report)
    v.require(original==v.stamp(d)==result['source'],'输入变更')
    result['cpu']=core
    v.save(folder/(prefix+'.json.gz'),result)
    print(prefix,result['status'],result['elapsed'],result['first'],result['lower'],len(result['options']),result['choices'],flush=True)
    for r in result['options']:
        if r['id'] in result['choices'].values():
            print(n,r['id'],r['phase'],{k:v for k,v in r['m'].items() if k not in ('borrowed','resume')},flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--case',type=int)
    p.add_argument('--unit',action='store_true')
    p.add_argument('--cpu',type=int,default=8)
    p.add_argument('--budget',type=int,default=300)
    p.add_argument('--out',default='evidence/V85')
    args=p.parse_args()
    if args.case:
        run(args.case,args.cpu,args.budget,HOME/args.out,0 if args.unit else None)
    else:
        def lane(job):
            n,cpu,unit=job
            cmd=[sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),'--case',str(n),'--cpu',str(cpu),
                '--budget',str(args.budget),'--out',args.out]
            subprocess.run(cmd+(['--unit'] if unit else []),check=True,env=dict(os.environ,PYTHONHASHSEED='0'))
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lane,[(500,0,True),(500,2,False),(1000,4,True),(1000,6,False),(100,8,False)]))
