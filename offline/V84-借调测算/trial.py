"""Run same-scope, single-CPU budget trials. No read of other caps or archived solutions."""
from pathlib import Path
from time import perf_counter as now
import json, sys, os, random, subprocess, argparse
from concurrent.futures import ThreadPoolExecutor

HOME=Path(__file__).resolve().parent
CAPS=[0,1,2,3,4,5,6,8,10,12,16,20,24,32,48,64,80,104,180]
SEEDS=(113,227,349)
CORES=[0,2,4,6,8,10]
BUDGET=20


def run(cap,seed,budget,cpu,folder):
    from limited import Capped, joint, views
    import bench
    bench.bind(cpu)
    d=views.load()
    stamp=views.stamp(d)
    start=now()
    end=start+budget
    s=Capped(d,cap)
    # Alternate scarce-crew handover windows under every limit.
    groups={g:a for g,(a,*_) in s.brief.items()}
    late=max(groups.values())
    def timing(first,later,crowded):
        return {g:a+s.q*(first if a!=late else crowded if '三部' in g[1] else later)
                for g,a in groups.items()}
    options=[(0,0,0),(1,0,0),(1,1,4),(1,0,4),(0,0,2),(0,1,0),(1,1,0),(0,0,0),
             (0,1,2),(1,0,3),(0,0,4),(1,1,4),(0,0,0)]
    meta=dict(cap=cap,seed=seed,source=stamp,budget=budget,cpu=cpu,threads=1,
              attempts=0,valid=0,trace=[],states=[],results=[],optimality_proven=False)
    def offer(pair,method):
        if now()>=end:
            return None
        meta['attempts']+=1
        try:
            z=joint.audit(s,*pair)
        except ValueError as e:
            meta.setdefault('rejected',str(e)[:140])
            return None
        n=len(z['loan_ids'])
        if n>cap:
            raise RuntimeError('cap violation')
        tm=now()-start
        if tm>budget:
            return None
        meta['valid']+=1
        rank=[z['finish'],z['overtime']+z['transfer'],z['people'],n,z['cost']]
        if not meta['results'] or rank<meta['results'][0]['rank']:
            meta['trace'].append([round(tm,4),method,rank])
            meta['results']=[dict(rank=rank,rows=pair[0],briefings=pair[1])]
        return rank

    for k,opt in enumerate(options):
        if now()>=end-.25:
            break
        r,st=s.reserve(seed+k,end-.2,delays=timing(*opt))
        meta['states'].append(st)
        if not r:
            continue
        best=None
        for i,(fee,strategy) in enumerate([(110,0),(15,1),(215,2),(60,0),(0,2)]):
            if now()>=end-.25:
                break
            s.fee=fee
            pair,reason=s.fill(r,(seed-113)+i+7*k,end-.18,strategy)
            if not pair:
                continue
            rank=offer(pair,'fill')
            if rank and (not best or rank<best[0]):
                best=rank,pair
        if best and now()<end-.21:
            s.polish_fee=25
            pair=s.polish(*best[1],end-.13)
            if pair:
                offer(pair,'polish')
                if now()<end-.35:
                    s.polish_fee=10
                    pair=s.polish(*pair,end-.1)
                    if pair:
                        offer(pair,'polish2')
    meta['elapsed']=round(now()-start,4)
    plans=meta.pop('results')
    if plans:
        meta.update(**plans[0])
        z=views.check_joint(d,meta,'company' if cap else 'unit')
        assert len(z['selected'])==100
        meta['status']='feasible'
    else:
        meta['status']='unknown'
    assert stamp==views.stamp(d)
    views.save(folder/f'cap-{cap:03}-{seed}.json.gz',meta)
    print(cap,seed,meta['valid'],meta.get('rank','?'),meta['elapsed'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--worker',nargs=3,type=int)
    p.add_argument('--folder',default='runs')
    p.add_argument('--seconds',type=int,default=BUDGET)
    args=p.parse_args()
    root=HOME/args.folder
    root.mkdir(parents=True,exist_ok=True)
    if args.worker:
        c,z,core=args.worker
        run(c,z,args.seconds,core,root)
    else:
        env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                 OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
        def lane(i):
            for j,seed in enumerate(SEEDS):
                for cap in CAPS[(i+j*2)%len(CORES)::len(CORES)]:
                    if (root/f'cap-{cap:03}-{seed}.json.gz').exists():
                        continue
                    subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),
                        '--folder',args.folder,'--seconds',str(args.seconds),'--worker',
                        str(cap),str(seed),str(CORES[i])],env=env,check=True)
        with ThreadPoolExecutor(len(CORES)) as pool:
            list(pool.map(lane,range(len(CORES))))
