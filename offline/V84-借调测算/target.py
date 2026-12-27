"""Supplemental sensitivity test. Limit operation finish times to precedence lower bounds.
Prioritize local assignments when an employee can be assigned without a new loan.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys, subprocess, os
from time import perf_counter
from trial import CORES,HOME
OUT=HOME/'target'
TEST=[6,8,10,12,14,16,18,20,22,24,28,32]


def search(cap,cpu,seed=113,seconds=30):
    from limited import Capped,joint,views
    import bench
    bench.bind(cpu)
    d=views.load()
    start=perf_counter()
    end=start+seconds
    s=Capped(d,cap)
    for p in d['plans']:
        steps=[k for k in s.topo if s.plans[k[0]]['plan']==p['plan']]
        limit=max(s.early[k]+s.length[k] for k in steps)
        for k in steps:
            s.late[k]=min(s.late[k],limit-s.length[k])
    for k in reversed(s.topo):
        for a in s.pred[k]:
            s.late[a]=min(s.late[a],s.late[k]-s.length[a])
    result=None
    times=0
    valid=0
    for i in range(20):
        if perf_counter()>end-.25:
            break
        r,state=s.reserve(seed+i,end-.2)
        if not r:
            continue
        for a in range(12):
            if perf_counter()>end-.2:
                break
            s.fee=[350,150,85,60][(a+i)%4]
            z,why=s.fill(r,seed+23*i+a,end-.15,a%3)
            times+=1
            if not z:
                continue
            try:
                x=joint.audit(s,*z)
            except ValueError:
                continue
            if perf_counter()>end:
                break
            valid+=1
            cost=[len(x['loan_ids']),x['overtime']+x['transfer'],x['people']]
            views.require(cost[0]<=cap and x['finish']==1440,'trial violated target')
            if not result or result['cost']>cost:
                result=dict(cap=cap,source=views.stamp(d),seed=seed,rows=z[0],briefings=z[1],cost=cost,
                            seconds=round(perf_counter()-start,3))
    info=dict(cap=cap,seed=seed,tried=times,valid=valid,elapsed=round(perf_counter()-start,3),
              budget=seconds,cpu=cpu,status='feasible' if result else 'unknown')
    print(info,flush=True)
    views.save(OUT/(str(cap)+'.json'),info)
    if result:
        result.update(elapsed=info['elapsed'])
        views.check_joint(d,result,'company')
        views.save(OUT/f'target-{cap:03}.json.gz',result)


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    if len(sys.argv)==3:
        search(*map(int,sys.argv[1:]))
    else:
        env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                 OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
        def lane(i):
            for cap in TEST[i::len(CORES)]:
                subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),
                                str(cap),str(CORES[i])],env=env,check=True)
        with ThreadPoolExecutor(len(CORES)) as pool:
            list(pool.map(lane,range(len(CORES))))
