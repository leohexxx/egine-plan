"""Exercise the same entry point on archived 500/1000 four-line inputs."""
from pathlib import Path
from engine86 import solve,base,HOME,v,audit
import sys,bench
def run(n,cpu):
    bench.bind(cpu)
    folder=HOME/'evidence/扩量'
    folder.mkdir(parents=True,exist_ok=True)
    d=base.sample(n)
    f=v.stamp(d)
    res=solve(d,seconds=300,seed=113)
    print(n,res['route'],res['status'],res['elapsed'],len(res['options']),flush=True)
    v.require(v.stamp(d)==f==res['source'] and res['status']=='feasible','失败')
    for r in res['options']:
        m,clock,_=audit(d,r['rows'],r['briefings'],r['cap'])
        for k in ('work','loans','peak','overtime','travel','stop','resume','people'):
            v.require(m[k]==r['m'][k],k)
    v.save(folder/f'{n}.json.gz',res)
    best=next(r for r in res['options'] if r['id']==res['choices']['fast'])
    fields=['people','loans','peak','stop','travel','overtime','finish','work']
    info=dict(size=n,source=f,route=res['route'],budget=res['budget'],cpu=cpu,
              elapsed=res['elapsed'],options=len(res['options']),first=res['first'],id=best['id'],
              **{k:best['m'][k] for k in fields})
    print(info)
    v.save(folder/f'{n}.json',info)

if __name__=='__main__':
    run(int(sys.argv[1]),int(sys.argv[2]))
