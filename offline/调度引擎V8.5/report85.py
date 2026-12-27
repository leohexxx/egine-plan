"""Rebuild comparison and acceptance tables from measured and verified results."""
import csv,json,re,hashlib
from engine85 import HOME, v, sample

E=HOME/'evidence'
def read(name):
    with (E/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def save(name,header,rows):
    with (E/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)

def time(t):
    return f'{t//60:02}:{t%60:02}'

def main():
    checks=[]
    def record(desc,ok,path):
        v.require(ok,desc)
        checks.append([f'L{len(checks)+1:02}',desc,'通过',path])
    names={
        'test_engine85.Capacity.test_caps_and_preservation': '借调上限不足不返回残缺班表',
        'test_engine85.Capacity.test_concurrency': '同一人跨机组重叠拦截',
        'test_engine85.Capacity.test_dependency': '追加搭接及循环拦截',
        'test_engine85.Capacity.test_fake_worker': '实排拒用模拟人员',
        'test_engine85.Capacity.test_history_limit': '停用和超额历史派工拒收',
        'test_engine85.Capacity.test_history_source': '历史来源不匹配跳过',
        'test_engine85.Capacity.test_mutation': '原单保护和缺单拦截',
        'test_engine85.Capacity.test_no_guess': '非法上限和缺失前置',
        'test_engine85.Capacity.test_qualified': '保驾、资质期限与调度范围',
        'test_engine85.Capacity.test_scale_sensitivity': '机组规模变化',
        'test_engine85.Capacity.test_staff_sensitivity': '人员数量变化及换种子',
        'test_engine85.Capacity.test_worker_unavailable': '人员班次变化',
        'test_engine85.Economy.test_cost': '不同计价口径改变推荐',
        'test_engine85.Economy.test_invalid_price': '非法单价和未填单价处理',
        'test_engine85.Economy.test_prices_cannot_overrule_cap': '费用筛选服从人数上限',
        'test_engine85.Economy.test_recommendation': '无单价的分档、拐点和工期选择',
        'test_service85.HttpTests.test_page_is_original_bytes_and_only_public_resources': '页面完整及资源访问范围',
        'test_service85.HttpTests.test_reject_cross_origin_or_forged_request': '来源与请求校验',
        'test_service85.HttpTests.test_request_validation_and_concurrency_recovery': '并发恢复',
        'test_service85.HttpTests.test_solver_output_and_batch_errors': '结果与批次异常处理',
        'test_service85.HttpTests.test_view_rechecks_active_edges_and_blocked_intervals': '追加搭接与不可用时段复核',
        'test_service85.HttpTests.test_view_rejects_false_counts_invalid_members_and_duplicates': '派工成员及重复记录拦截',
        'test_service85.HttpTests.test_view_returns_rechecked_variants': '已复验视图回传',
        'test_service85.InputTests.test_bad_ranges_and_ids': '人员和区间输入校验',
        'test_service85.InputTests.test_donor_lock_rejection_atomic': '日修锁定占用冲突拦截',
        'test_service85.InputTests.test_edges_and_cycles': '追加搭接和循环请求',
        'test_service85.InputTests.test_invalid_numbers_and_schema': '输入字段与数值检查',
        'test_service85.InputTests.test_multiple_availability_entries_merged_without_mutation': '多段不可用与原数据保护',
        'test_service85.InputTests.test_real_engine_smoke': '调用真实引擎',
        'test_service85.InputTests.test_three_sizes_seed_and_unmodified_response': '三种规模及复现参数',
    }
    tests=(E/'软件测试.txt').read_text(encoding='utf8')
    cases=re.findall(r'^test_\w+ \(([^)]+)\)(?:\n[^\n]+?)? \.\.\. ok$',tests,re.M)
    v.require(set(cases)==set(names) and len(cases)==len(names) and tests.strip().endswith('OK'),'软件用例数量变化，请核查项目')
    for name in cases:
        record(names[name],True,'软件测试.txt / '+name)
    ui=v.read(E/'浏览器验收.json')
    v.require(not ui['errors'] and len(ui['done'])>=11,'浏览器')
    for s in ui['done']:
        record(s,True,'浏览器验收.json')
    for row in read('复核/篡改拦截.csv'):
        record('反向检查 · '+row['反向测试'],row['结果']=='通过','复核/篡改拦截.csv')
    for name,sz,k in [('原116项逐条复验',116,'用例结果'),('原18项专项复验',18,'结论'),('原39项联合专项复验',39,'结果'),
                      ('原借调专题128条复核',128,'本次独立复核')]:
        path='regression/'+name+'.csv'
        rows=read(path)
        record(name,len(rows)==len({next(iter(r.values())) for r in rows})==sz and
               all(r[k].endswith('通过') for r in rows),path)
    path='复核/候选逐条复核.csv'
    a=read(path)
    current=read('复核/当前引擎复验.csv')
    sig=hashlib.sha256()
    for file in ('engine85.py','allocator85.py','history85.py','pair85.py'):
        sig.update((HOME/file).read_bytes())
    record('逐份独立核算与当前版本复验相符',
           len(current)==len(a) and all(r['结果']=='通过' for r in a)
           and all(r['当前引擎复验']=='通过' and r['四个核心文件合并SHA256']==sig.hexdigest() for r in current)
           and {(r['样本'],r['候选'],r['实借去重'],r['施工去重'],r['停机台分']) for r in a}
           =={(r['样例'],r['方案'],r['实借'],r['施工人数'],r['累计台分']) for r in current},
           path+' / 复核/当前引擎复验.csv')
    original={x['样本']:x for x in read('复核/原始样例复核.csv')}
    base={x['name']:x for x in v.read(E/'baseline/audit.json')['fresh']}
    lines=[]
    def add(n,scope,title,version,ref,m,first,elapsed):
        prefix=[n,scope,title,version,ref,round(first,3) if first else '',elapsed]
        if not m:
            lines.append(prefix+['']*13)
            return
        lines.append(prefix+[m['loans'],m['loanPeak'],m['people'],m['peak'],m['work']/60,m['stop']/60,
                             time(m['finish']),m['travel']/60,m['overtime']/60,*map(time,[m['resume'][f'J{i}'] for i in range(1,5)])])
    for n in [100,500,1000]:
        sh=v.stamp(sample(n))
        for scope in (['company'] if n==100 else ['company','unit']):
            key=f'{n}-{scope}'
            p='V85/'+key+'.json.gz'
            res=v.read(E/p)
            rows=res['options']
            old=base.get(key)
            record(key+' 校验样例、存档与工期下界',len(rows)==int(original[key]['候选数']) and
                   hashlib.sha256((E/p).read_bytes()).hexdigest()==original[key]['结果压缩文件SHA256']
                   and res['source']==sh and min(x['m']['stop'] for x in rows)==int(original[key]['工期下界台分'])
                   and all(x['m']['count']==n and x['m']['work']==int(original[key]['直接施工人分'])
                           and x['m']['loans']<=x['cap']<=res['limit'] for x in rows),p)
            if old:
                record(key+' 对照输入、逻辑核、种子和预算',
                       old['input']==sh and all(old[k]==res[k] for k in ['cpu','seed','budget'])
                       and (not old.get('verified') or old['work']==rows[0]['m']['work']),
                       'baseline/audit.json / '+p)
                add(n,scope,old['status'],'V8.4压力入口',key,old if old['status']=='feasible' else None,old['first'],old['elapsed'])
                if key+'-repair' in base:
                    z=base[key+'-repair']
                    add(n,scope,'稀缺岗保护补测','V8.4补试',z['name'],z,None,z['elapsed'])
            if scope=='company':
                record(key+' 实际试排形成多个不同实借人数',len({x['m']['loans'] for x in rows})>=3,p)
            choices=res['choices']
            tags={'fast':'工期优先','staff':'精简投入','hours':'少加班转场','bend':'少量支援','unit':'单位自排'}
            best=next(x['m'] for x in rows if x['id']==choices['fast'])
            locals_=[x for x in rows if not x['m']['loans'] and x['m']['stop']==best['stop'] and x['m']['finish']==best['finish']]
            if locals_:
                choices['local']=min(locals_,key=lambda x:x['m']['people'])['id']
                tags['local']='同工期零借调精简'
            for ref in dict.fromkeys(choices.values()):
                m=next(x['m'] for x in rows if x['id']==ref)
                title='、'.join(tags[k] for k,vv in choices.items() if vv==ref)
                add(n,scope,title,'V8.5独立试算',ref,m,res['first'],res['elapsed'])
    for d in read('direct/原始接口复跑.csv'):
        record(d['单量']+'-'+d['范围']+' 原联合入口未出解如实留空',d['状态']=='unknown' and d['完整候选数']=='0' and
               d['样例签名']==original[d['单量']+'-'+d['范围']]['原输入内容SHA256'],'direct/原始接口复跑.csv')
        add(d['单量'],d['范围'],d['状态'],'V8.4直接入口','joint84',None,None,d['求解秒'])
    save('跨版本对照.csv',['单量','范围','说明','入口','编号','本轮首解秒','本轮总秒','实借','同时借调峰值','施工去重','施工峰值',
                          '施工人时','累计台时','最晚复机','转场人时','定修加班人时','酸轧','镀锌','精轧','卷取'],lines)
    save('V8.5专项验收.csv',['编号','验收项','结果','依据'],checks)
    print('专项及证据检查',len(checks),'对照记录',len(lines))


if __name__=='__main__':
    main()
