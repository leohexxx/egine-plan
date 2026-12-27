"""Compose the static results and embedded, on-demand V8.5 Gantt comparisons."""
import os,sys,gzip,base64,json,subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HOME=Path(__file__).resolve().parent
CACHE=HOME/'outputs'
EV=HOME/'evidence'
DOC=HOME/'V8.5借调调度.html'
SIZES=(100,500,1000)


def tiny(x):
    return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def pack(x):
    return base64.b64encode(gzip.compress(tiny(x).encode(),compresslevel=3,mtime=0)).decode()


def prep(n):
    from engine85 import sample, v, audit
    from allocator85 import OLD
    from history85 import reviewed
    import bench
    bench.bind({100:8,500:10,1000:6}[n])
    data=sample(n)
    file=EV/'V85'/f'{n}-company.json.gz'
    batch=v.read(file)
    v.require(v.stamp(data)==batch['source'] and batch['status']=='feasible','样例签名或状态无效')
    fixture=v.fixture(data)
    fixture['description']=f'{n} 单，固定窗口，所有工号按公司去重'
    fixture['title']=f'{n} 单 · 四机组'
    info={k:val for k,val in batch.items() if k!='options'}
    manifest={}
    info['options']=[]
    def append(r):
        key=r['id']
        x=v.compute(fixture,v.convert(data,r,'company'),'company')
        m=x['metrics']
        for name in ('stop','finish','people','peak','loans','work','overtime','travel','brief','borrowed'):
            v.require(m[name]==r['m'][name],f'甘特图指标 {key} {name} 失配')
        v.require(x['executable'],'甘特班表未通过')
        info['options'].append({k:val for k,val in r.items() if k not in ('rows','briefings')})
        for k in ('conflicts','gaps','incident'):
            x[k]=[]
        manifest[key]=pack(x)
    for r in batch['options']:
        append(r)
    for r in reviewed(data):
        append(r)
    for key,group in [('U','unit'),('B','company')]:
        if n==100:
            source=OLD/'evidence'/(group+'.json.gz')
            name='V8.4 原班表'
        else:
            name='V8.4 压力入口复跑'
            source=EV/'baseline'/f'{n}-{group}.json.gz'
            if not source.exists():
                source=EV/'baseline'/f'{n}-{group}-repair.json.gz'
                name='V8.4 补充保护试排'
        sol=v.read(source)
        append(dict(id=key,m=audit(data,sol,0 if key=='U' else None),phase=name,cap=None,rows=sol['rows'],briefings=sol['briefings']))
    info['fixture']=pack(fixture)
    info['blob']=manifest
    CACHE.mkdir(exist_ok=True)
    (CACHE/f'{n}.json').write_text(tiny(info),encoding='utf8')
    print('已核对页面',n,len(manifest),'套',flush=True)


def frame():
    from allocator85 import OLD
    import build84
    s=build84.render('PAYLOAD')
    def cut(first,end,replace=''):
        nonlocal s
        a=s.index(first)
        b=s.index(end,a)
        s=s[:a]+replace+s[b:]
    cut("${C.id==='four'?btn('support'",chr(96)+';')
    cut('}</div>${C.id===\'four\'?'+chr(96)+'<h3>比较范围','<h3>查看差异','}</div>')
    cut('function help(){','function demo(){',"""function help(){
 panel('如何比较','V8.5 · 已复核班表','<p>在机组总览点工期条可看标准项目、委托单与各工序，点工号可看全日任务与转场。借调按施工人员所属单位与委托单承接单位是否一致判断，跨机组另计。</p><p>定修加班扣除锁定日修。可在上方切换两案，调整明细和对比表支持导出。返回主页面可更换范围或重新测算。</p>')
}
""")
    cut("${btn('conflicts','初排冲突","</div>","")
    for t in ["${btn('conflicts','独立初排冲突') }","conflict:'初排冲突',","['problem','初排冲突'],","['problem','涉及初排冲突'],"]:
        s=s.replace(t,'')
    s=s.replace('C.variants.isolated','C.variants[base]').replace("base='unit';next='company';initIndex()","base=db.left;next=db.right;initIndex()")
    s=s.replace('同批 100 单','同批 ${C.orders.length} 单').replace('V8.4','V8.5')
    s=s.replace('多机组联合排程','调度方案对比')
    return base64.b64encode(s.encode()).decode()


def publish():
    body=(HOME/'workspace.tpl').read_text(encoding='utf8')
    db='{'+','.join('"'+str(n)+'":'+(CACHE/f'{n}.json').read_text(encoding='utf8') for n in SIZES)+'}'
    body=body.replace('@@DB@@',db.replace('<','\\u003c')).replace('@@FRAME@@',frame())
    DOC.write_text(body,encoding='utf8',newline='\n')
    print(DOC, DOC.stat().st_size)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1].isnumeric():
        prep(int(sys.argv[1]))
    else:
        if '--render' not in sys.argv:
            def lane(n):
                subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),str(n)],check=True)
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(lane,SIZES))
        if '--data' not in sys.argv:
            publish()
