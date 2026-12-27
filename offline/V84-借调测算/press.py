"""Separate experiment: reduce the number borrowed, holding the tested times constant."""
import os,sys,subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from refine import starts
from trial import HOME, CORES

OUT=HOME/'compressed'
LIMITS=[2,5,8,10,12,16,20,24,32,48,64,80,104,180]

if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    if len(sys.argv)==3:
        from limited import views, joint, Capped
        import bench, counter
        cap,cpu=map(int,sys.argv[1:])
        bench.bind(cpu)
        name,sol=starts(cap)
        x=counter.run(sol,mode='balanced',cap=None,seed=113,passes=5,verbose=False)
        views.require(len(x['loan_ids'])<=cap,'borrowed more than the original')
        x.update(parent=name,originalCap=cap,message='档位最短工期班表固定时刻后，仅换人减少借调')
        views.save(OUT/(name+'.json.gz'),x)
        print(name,sol['rank'][0],len(x['loan_ids']),x['elapsed'],flush=True)
    else:
        env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                 OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
        def lane(i):
            for cap in LIMITS[i::len(CORES)]:
                subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),
                                str(cap),str(CORES[i])],env=env,check=True)
        with ThreadPoolExecutor(len(CORES)) as pool:
            list(pool.map(lane,range(len(CORES))))
