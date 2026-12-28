"""Recreate cost-sensitive dispatch variants from verified seeds."""
from bridge89 import E,OLD,v,e,upper88
from local89 import run
from prices89 import PROFILES,DEFAULT,rates,score,yuan

SEEDS={
    '标准':('L','V88限额','示例基准',3),
    '紧凑':('D','I','示例基准',4),
    '低投入价':('A','I','人手相对充足',3),
    '折中':('M','I','中档',3),
    '细分首选':('P','R0','示例基准',4),
    '细分次选':('Q','R1','示例基准',4),
    '细分第三':('T','R2','示例基准',4),
    '原时刻':('F','V88双限','示例基准',2),
}
def recipe(n,label):
    prefix,src,profile,rounds=SEEDS[label]
    if src.startswith('R'):
        pool=v.read(E/f'细分/{n}.json.gz')['options']
        seed=sorted(pool,key=lambda x:(score(x['m'],rates(DEFAULT)),x['id']))[int(src[1])]
    elif src=='I':
        seed=v.read(E/f'压减/{n}.json.gz')['options'][-1]
    else:
        where='保限' if src=='V88限额' else '双限'
        seed=v.read(OLD/f'evidence/上界/{n}-{where}.json.gz')['options'][-1]
    price=dict(DEFAULT,person=80) if profile=='中档' else PROFILES[profile]
    return seed,price,rounds


def make(n,label):
    d,w=upper88.read(n)
    seed,price,rounds=recipe(n,label)
    r=run(d,w,seed,price,rounds=rounds,flex=label!='原时刻')
    v.save(E/f'寻优/{n}-{label}.json.gz',r)
    print(n,label,yuan(r['initial']),[(x['id'],x['m']['people'],x['m']['loans'],yuan(x['cost'])) for x in r['options']],flush=True)


if __name__=='__main__':
    import sys
    for label in sys.argv[1:] or SEEDS:
        for n in (500,1000):make(n,label)
