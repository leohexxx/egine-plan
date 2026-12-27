"""Rebuild window trials and the offline explorer from audited worker timelines."""
import csv,json,tempfile
from pathlib import Path
from bridge87 import HOME,v,engine86
import windows87,curves87,links87
from samples86 import case,order,step,worker

E=HOME/'evidence'
W=E/'移窗'


def write(path,head,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(head)
        w.writerows(rows)


def rule_story():
    dst=E/'搭接'
    dst.mkdir(exist_ok=True)
    raw=case([order('A',[step('拆卸',60)]),order('B',[step('检测',60)])],
             [worker('W1',[[420,1320]]),worker('W2',[[420,1320]])],window=240)
    req=dict(plan='P1',links=[dict(order='A',target='B',node=2,at=1)])
    roles=dict(source='本地示例',inspectors=['点检甲'],releasers=['组长乙'])
    with tempfile.TemporaryDirectory() as temp:
        c=links87.Catalog(Path(temp)/'demo.sqlite',roles)
        trial=links87.run(raw,req,catalog=c)
        assert trial['complete'] and c.apply(raw,'P1')==(0,raw)
        v.save(dst/'临时搭接.json',dict(case=raw,request=req))
        args=dict(plan='P1',author='点检甲',reason='拆卸结束再检测',source='标准-A',target='标准-B',node=2,at=1)
        for action in ['add','remove']:
            t=c.propose(raw,action=action,**args)
            c.decide(raw,'P1',t,'组长乙',True)
            version,sample=c.apply(raw,'P1')
            a=engine86.solve(sample,mode='shift')['options'][0]
            assert a['m']['stop']==(120 if version==1 else 60)
            v.save(dst/f'修订{version}.json',dict(case=sample,request=dict(action=action,**args),result=a))
        assert c.apply(raw,'P1')==(2,raw)
        v.save(dst/'历史.json',dict(roles=roles,history=c.trail(raw,'P1'),temp=trial))


def export():
    pack=v.read(W/'输入.json')
    r=v.read(W/'联合排程.json')
    assert r['source']==v.stamp(pack['case'])
    series=[]
    details=[]
    types=set()
    for x in r['options']:
        d=windows87.changed(pack['case'],x['changes'])
        m,c,_=engine86.audit(d,x['rows'],x['briefings'],x['cap'],fixed=x['fixed'])
        assert m==x['m'] and m['wait']==150
        y=curves87.profile(c,len(d['workers']))
        x.update(chart=y,agenda=c['events'])
        types.update(y['tradePeak'])
        for a in y['periods']:series.append((x['id'],a))
        for z in c['events']:
            details.append([x['id']]+[z.get(k,'') for k in ['worker','unit','order','step','trade','kind','begin','finish','minutes','overtime_minutes']])
        v.save(W/(x['id']+'.json'),dict(case=d,request=dict(roster={k:x[k] for k in ('rows','briefings','cap')},fixed=x['fixed'])))
    write(W/'班表明细.csv',['方案','工号','机组','委托','工序','工种','动作','起分','止分','时长','加班'],details)
    write(W/'逐时人数.csv',['方案','起分','止分','施工','交底','转场','占用','待命','合计','另有占用',*sorted(types)],
          [[pid]+[a[k] for k in ['begin','finish','work','brief','transfer','occupied','wait','onsite','busy']]+
           [a['trades'].get(t,0) for t in sorted(types)] for pid,a in series])
    live=v.read(E/'动态/双机组抢修.json')
    with (E/'记忆/冷热实测.csv').open(encoding='utf-8-sig') as f:data=list(csv.DictReader(f))
    def avg(rows,state,field):return round(sum(float(x[field]) for x in rows if x['调用']==state)/2,3)
    mem=[]
    for name in dict.fromkeys(x['场景'] for x in data):
        rows=[x for x in data if x['场景']==name]
        assert len(rows)==4 and len({x['派工指纹'] for x in rows})==1
        mem.append([name,rows[0]['人数']]+[avg(rows,state,f) for f in ['首解秒','含复核读写总秒'] for state in ['冷','热']])
    payload=dict(run=r,live=live,mem=mem)
    text=(HOME/'board87.tpl').read_text(encoding='utf8').replace('@@DATA@@',json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c'))
    (HOME/'V8.7联合调度.html').write_text(text,encoding='utf8')


if __name__=='__main__':
    windows87.build()
    rule_story()
    export()
