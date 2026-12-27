"""Check the release from disk or replay V8.2 tests. No writes by default."""
from pathlib import Path
from time import perf_counter
from collections import Counter
import argparse,csv,json,unittest,hashlib,sys
import base82,bench,stress82,bounds82,scenarios82,utilization82,examples82,export82
from base82 import HOME,V7,V8,V81
from bench import read,save
from check import require
from hybrid import fingerprint

E=HOME/'evidence'
INDEX=HOME/'交付清单.sha256'
SCENES={
'1A':'总工作量与整日班表|200 项合计 400 工日，20 人至少 20 天，有完整班表',
'1B':'关键链与工种容量|人力 20 天，前置链 24 天，焊工 28 天。28 天是下界',
'1C':'互斥与净施工窗|450 分钟超出 420 分钟，至少缺 30 分钟，交付试车不重复扣',
'2A':'两案名册不变|90 / 720 = 12.50%，90 / 600 = 15.00%，两案派工去重分别 2 和 1',
'2B':'双证跨月|两月为 30 / 30、30 / 90，合计 60 / 120 = 50.00%',
'2C':'重叠不可用|300 扣去并集 180，净 120。净名单不再扣，零分母待核',
'3A':'百天异常|人力与综合均 5 倍，利用率 20%，非直接施工 1600 工日，另有 20 天班表',
'3B':'百天作业面受限|人力 5 倍，综合 1 倍。两个面至少 100 天，不能承诺缩短 80 天',
'3C':'预警分档|1.2、1.5、2、3 落低档，单位冲突或未排齐不作整批预警',
'4A':'待命期间穿插|施工 540、转场 60、待命 60，共 660 人分钟',
'4B':'不重复归因|施工 300、交底 30、转场 60、待命 30、未分配 60，利用率 62.50%',
'4C':'去向对账|人分钟差为 0，无人等待、已覆盖的补交底不重复占人',
'5A':'增开作业面|450 降至 240 分钟，缩短 210。420 分钟硬窗下基准至少缺 30',
'5B':'双重制约|只增面或只增设备均节约 0 分钟，同时增加节约 210',
'5C':'不可比与保护|换号、漏前置及冲突拒绝比较，超时未验证，源数据零写入',
'6A':'投入阶梯|10、20、30、40 人对应 40、20、20、20 天，目标 20 天最低达标档 20 人',
'6B':'焊工资格|两名焊工需 28 天，增无证者仍需 28 天，增合格者可 19 天完成',
'6C':'追加可选人员|同条件实测 3 天，旧案回放 2 天。条件改变单列，无报价不算金额'
}


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inventory():
    for p in sorted(HOME.rglob('*')):
        r=p.relative_to(HOME)
        if not p.is_file() or p==INDEX:continue
        if set(r.parts)&{'outputs','.venv','__pycache__','.pytest_cache'} or p.suffix=='.pyc':continue
        if p.name in ('PAUSE','Thumbs.db','.DS_Store') or p.name.startswith('~$'):continue
        yield p,r.as_posix()


def seal():
    INDEX.write_bytes(''.join(digest(p)+'  '+r+'\n' for p,r in inventory()).encode('utf8'))


def manifest():
    found=set()
    for line in INDEX.read_text('utf8').splitlines():
        h,rel=line.split('  ',1)
        f=(HOME/rel).resolve()
        require(f.is_relative_to(HOME) and rel not in found and digest(f)==h,('文件摘要错误',rel))
        found.add(rel)
    require({r for p,r in inventory() if p.suffix=='.py'}<=found,'未登记源码')
    print('PASS V8.2 文件校验',len(found),flush=True)


def tests():
    def collect(obj):
        if isinstance(obj,unittest.TestSuite):
            for inner in obj:yield from collect(inner)
        else:yield obj.id()
    suite=unittest.defaultTestLoader.discover(str(HOME),pattern='test_*82.py')
    names=sorted(collect(suite))
    start=perf_counter()
    out=unittest.TextTestRunner(verbosity=1).run(suite)
    require(out.wasSuccessful() and not out.skipped and out.testsRun==len(set(names)), '测试失败、重复或跳过')
    matched={t:next(n for n in names if n.endswith('.test_'+t)) for t in SCENES}
    return dict(tests=names,representatives=matched,passed=out.testsRun,seconds=perf_counter()-start,
                python=sys.version.split()[0])


def record(out):
    out.mkdir(exist_ok=True,parents=True)
    results=tests()
    witness={**bounds82.cases(),**utilization82.cases(),**scenarios82.cases()}
    require(set(witness)==set(SCENES),'缺专项见证')
    save(out/'专项见证.json.gz',witness)
    save(out/'新版本回归.json',results)
    export82.table(out/'18项专项验收.csv','编号 主题 结论 核查结果 自动化用例 现场签收',
        ([t,line.split('|')[0],'通过',line.split('|')[1],results['representatives'][t],'合成验收，未现场签收']
         for t,line in SCENES.items()))
    return results


def rows(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.reader(f))


