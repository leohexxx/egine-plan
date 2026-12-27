"""Reroster fixed operation times for the best run at each cap. Raw runs are immutable."""
from pathlib import Path
import os, sys, json, subprocess, gzip, argparse
from concurrent.futures import ThreadPoolExecutor
from trial import HOME, CAPS, SEEDS, CORES
from time import perf_counter as now


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def starts(cap):
    folder=HOME/'runs'
    files=[folder/f'cap-{cap:03}-{s}.json.gz' for s in SEEDS]
    if not all(f.exists() for f in files):
        raise ValueError('Incomplete run set')
    options=[]
    for p in files:
        r=load(p)
        if r['status']=='feasible':
            last=max(row['finish'] for row in r['rows'])
            rank=r['rank']
            options.append(((rank[0],last,*rank[1:]),p.stem.split('.')[0],r))
    return min(options)[1:]


def polish(cap,cpu,folder):
    from limited import views, Capped, joint, V84
    import bench, counter
    bench.bind(cpu)
    if cap<0:
        name,limit={-1:('unit',0),-2:('local',2),-3:('company',104)}[cap]
        sol=views.read(V84/'evidence'/(name+'.json.gz'))
    else:
        name,sol=starts(cap)
        limit=cap
    t=now()
    result=counter.run(sol,mode='balanced',cap=limit,seed=113,passes=4,verbose=False)
    views.require(result is not None,'initial witness not retained')
    s=Capped(views.load(),limit)
    def stats(z):
        c=joint.audit(s,z['rows'],z['briefings'])
        n=len(c['loan_ids'])
        views.require(n<=limit,'over limit')
        return [n,c['overtime']+c['transfer'],c['people']]
    initial=stats(sol)
    final=stats(result)
    result.update(parent=name,cap=limit,initial=initial,final=final,elapsed=round(now()-t,4),
                  message='同工序与交底时刻，人员重配。保留合格的原始班表作对照。')
    views.save(folder/(name+'.json.gz'),result)
    print(name,initial,final,result['elapsed'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--worker',nargs=2,type=int)
    p.add_argument('--folder',default='reroster')
    args=p.parse_args()
    folder=HOME/args.folder
    folder.mkdir(parents=True,exist_ok=True)
    if args.worker:
        polish(*args.worker,folder)
    else:
        env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                 OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
        def lane(i):
            for cap in (CAPS+[-1,-2,-3])[i::len(CORES)]:
                subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),
                    '--folder',args.folder,'--worker',str(cap),str(CORES[i])],env=env,check=True)
        with ThreadPoolExecutor(len(CORES)) as pool:
            list(pool.map(lane,range(len(CORES))))
