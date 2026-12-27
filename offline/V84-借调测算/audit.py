"""Recompute all witness metrics on archived J100K data. No optimizer totals are trusted."""
from collections import Counter,defaultdict
from functools import lru_cache
from pathlib import Path
import csv,json
from limited import views as v, joint, V84, HERE
from trial import CAPS, SEEDS, BUDGET
from refine import starts

OUT=HERE/'结果'
D=v.load()
SIGN=v.stamp(D)
ORG={w['id']:w['company'] for w in D['workers']}
ORD={o['id']:o for p in D['plans'] for o in p['orders']}
PLANS=[p['plan'] for p in D['plans']]
MODEL=joint.Schedule(D,'company',[])
def csvout(name,headers,rows):
    OUT.mkdir(exist_ok=True)
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(headers.split())
        w.writerows(rows)


def critical():
    """Independent precedence-only lower bound in minutes (drop all resource limits)."""
    seq=[]
    for p in D['plans']:
        ends=defaultdict(list)
        steps={}
        for o in p['orders']:
            for s in o['steps']:
                k=(o['id'],s['id'])
                ends[o['id'],s['end']].append(k)
                steps[k]=s
        @lru_cache(None)
        def ready(k):
            s=steps[k]
            o=ORD[k[0]]
            deps=ends[k[0],s['start']][:]
            for link in o.get('requires',[]):
                if link['at']==s['start']:
                    a=ends[link['order'],link['node']]
                    v.require(a,'前序不存在')
                    deps.extend(a)
            base=o.get('briefing',0)
            t,route=max([(p['delivery']+base,'交付'+str(p['delivery'])+(' + 交底'+str(base) if base else ''))]+
                        [ready(a) for a in deps])
            return t+s['minutes'],route+' + '+k[0]+'/'+k[1]+str(s['minutes'])
        t,route=max(ready(k) for k in steps)
        seq.append([p['unit'],p['begin'],t+p['restart'],p['begin']+t+p['restart'],route+' + 试车'+str(p['restart'])])
    return seq


def locked(x):
    return sorted((r['worker'],r['order'],r['begin'],r['finish']) for r in x)


def times(r):
    return (sorted((x['order'],x['step'],x['begin'],x['finish']) for x in r['rows']),
            sorted((x['plan'],x['team'],x['begin'],x['finish']) for x in r['briefings']))


def concurrent(a):
    return max([len({e['worker'] for e in a if e['begin']<=t<e['finish']}) for t in {r['begin'] for r in a}] or [0])


def entry(path,cap):
    r=v.read(path)
    v.require(r['source']==SIGN,'输入有变')
    c=v.fixture(D)
    key='unit' if cap==0 else 'company'
    x=v.compute(c,v.convert(D,r,key),key)
    m=x['metrics']
    full=joint.audit(MODEL,r['rows'],r['briefings'])
    v.require(x['executable'] and len(r['rows'])==500 and len(full['selected'])==100
              and not x['gaps'] and not x['conflicts'] and m['work']==23640,'整表未通过')
    v.require(locked([e for e in x['events'] if e['locked']])==locked(D['events']),'日修有变')
    jobs=[e for e in x['events'] if e['kind']=='work' and e['plan']]
    a=[e for e in jobs if ORG[e['worker']]!=ORD[e['order']]['company']]
    ids={e['worker'] for e in a}
    v.require(sorted(ids)==full['loan_ids']==m['borrowed'],'跨单位去重不符')
    v.require((cap is None or len(ids)<=cap) and m['peak']==concurrent(jobs),'超过上限或峰值不符')
    v.require(len({e['worker'] for e in jobs})==m['people']==full['people'],'去重不符')
    v.require(full['transfer']==m['travel'] and full['overtime']-3000==m['overtime']
              and full['finish']==m['stop'],'指标不符')
    return r,x,a