def inherited():
    old=E/'regression'
    stats=read(old/'原回归明细.json')
    protected={str(p.relative_to(HOME.parent)).replace('/','\\'):digest(p)
               for d in (V7,V8,V81,HOME.parent/'baseline') for p in sorted(d.rglob('*'))
               if p.is_file() and not set(p.parts)&{'.venv','__pycache__','outputs','.pytest_cache'}}
    require(hashlib.sha256(json.dumps(protected,sort_keys=True).encode()).hexdigest()==stats['source_sha'],
            ('原版本摘要有变化',len(protected),stats['source_files']))
    oldrows=rows(V8/'evidence/业务约束逐条验收.csv')
    data=rows(old/'原116项复验.csv')
    require([s[:-2] for s in data]==oldrows and len(data)==117 and len(stats['rules'])==116,'旧矩阵不一致')
    require((len(stats['v7_tests']),len(stats['v8_tests']),stats['v81'])==(565,69,30),'原始回归缺失')
    require(len({r[0] for r in data[1:]})==116,'重复规则')
    for r,x in zip(data[1:],stats['rules']):
        require(r[0]==x['id'] and r[5]==x['primary'] and r[5] in stats['v7_tests']
            and x['result']=='passed' and r[3]=='通过' and r[-2]=='继承测试通过',('旧验收',r[0]))
    print('PASS 原版本、116 项业务映射及代表用例',flush=True)


def examples():
    path=examples82.DEST
    summary=read(path/'对比.json')
    table=rows(path/'同单减员.csv')
    require(len(table)==7 and sorted(summary)==sorted(examples82.CASES),'样本数量')
    for c in examples82.CASES:
        d,r=examples82.source(c)
        folder=path/c
        doc=read(folder/'诊断.json.gz')
        require(read(folder/'原输入.json')==d and doc['input']==fingerprint(d),'来源与输入')
        require((folder/'人效诊断.html').read_bytes()==export82.render(d,doc).encode('utf8'),'HTML 导出不一致')
        info=examples82.evidence(c,d,r,doc)
        expected=summary[c].copy()
        archive=expected.pop('archive_v8',None)
        require(info==expected,('统计不一致',c))
        if archive:
            dd,rr=stress82.evaluation('v8',c)
            a=examples82.stats(dd,rr['primary'])
            require(all(archive[k]==v for k,v in a.items()),'V8 存档复核')
            require((a['posted'],a['peak'],a['used'])=={'T03':(49770,142,150),'T04':(132450,526,651)}[c],c)
        rel=doc['choices']['primary']['release']
        for key,mode in export82.MODES.items():
            if key not in rel:continue
            q=rel[key]
            sheet=rows(folder/'主方案'/(mode+'人员去留.csv'))[1:]
            require(sorted(s[0] for s in sheet if s[3]=='可释放')==sorted(q['release_ids'])
                and sorted(s[0] for s in sheet if s[3]=='保留')==sorted(q['retained_ids'])
                and len(sheet)==rel['roster'] and not set(q['release_ids'])&set(q['retained_ids']),c)
            names=[s for s in table if s[:2]==[c,mode]]
            require(len(names)==1 and list(map(int,names[0][8:12]))==
                [q['retained'],q['original_unused'],q['net_new'],q['release']],c)
        print('PASS',c,'同单、复机、工序、可释放名单及统计',flush=True)


def recorded():
    data=rows(E/'18项专项验收.csv')
    r=read(E/'新版本回归.json')
    require(list(SCENES)==[x[0] for x in data[1:]] and set(read(E/'专项见证.json.gz'))==set(SCENES),'18 项缺失')
    for k,title,s,check,t,_ in data[1:]:
        require(s=='通过' and title+'|'+check==SCENES[k] and t==r['representatives'][k]
            and t.endswith('.test_'+k) and t in r['tests'],k)
    log=read(E/'回放复核.json')
    require(len(log)==len({(x['case'],x['seed'],x['tag']) for x in log})==60
        and Counter(x['status'] for x in log)=={'ok':54,'review':6},'历史回放')
    for x in log:
        c=x['case']
        result=read(V81/'runs/v81'/x['tag']/c/(str(x['seed'])+'.json.gz'))
        require((c=='T02')==(x['status']=='review') and x['verified']==(0 if c=='T02' else 2)
            and x['before_after']==fingerprint([bench.dataset(c),result]),c)
    print('PASS 18 项专项与 60 份历史班表来源',flush=True)
    return r


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--tests',action='store_true',help='同时重跑 V8.2 全套自动化测试')
    p.add_argument('--record',type=Path,help='生成新证据，限全新文件夹')
    a=p.parse_args()
    if a.record:
        if a.record.exists() or any(a.record.resolve().is_relative_to(d) for d in (V7,V8,V81,HOME.parent/'baseline')):
            p.error('不可改写旧版或原证据')
        print(record(a.record)['passed'],'tests')
    else:
        manifest()
        inherited()
        r=recorded()
        examples()
        import report82
        require(report82.DEST.read_bytes()==report82.report().encode('utf8'),'验收总表与证据不符')
        for folder,keys in [('增员',{'低等级':0,'符合要求':210}),('对照',{'作业面':0,'行车':0,'组合':210})]:
            path=HOME/'试算样例'/folder/'人效'
            runs=read(path/'诊断.json.gz')['choices']['primary']['simulation']
            require(runs['status']=='verified' and runs['production_writes']==0,folder)
            records=runs['staff']+runs['resources']
            require(len(records)==3*len(keys),folder)
            for seed in (113,227,409):
                require({x['label']:x['saved_minutes'] for x in records if x['seed']==seed}==keys,folder)
        if a.tests:
            require(tests()['tests']==r['tests'],'用例集不一致')
            manifest()
        print('PASS V8.2',r['passed'],'项测试记录。合成验收，不代表现场签收。')
