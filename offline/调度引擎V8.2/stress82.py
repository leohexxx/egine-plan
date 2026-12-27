"""Read-only execution on frozen V8.1 primary, balanced and replay inputs."""
from pathlib import Path
from time import perf_counter
import json,tracemalloc,gc
import base82,bench,adaptive,efficiency82,day81,release82,utilization82,export82
from base82 import HOME,V7,V8,V81
from bench import save,read
from export82 import table
from hybrid import fingerprint
from check import require

E=HOME/'evidence'


def evaluation(v,c):
    d=day81.hours_case(c)
    if v=='v81':r=read(V81/'runs/day'/(c+'-v81.json.gz'))
    else:
        item=read(V8/'trials/hours'/(c+'V8.json.gz'))
        x=item['checks']['300']
        require(item['input']==fingerprint(d),'input')
        q=adaptive.score(adaptive.context(d),x['rows'],[])
        require(q['rank']==x['rank'],'score')
        r=dict(primary=q,scope='company',input=item['input'],status='feasible',business_verified=True,
               verified=True,objective='time',history='V8 frozen')
    return d,r


def batch():
    clocks=[]
    for g in read(V81/'evidence/metrics.json')['groups']:
        c,s=g['case'],g['seed']
        d=bench.dataset(c)
        for tag in ('cold','repeat'):
            r=read(V81/'runs/v81'/tag/c/(str(s)+'.json.gz'))
            baseline=fingerprint([d,r])
            t=perf_counter()
            report=efficiency82.analyze(d,r,assignment={'source':'synthetic'})
            elapsed=perf_counter()-t
            require(fingerprint([d,r])==baseline and not report['production_writes'],(tag,c,s))
            if c=='T02':
                require(report['status']=='review' and not report['choices'],c)
            else:
                require(set(report['choices'])=={'primary','balanced'},c)
                for k,x in report['choices'].items():
                    require(x['status']=='ok' and x['utilization']['difference']==0,(c,s,tag,k,x.get('reason'),x.get('utilization',{}).get('errors',[])[:2]))
                    v=x['bounds']['selected']
                    require(v['combined']<=r[k]['finish']==v['actual'],(c,k,'bound'))
            clocks.append(dict(case=c,seed=s,tag=tag,input=r['input'],before_after=baseline,status=report['status'],
              verified=len(report['choices']),seconds=elapsed))
        print('checked',c,s,flush=True)
    save(E/'回放复核.json',clocks)
    return clocks


def profile(c,measuring):
    d,r=evaluation('v81',c) if c.startswith('T') else (bench.dataset(c),read(V81/'runs/v81/cold'/c/'113.json.gz'))
    gc.collect()
    if measuring:tracemalloc.start()
    start=perf_counter()
    result=efficiency82.analyze(d,r,assignment={'source':'synthetic'})
    delta=perf_counter()-start
    if measuring:
        peak=tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    else:peak=None
    require(result['status']=='ok',c)
    return peak if measuring else delta


def profiles():
    log=[]
    for c in ('T03','T04','S1000','J500','J1000'):
        elapsed=profile(c,False)
        memory=profile(c,True)
        print(c,round(elapsed,3),round(memory/2**20,3),flush=True)
        log.append(dict(case=c,seconds=elapsed,python_peak_bytes=memory))
    save(E/'诊断开销.json',log)
    return log


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--core',type=int,default=bench.CORE)
    args=parser.parse_args()
    E=args.out.resolve()
    if E.exists() or any(E.is_relative_to(d) for d in (V7,V8,V81,HOME.parent/'baseline',HOME/'evidence')):
        parser.error('请使用新的输出目录')
    bench.CORE=args.core
    bench.prepare()
    batch()
    profiles()