def collect():
    import base64,gzip
    blob={}
    def add(key,x):
        raw=json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()
        blob[key]=base64.b64encode(gzip.compress(raw,compresslevel=3,mtime=0)).decode()
    base=v.fixture(D)
    original=v.read(V84/'evidence/isolated.json.gz')
    add('isolated',v.compute(base,v.convert(D,original,'isolated'),'isolated'))
    add('fixture',base)
    lower=critical()
    v.require([a[2] for a in lower]==[360,330,420,330],'下界变动')
    csvout('工序路径下界.csv','机组 开始分钟 最短台分下界 最早复机分钟 构成下界的路径及分钟',lower)
    out={}
    def register(p,id,kind,cap=None,parent=None):
        r,x,a=entry(p,cap)
        if parent:
            v.require(times(r)==times(v.read(HERE/out[parent]['file'])),'重配改变时刻')
        add(id,x)
        m=x['metrics']
        finishes=[x['byPlan'][k]['finish'] for k in PLANS]
        v.require(all(f>=row[3] for f,row in zip(finishes,lower)),'复机时间超界')
        rec=dict(id=id,kind=kind,file=p.relative_to(HERE).as_posix() if p.is_relative_to(HERE)
                 else '../调度引擎V8.4/evidence/'+p.name,cap=cap,parent=parent,
                 seed=r.get('seed'),seconds=r.get('elapsed'),times=finishes,
                 loanPeak=concurrent(a),loanMinutes=sum(e['finish']-e['begin'] for e in a),segments=len(a),
                 **{k:m[k] for k in ('people','peak','cross','loans','travel','overtime','stop','finish','work','brief')})
        if kind=='独立试算':
            v.require(r['valid'] and r['budget']==BUDGET and cap==r['cap'] and r['threads']==1
                      and r['trace'][-1][0]<=BUDGET and r['rank'][:4]==[m['stop'],m['travel']+m['overtime']+3000,
                      m['people'],m['loans']],'原始试验记录不符')
            rec.update(first=r['trace'][0][0],last=r['trace'][-1][0],valid=r['valid'],cpu=r['cpu'])
        out[id]=rec
    for key,limit in [('unit',0),('local',2),('company',None),('fixed',None)]:
        register(V84/'evidence'/(key+'.json.gz'),key,'V8.4 归档',limit)
    for n in CAPS:
        for seed in SEEDS:
            name=f'cap-{n:03}-{seed}'
            register(HERE/'runs'/(name+'.json.gz'),name,'独立试算',n)
    for k in ('lean','balanced','labor'):
        register(HERE/'counter'/(k+'.json.gz'),k,'原公司时刻换人',None,'company')
    for folder,prefix,label in [('reroster','R','限额内重配'),('compressed','C','固定时刻压减借调')]:
        for p in sorted((HERE/folder).glob('*.json.gz')):
            r=v.read(p)
            name=r['parent']
            cap=r.get('cap') if folder=='reroster' else r['originalCap']
            register(p,prefix+name,label,cap,name)
    from target import TEST
    from press import LIMITS
    v.require(len(out)==57+4+3+22+len(LIMITS),'基础试验数量不全')
    results=[]
    for n in TEST:
        info=v.read(HERE/'target'/f'{n}.json')
        f=HERE/'target'/f'target-{n:03}.json.gz'
        v.require((info['status']=='feasible')==f.exists(),'下界试算状态不符')
        results.append([n,info['tried'],info['valid'],info['elapsed'],info['status']])
        if f.exists():
            key=f'target-{n:03}'
            register(f,key,'限定工期补测',n)
            v.require(out[key]['stop']==1440,'超出目标')
            for mode in ('balanced','labor','lean'):
                trial=key+'-'+mode
                register(HERE/'finalists'/(trial+'.json.gz'),trial,'限定工期后换人',n,key)
    csvout('锁定理论工期补测.csv','借调上限 试排数 合格数 总秒 状态',results)
    v.save(HERE/'outputs'/'blob.json',blob)
    return out


def tm(n):
    return f'{n//60:02}:{n%60:02}'


def report(out):
    def line(x):
        return [x['id'],x['kind'],x['cap'],x['loans'],x['loanPeak'],x['segments'],x['loanMinutes']/60,
                x['people'],x['peak'],x['stop']/60,tm(x['finish']),x['travel']/60,x['overtime']/60,
                *map(tm,x['times']),x['cross'],x['work']/60,x['seed'],x['seconds'],x.get('last'),x.get('valid'),x.get('cpu'),x['file']]
    hd='编号 来源 试验上限 实借去重 借调施工峰值 外借派工段 外借施工人时 施工去重 施工峰值 累计台时 最晚复机 转场人时 加班人时 酸轧 镀锌 精轧 卷取 跨机组 施工人时 种子 实测耗时秒 末次入选秒 合格次数 逻辑核 复核文件'
    csvout('全部候选及复核索引.csv',hd,[line(x) for x in out.values()])
    csvout('同口径57次独立测算.csv',hd,[line(x) for x in out.values() if x['kind']=='独立试算'])
    chosen=[]
    for cap in CAPS:
        src=starts(cap)[0]
        if 'R'+src in out:
            chosen.append(out['R'+src])
    csvout('各档独立试算后重配.csv',hd,[line(x) for x in chosen])
    def best(n):
        return min((x for x in out.values() if x['loans']<=n),
                   key=lambda x:(x['stop'],x['finish'],x['loans'],x['overtime']+x['travel'],x['people']))
    curve=[]
    for n in sorted({x['loans'] for x in out.values()}):
        b=best(n)
        if not curve or b['id']!=curve[-1]['id']:
            curve.append(b)
    # Use the same illustrative balanced roster as the dashboard for tied minimums.
    shown=out['target-018-balanced']
    keys=('loans','finish','stop')
    require_same=tuple(shown[k] for k in keys)==tuple(curve[-1][k] for k in keys)
    v.require(require_same,'请重选推荐方案，工期或实借人数已变化')
    curve[-1]=shown
    csvout('工期与借调人数.csv',hd,[line(x) for x in curve])
    csvout('原公司时刻锁定对照.csv',hd,[line(out[k]) for k in ('company','balanced','lean','labor')])
    v.save(OUT/'summary.json',dict(cases=list(out.values()),curve=[c['id'] for c in curve],
         tiers=[c['id'] for c in chosen],source=SIGN))
    for x in curve:
        print(*line(x)[:17])
    print('verified',len(out),'tiers',len(chosen))


if __name__=='__main__':
    report(collect())
