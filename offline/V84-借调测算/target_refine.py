"""Reassign slots in the fastest feasible schedules with three personnel preferences."""
from pathlib import Path
import sys, subprocess, os
from concurrent.futures import ThreadPoolExecutor
from trial import HOME, CORES
from target import OUT,TEST
DST=HOME/'finalists'
if __name__=='__main__':
    DST.mkdir(exist_ok=True)
    if len(sys.argv)==4:
        from limited import views, joint
        import bench, counter
        name,mode,core=sys.argv[1:]
        bench.bind(int(core))
        sol=views.read(OUT/(name+'.json.gz'))
        x=counter.run(sol,mode=mode,cap=None,seed=113,passes=6,verbose=False)
        views.require(len(x['loan_ids'])<=sol['cap'],'borrowed more than permitted')
        x.update(parent=name,originalCap=sol['cap'],message='锁定工期下界的班表，复核人员配置')
        views.save(DST/(name+'-'+mode+'.json.gz'),x)
        print(name,mode,len(x['loan_ids']),x['elapsed'],flush=True)
    else:
        if not all((OUT/f'{n}.json').is_file() for n in TEST):
            raise RuntimeError('Wait for all target runs')
        env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                 OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
        trials=[(p.name.split('.')[0],mode) for p in sorted(OUT.glob('*.gz')) for mode in ('balanced','lean','labor')]
        def lane(i):
            for name,mode in trials[i::len(CORES)]:
                subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),
                                name,mode,str(CORES[i])],env=env,check=True)
        with ThreadPoolExecutor(len(CORES)) as pool:
            list(pool.map(lane,range(len(CORES))))
