"""Re-score each archived schedule independently of the search, with the unchanged R4 verifier."""
from collections import Counter
import v81base
from v81base import HOME,V8
import check,hybrid,race,bench
from contest import entries,protocol,material,file,history_path,ORIGINAL,RUNS,read,sha,require,digest,PARENTS,LABELS


def archive(v,r,d):
    tag,c,s=r['tag'],r['case'],r['seed']
    path=history_path(v,tag,c,s)
    if not path:
        require(not r['history_sha'] and r['history']=='cold',('no leakage',c,s))
    else:
        require(sha(path)==r['history_sha'],('history sha',c,s))
        rec=hybrid.import_v7(material(PARENTS[c]),read(path)) if tag=='legacy' else read(path)
        parent,state=hybrid.read_memory(rec,d,'company')
        require(parent and state==('same' if tag=='repeat' else 'changed'),('memory state',c,s))
        if tag=='repeat':
            cold=read(file(v,'cold',c,s))
            require(cold['end']<=r['start'] and r['history']=='replayed',('chronology',c,s))
            for choice in ('primary','balanced'):
                for k in ('rows','briefings','rank'):
                    require(r[choice][k]==cold[choice][k],('replay',v,c,s,choice,k))
        else:
            require(r['history']=='changed',('changed',v,c,s))
            if tag=='change':require(read(race.file('cold',PARENTS[c],s))['end']<=r['start'],'parent time')
    if tag=='cold' and r['verified']:
        item,state=hybrid.read_memory(file(v,'archive',c,s),d,'company')
        require(state=='same' and item['raw']==r['input'],('memory',v,c,s))
        for k in ('rows','briefings','rank'):
            require(item[k]==r['primary'][k],('saved',v,c,s,k))


def one(v,k,c,s,t,r,d,sig,totals):
    label=(v,k,c,s)
    require(r['version']==v and r['tag']==k and not r.get('solver_error'),label)
    require(r['objective']=='time' and r['scope']=='company' and not r['automatic_release'],label)
    check.timing(r,c,s,t,sig)
    require(r['model_input']==hybrid.fingerprint(d),('model',label))
    archive(v,r,d)
    totals[k]+=1
    if not r['verified']:
        require(not r['business_verified'] and not r.get('primary'),('unknown',label))
        totals['unknown']+=1
        return
    for key,event in (('first',r['trace'][0]),('primary',r['trace'][-1]),('balanced',r['balanced'])):
        a=check.check_plan(d,r[key],event,(key,label))
        require(a['hours_checked']==r['business_verified'],('hours',label))
        totals['plans']+=1
    require(r['first_at']==r['trace'][0]['at'] and r['best_at']==r['trace'][-1]['at'],('clock',label))
    a,b=r['primary']['rank'],r['balanced']['rank']
    require(a<=b and a[:2]==b[:2] and b[2]<=a[2]+r['tolerance'] and b[3]<=a[3],('tolerance',label))
    require(r['balanced']['at']+r['read_seconds']<=t,('deadline',label))
    totals['full_hours' if r['business_verified'] else 'model_only']+=1


def series(v,clocks,partial=False):
    spec=read(RUNS/v/'protocol.json')
    require(protocol(v)==spec,'protocol '+v)
    totals=Counter()
    last=None
    for k,c,s,t in entries():
        p=file(v,k,c,s)
        if partial and not p.exists():break
        r=read(p)
        if c!=last:
            d=hybrid.context(material(c))
            last=c
        one(v,k,c,s,t,r,d,spec['inputs'][c],totals)
        clocks.append((r['start'],r['end'],v,k,c,s))
    if not partial:
        require(sum(totals.get(k,0) for k in ('hold','cold','controls','repeat','change','legacy'))==110,v)
        require(len(list((RUNS/v).glob('*/*/*.json.gz')))==140,v)
    print(v,dict(totals),flush=True)
    return dict(totals)


