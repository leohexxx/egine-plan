"""Q99 replay. No solving, storage writes, or reliance on a historical quality score."""
import csv
from bridge87 import HOME, engine86 as engine, v
import samples86


def replay(folder=HOME/'evidence'/'记忆'):
    """Reconstruct and verify the 12 baseline and 6 absent-worker dispatches."""
    expected={(str(n),k,side) for side in ('热','冷') for n in (500,1000,'七天年修') for k in ('1','2')}
    expected.update((n,w,side) for side in ('冷','热') for n,w in (
        ('500','W002'),('500','W008'),('1000','W001')))
    stamps={}
    results=[]
    for changed,filename in enumerate(('冷热实测.csv','变更对照.csv')):
        with (folder/filename).open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f):
                size=row['委托' if changed else '场景']
                trial=row['临时停用' if changed else '组']
                side=row['调用']
                label=(size,trial,side)
                v.require(label in expected and changed==trial.startswith('W'),f'未知或重复对照 {label}')
                expected.remove(label)
                path=folder/('-'.join(label)+'.json.gz')
                def check(ok,field):
                    v.require(ok,path.name+' 无法重现 '+field)
                data=engine.base.sample(int(size)) if size.isdigit() else samples86.large()
                if changed:
                    next(w for w in data['workers'] if w['id']==trial)['dispatchable']=False
                cap=0 if changed else len(data['workers'])
                sig=v.stamp(data)
                result=v.read(path)
                check(sig==row['变更后输入' if changed else '输入指纹']==result['source'],'底表指纹')
                check(result['fixed'] is True and result['limit']==cap and result['edges']==[],'清单或借调上限')
                check(result['status']==row['状态']=='feasible' and len(result['options'])==1,'状态或方案数')
                check(result['seed']==int(row['种子']) and result['budget']==float(row['预算秒']),'记录参数')
                check(result['memory']['route']==row['路径'] and result['memory']['reused']==int(row['保留委托']),'路线记录')
                check(0<=result['first']<=result['elapsed'] and result['first']<=result['budget'],'时间记录')
                check(result['first']==float(row['首解秒']) and result['elapsed']==float(row['含复核读写总秒']),'耗时字段')
                opt=result['options'][0]
                rows,talks=opt['rows'],opt['briefings']
                metrics,clock,complete=engine.audit(data,rows,talks,cap,edges=[],fixed=True)
                check(clock['ok'] and metrics==opt['m'] and complete==opt['prepared'],'全量复核指标')
                for k,c in [('people','人数'),('loans','借调'),('stop','台分'),('travel','转场人分'),
                            ('finish','最晚复机' if changed else '最晚复机分钟'),('overtime','加班人分'),('work','施工人分')]:
                    check(metrics[k]==int(row[c]),c)
                if changed:
                    check(not any(trial in crew for r in rows for crew in r['crew'].values()),'停用人员')
                else:
                    assigned=v.stamp([(rows,talks)])
                    check(assigned==row['派工指纹']==stamps.setdefault(size,assigned),'同场景冷热派工一致性')
                results.append(path.name)
    v.require(not expected,f'缺少 {expected}')
    return results


if __name__=='__main__':
    verified=replay()
    print('记忆派工、交底与指标复核通过',len(verified))
