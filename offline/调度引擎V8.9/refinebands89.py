"""Eight audited staffing tiers near the new compact schedules, priced by callers."""
from time import perf_counter
import sys
from bridge89 import E,v,e,upper88 as up
import bands89 as bands

DIR=E/'细分'


def sample(n):
    d,q=bands.sample(n)
    pack=v.read(E/f'压减/{n}.json.gz')
    base=q['source']
    v.require(pack['source']==v.stamp(d) and pack['anchor']==v.stamp([base['rows'],base['briefings']]),'压减输出不匹配')
    seed=next(z for z in pack['options'] if z['id']=='I4')
    return d,base,seed,q['seed']


def sizes(start,limit,end):
    """Six tiers between I4 and the earlier U5. Add two tiers above U5."""
    v.require(0<start<=limit<=end,'人数端点越界')
    return sorted(set(bands.targets(start,limit,6)+bands.targets(limit,end,9)[1:3]))


def run(d,source,seed,prior,weights=None,progress=False):
    start=perf_counter()
    guid=v.stamp(d)
    initial=e.audit(d,source['rows'],source['briefings'],fixed=True)[0]
    cap=initial['loans']
    lower=e.audit(d,seed['rows'],seed['briefings'],cap,fixed=True)[0]
    older=e.audit(d,prior['rows'],prior['briefings'],cap,fixed=True)[0]
    for m in [lower,older]:
        v.require(all(m['resume'][k]<=limit for k,limit in initial['resume'].items()),'复机限制不符')
    count=sizes(lower['people'],older['people'],initial['people'])
    p=bands.Recovery(d,seed,cap,initial['resume'])
    fees=bands.tariff(weights or {})
    result=dict(source=guid,anchor=v.stamp([source['rows'],source['briefings']]),
                seed=v.stamp([seed['rows'],seed['briefings']]),original=initial,cap=cap,
                targets=count,weights=fees,options=[],read_only=True,status='partial')
    users=up.crew(source['rows'])
    original=up.schedule(source['rows'])
    shifted=sum(original[k]!=t for k,t in up.schedule(seed['rows']).items())
    for i,target in enumerate(count):
        if i==1:p.setup(fees)
        while p.kept.bit_count()<target and p.restore_one():pass
        if p.kept.bit_count()!=target:break
        held=p.export()
        x=bands.tune(d,held,initial,cap,fees)
        people=up.crew(x['rows'])
        v.require(len(people)==target and x['m']['levels']==initial['levels'] and
                  x['m']['work']==initial['work'],'工种或人数变化')
        x.update(id=f'R{i:02d}',target=target,shifted=shifted,added=sorted(people-users),
                 removed=sorted(users-people),seconds=round(perf_counter()-start,5))
        result['options'].append(x)
        if progress:
            m=x['m']
            print(x['id'],m['people'],m['loans'],m['travel'],m['overtime'],x['seconds'],flush=True)
    result['elapsed']=round(perf_counter()-start,5)
    if len(result['options'])==len(count):result['status']='feasible'
    v.require(guid==v.stamp(d),'试算输入变化')
    return result


def build(n):
    d,base,seed,prior=sample(n)
    r=run(d,base,seed,prior,progress=True)
    v.require(r['status']=='feasible','档位未全部生成')
    DIR.mkdir(exist_ok=True,parents=True)
    v.save(DIR/f'{n}.json.gz',r)


def verify_saved():
    total=0
    for n in [500,1000]:
        d,src,seed,prior=sample(n)
        r=v.read(DIR/f'{n}.json.gz')
        m=e.audit(d,src['rows'],src['briefings'],fixed=True)[0]
        lower=e.audit(d,seed['rows'],seed['briefings'],m['loans'],fixed=True)[0]
        older=e.audit(d,prior['rows'],prior['briefings'],m['loans'],fixed=True)[0]
        v.require(r['source']==v.stamp(d) and r['anchor']==v.stamp([src['rows'],src['briefings']])
                  and r['seed']==v.stamp([seed['rows'],seed['briefings']]) and r['original']==m,'输入不符')
        v.require(r['weights']==bands.DEFAULT and r['cap']==m['loans'] and r['status']=='feasible','配置变化')
        v.require(r['targets']==sizes(lower['people'],older['people'],m['people']),'档位预期不符')
        for j,(count,z) in enumerate(zip(r['targets'],r['options'],strict=True)):
            metrics=bands.check_plan(d,src,m,seed,z,r['cap'])
            v.require(z['id']==f'R{j:02d}' and z['target']==count==metrics['people'] and
                      z['cap']==r['cap'],'档号及上限不符')
            total+=1
    return total


if __name__=='__main__':
    if '--verify' not in sys.argv:
        for size in [500,1000]:build(size)
    print('PASS',verify_saved())
