"""Rebuild an auditable catalog from archived assignments. Never use stored costs as evidence."""
from bridge89 import E,OLD,v,upper88
from generate89 import SEEDS,recipe
from prices89 import require,verified,score,rates,yuan,compare,DEFAULT,SCOPES

DEST=E/'经济'
def schedules(n,d,source):
    digest=v.stamp(d)
    def load(path):
        s=v.read(path)
        require(s['source']==digest,'数据源不匹配 '+str(path))
        return s
    for scope,prefix in zip(SCOPES,'VHO'):
        for x in load(OLD/f'evidence/上界/{n}-{scope}.json.gz')['options']:
            yield prefix+x['id'],'V8.8 '+scope,x
    for group in ('压减','分档','细分'):
        for x in load(E/f'{group}/{n}.json.gz')['options']:
            yield x['id'],group,x
    for label,(prefix,*_) in SEEDS.items():
        seed,price,steps=recipe(n,label)
        s=load(E/f'寻优/{n}-{label}.json.gz')
        p=rates(price)
        cost=score(seed['m'],p)
        require(s['prices']==price and s['start']==v.stamp([seed['rows'],seed['briefings']])
                and s['initial']==cost and s['settings']==dict(width=5,cap=source['m']['loans'],rounds=steps,
                flex=label!='原时刻') and len(s['options'])<=steps,'参数或初始方案不同')
        for i,x in enumerate(s['options'],1):
            require(x['id']=='L'+str(i) and x['cost']==score(x['m'],p)<cost,'费用未下降')
            cost=x['cost']
            yield prefix+str(i),'寻优 '+label,x
        require(cost==s['final'],'最终费用不符')


def build(n):
    d,source=upper88.read(n)
    candidates=list(schedules(n,d,source))
    all_rows=verified(d,source,candidates)
    rows=[];unique={};aliases={}
    for r in all_rows:
        require(r['removed']-r['added']==all_rows[0]['m']['people']-r['m']['people'],'净减少不一致')
        key=r['fingerprint']
        if key in unique:
            aliases[r['id']]=unique[key]
        else:
            unique[key]=r['id'];rows.append(r)
    cert=v.read(E/f'下界/{n}-S27.json')
    require(cert['source']==v.stamp(d) and cert['cap']==rows[0]['m']['loans'],'下界适用范围有误')
    limit=rows[0]['m']['loans']
    upper=min(r['m']['people'] for r in rows if r['m']['loans']<=limit)
    old=min(r['m']['people'] for r in all_rows if r['group']=='V8.8 保限')
    require(cert['lower']<=upper<=old,'上下界异常')
    return dict(n=n,source=v.stamp(d),checked=len(all_rows),aliases=aliases,rows=rows,
                limits=dict(cap=limit,lower=cert['lower'],upper=upper,oldLower=cert['previous'],oldUpper=old))


def path(n):return DEST/f'{n}-核验.json'
def show(data):
    print(data['n'],data['checked'],data['aliases'],data['limits'],flush=True)
    for scope in SCOPES:
        c=compare(data['rows'],DEFAULT,scope)
        print(scope,[(x['id'],x['people'],yuan(x['cost']),yuan(x['delta'])) for x in c['results'][:4]],flush=True)

if __name__=='__main__':
    import sys
    for n in list(map(int,sys.argv[1:])) or [500,1000]:
        data=build(n)
        v.save(path(n),data)
        show(data)