def reference(clocks):
    folder=RUNS/'reference'
    before=read(V8/'trials/reference/protocol.json')
    spec=read(folder/'protocol.json')
    require(dict(before,runner=sha(HOME/'reference81.py'))==spec,'reference protocol')
    require(spec['environment']==ORIGINAL['env'] and spec['source']==ORIGINAL['engine'],'machine or R4')
    require(len(list(folder.glob('*/*.json.gz')))==len(spec['tasks'])==69,'reference count')
    totals=Counter()
    last=None
    for c,m,s,t in spec['tasks']:
        if c!=last:
            d=hybrid.context(material(c))
            last=c
        p=bench.path_for(folder,c,m,s)
        r=read(p)
        check.timing(r,c,s,t,ORIGINAL['inputs'][c])
        require(r['method']==m,p)
        require(all(sha(race.OLD/(k+'.py'))==val for k,val in r['code'].items()),p)
        clocks.append((r['start'],r['end'],'reference',m,c,s))
        totals['runs']+=1
        if not r['trace']:
            require(r['best'] is None and r['first'] is None,p)
            totals['unknown']+=1
            continue
        for key,n in (('first',0),('best',-1)):
            check.check_plan(d,r[key],r['trace'][n],(m,c,s,key))
            totals['plans']+=1
    print('reference',dict(totals),flush=True)
    return dict(totals)


def days(clocks):
    import day81
    spec=read(RUNS/'day/protocol.json')
    require(spec==dict(runner=sha(HOME/'day81.py'),trials={v:sha(RUNS/v/'protocol.json') for v in LABELS},
            tasks=[list(t) for t in day81.tasks()],seed=113,checkpoints=[60,300]),'day protocol')
    n=Counter()
    for c,v in day81.tasks():
        d=day81.hours_case(c)
        r=read(RUNS/'day'/(c+'-'+v+'.json.gz'))
        check.timing(r,c,113,300,digest(d))
        require(r['version']==v and r['business_verified'] and not r.get('solver_error'),c)
        clocks.append((r['start'],r['end'],v,'day',c,113))
        n['runs']+=1
        for t in spec['checkpoints']:
            e=next((e for e in reversed(r['trace']) if e['at']<=t),None)
            z=r['observed'].get(str(t))
            if not e:
                require(not z,c)
                n['unknown']+=1
                continue
            require(z['event']==e,(c,t,'checkpoint'))
            out=check.check_plan(hybrid.context(d),z,e,(c,v,t))
            require(out['hours_checked'],c)
            n['checkpoints']+=1
    print('day',dict(n),flush=True)
    return dict(n)


def setbacks():
    """Recheck the two matched losses independently from the report text."""
    def plans(c):
        return [read(file(v,'cold',c,113))['primary'] for v in LABELS]
    a,b=plans('J100')
    gap={k:b['costs'][k]-v for k,v in a['costs'].items() if v!=b['costs'][k]}
    require(gap=={'overtime':15,'balance':30} and b['rank'][-1]-a['rank'][-1]==45,'J100 costs')
    a,b=plans('F500')
    require(set(a['selected'])-set(b['selected'])=={'高炉-19'} and
            not set(b['selected'])-set(a['selected']),'F500 jobs')
    extra=[r for r in a['rows'] if r['order']=='高炉-19']
    require(len(extra)==5,'F500 steps')
    try:
        hybrid.score(hybrid.context(material('F500')),b['rows']+extra,b['briefings'])
    except ValueError as exc:
        msg=str(exc)
        require('F031' in msg and 'F272' in msg and 'OVERLAP' in msg,'direct insertion')
    else:
        raise ValueError("unexpected feasible insertion")
    return dict(J100=gap,F500='高炉-19',conflicts=['F031','F272'])


def main():
    for k,y in race.snapshots().items():require(ORIGINAL[k]==y,k)
    clocks=[]
    total={v:series(v,clocks) for v in LABELS}
    total.update(reference=reference(clocks),day=days(clocks),setbacks=setbacks())
    clocks.sort()
    require(len(clocks)==293,'runs')
    for x,y in zip(clocks,clocks[1:]):require(x[1]<=y[0],('parallel',x,y))
    print('PASS',len(clocks),'runs, no concurrent trials')
    return total


if __name__=='__main__':main()
