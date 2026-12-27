"""Independently replay fixed-list V8.5 witnesses on the original V7 validation path."""
import argparse
from collections import Counter, defaultdict
import csv
from functools import lru_cache
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'evidence/V85'
OUT = ROOT / 'evidence/复核'
V7 = ROOT.parent / '调度引擎V7'
sys.path.insert(0,str(V7))
from planner.dispatch import validate_dispatch

NAMES = ('100-company','500-unit','500-company','1000-unit','1000-company')
ROLES = {'unit':'单位','bend':'少借调','fast':'工期','staff':'精简','hours':'低加班转场','cost':'费用'}


def load(p):
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix=='.gz' else raw)


def stamp(d):
    return sha256(json.dumps(d,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def verify(condition,message):
    if not condition:
        raise ValueError(message)


def write(filename,head,rows):
    with (OUT / filename).open('w',encoding='utf-8-sig',newline='') as f:
        dst=csv.writer(f)
        dst.writerow(head.split())
        for r in rows:
            verify(len(r)==len(head.split()),'列数错误 '+filename)
            dst.writerow(r)


def pin(core):
    if os.name=='nt':
        import ctypes
        lib=ctypes.WinDLL('kernel32',use_last_error=True)
        handle=ctypes.c_void_p(-1)
        mask=ctypes.c_size_t(1<<core)
        current,allcores=ctypes.c_size_t(),ctypes.c_size_t()
        if not lib.SetProcessAffinityMask(handle,mask):
            raise ctypes.WinError(ctypes.get_last_error())
        verify(lib.GetProcessAffinityMask(handle,ctypes.byref(current),ctypes.byref(allcores))
               and mask.value==current.value,'逻辑核校验失败')
    else:
        os.sched_setaffinity(0,{core})
        verify(os.sched_getaffinity(0)=={core},'逻辑核校验失败')


def concurrent(events):
    # Endpoints are half-open. Multiple postings at once for one worker invalidate a witness.
    marks=sorted((t,v,w) for a,b,w in events for t,v in [(a,1),(b,-1)])
    active=set()
    peak=0
    for _,v,w in marks:
        if v==1:
            verify(w not in active,'同时派工 '+w)
            active.add(w)
        else:
            active.remove(w)
        peak=max(peak,len(active))
    return peak


def min_path(plans,orders,steps,sites,edges):
    # Longest predecessor path in minutes without qualification or labor constraints.
    ends=defaultdict(set)
    for k,s in steps.items():
        ends[k[0],s['end']].add(k)
    pred={}
    for k,s in steps.items():
        before=set(ends[k[0],s['start']])
        for dep in orders[k[0]].get('requires',()):
            if dep['at']==s['start']:
                x=ends[dep['order'],dep['node']]
                verify(x,'前置节点不存在')
                before.update(x)
        pred[k]=before
    for e in edges:
        pred[e['to'],e['start']].add((e['from'],e['end']))
    @lru_cache(None)
    def visit(k):
        s=steps[k]
        p=sites[k[0]]
        a=p['begin']+p['delivery']
        length=s['minutes']
        t0=max(a+orders[k[0]].get('briefing',0),s.get('earliest',a))
        routes=[(t0,'交付及交底或开工限制 '+str(t0-p['begin']))]
        routes.extend(visit(u) for u in pred[k])
        t,route=max(routes)
        return t+length,route+' > '+k[0]+'·'+k[1]+' '+str(length)
    answer={}
    for key,p in plans.items():
        last,route=max(visit(k) for k in steps if sites[k[0]]['plan']==key)
        answer[key]=last+p['restart'],route+' > 试车 '+str(p['restart'])
    return pred,answer


def check_occupancy(events,d,staff):
    """Rebuild adjacent journeys and shift overtime from actual named events."""
    grouped=defaultdict(list)
    for e in events:
        grouped[e['worker']].append(e)
    route_samples=[]
    overtime=travel=0
    for w,seq in grouped.items():
        worker=staff[w]
        seq.sort(key=lambda e:e['begin'])
        prev=None
        trips=[]
        end=-1
        for e in seq:
            a,b=e['begin'],e['finish']
            verify(end<=a<b,'重复占用或工时非法 '+w)
            end=b
            def overlap(segments):
                return sum(max(0,min(b,y)-max(a,x)) for x,y in segments)
            verify(not overlap(worker.get('unavailable',[])),'不可用冲突 '+w)
            normal=overlap(worker['normal'])
            extra=b-a-normal
            verify(extra==e['overtime_minutes'] and overlap(worker['overtime'])==extra,'加班日历不符 '+w)
            if not e.get('locked'):
                overtime+=extra
            if e['kind']=='transfer':
                trips.append((a,b))
                travel+=b-a
                continue
            need=0
            if prev and prev['order']!=e['order']:
                times=d['rules']['transfer']
                if prev['plant']!=e['plant']:
                    need=times[2]
                elif prev['unit']!=e['unit']:
                    need=times[1]
                elif prev['equipment']!=e['equipment'] and '*' not in (prev['equipment'],e['equipment']):
                    need=times[0]
            verify(trips==([(a-need,a)] if need else []),'前后转场不符 '+w)
            if prev and prev['unit']!=e['unit']:
                route_samples.append((w,prev,e,need))
            trips=[]
            prev=e
        verify(not trips,'末次转场错误')
    return overtime,travel,route_samples


def check_option(data,ctx,option,tag,labels):
    n,plans,orders,steps,sites,staff,pred,earliest,cap,expected=ctx
    key=tag+'/'+option['id']
    rows,talks=option['rows'],option['briefings']
    limit=option['cap']
    verify(type(limit)==int and 0<=limit<=cap,'超过调度范围 '+key)
    required={(r['order'],r['step']):r for r in rows}
    verify(required.keys()==steps.keys() and len(rows)==len(steps),'工序缺漏重复 '+key)
    attend=defaultdict(set)
    first={}
    duration={}
    work=loanwork=0
    jobs=[]
    posts=Counter()
    external=[]
    assigned=Counter()
    who=defaultdict(set)
    chains=defaultdict(list)
    resume=Counter()
    grades=0
    for k,r in required.items():
        o=orders[k[0]]
        p=sites[k[0]]
        s=steps[k]
        a,b=r['begin'],r['finish']
        verify(b-a==s['minutes'] and p['begin']+p['delivery']<=a<b<=p['begin']+p['window']-p['restart'],
               '工序时长或窗口不符 '+str(k))
        verify(all(required[z]['finish']<=a for z in pred[k]),'依赖断裂 '+str(k))
        verify({tr:len(ids) for tr,ids in r['crew'].items()}==s['crew'],'工种岗位不符 '+str(k))
        grades+=len(s.get('grades',{}))
        for t,(g,need) in s.get('grades',{}).items():
            verify(sum(staff[w]['trades'].get(t,0)>=g for w in r['crew'][t])>=need,'等级不符 '+str(k))
        resume[p['plan']]=max(resume[p['plan']],b+p['restart'])
        for t,ids in r['crew'].items():
            for w in ids:
                person=staff[w]
                ok=person.get('dispatchable',True) and t in person['trades'] and not person.get('reserve')
                verify(ok and not person.get('simulated'),'不合格或模拟人员 '+w)
                valid=person.get('validity',{}).get(t)
                if valid is not None:
                    hi=a
                    for l,h in sorted(valid):
                        if l<=hi<h:
                            hi=h
                    verify(hi>=b,'证照有效期 '+w)
                if o.get('briefing'):
                    group=p['plan'],o['team']
                    attend[group].add(w)
                    first[group]=min(first.get(group,a),a)
                    duration[group]=o['briefing']
                jobs.append((a,b,w))
                posts[w,k[0],k[1],t,a,b]+=1
                who[w].add(p['plan'])
                chains[w].append((a,b,k[0],k[1],t,p['unit']))
                work+=b-a
                assigned[w]+=b-a
                if person['company']!=o['company']:
                    external.append((a,b,w))
                    loanwork+=b-a
    meeting={}
    brief=0
    for b in talks:
        g=b['plan'],b['team']
        a,z=b['begin'],b['finish']
        p=plans[g[0]]
        verify(g not in meeting and len(b['workers'])==len(attend[g]) and set(b['workers'])==attend[g],
               '重复交底或参加人不符 '+str(g))
        verify(z-a==duration[g] and a>=p['begin']+p['delivery'] and z<=first[g],'交底时刻不符 '+str(g))
        meeting[g]=b
        brief+=(z-a)*len(b['workers'])
    verify(meeting.keys()==attend.keys(),'遗漏交底 '+key)
    verify(work==expected,'工作量变化 '+key)
    loan_ids=sorted({w for a,b,w in external})
    verify(len(loan_ids)<=limit,'实际借调超过上限 '+key)
    verify(all(r>=earliest[p] for p,r in resume.items()) and set(resume)==set(plans),'复机违反下界 '+key)
    check=validate_dispatch(data,rows,talks,'unit' if not limit else 'company')
    timeline=check['timeline']
    verify(check['ok'] and timeline['ok'] and not timeline['warnings'] and not check['defects'],
           key+' 原规则不符 '+str(check['errors'][:2]))
    events=timeline['events']
    locked=lambda seq:Counter(tuple(e.get(k) for k in ('worker','order','step','trade','plant','unit','equipment',
                                      'kind','begin','finish')) for e in seq if e.get('locked'))
    verify(locked(events)==locked(data['events']) and sum(locked(events).values())==len(data['events']),
           '锁定日修不一致 '+key)
    actual=Counter((e['worker'],e['order'],e['step'],e['trade'],e['begin'],e['finish'])
                 for e in events if e['kind']=='work' and not e.get('locked'))
    verify(actual==posts and sum(e['finish']-e['begin'] for e in events if e['kind']=='briefing')==brief,
           '工序与时间轴不一致 '+key)
    ot,travel,moves=check_occupancy(events,data,staff)
    stats=dict(people=len(assigned),peak=concurrent(jobs),work=work,count=n,borrowed=loan_ids,loans=len(loan_ids),
               loanPeak=concurrent(external),loanWork=loanwork,brief=brief,travel=travel,overtime=ot,
               resume=dict(resume),finish=max(resume.values()),
               stop=sum(resume[p]-plans[p]['begin'] for p in plans))
    for k,v in stats.items():
        verify(option['m'][k]==v,key+' 指标不符 '+k)
    verify(set(stats)==option['m'].keys(),'未审计新指标 '+key)
    hours=timeline['workers'].values()
    maxuse=max(worker['peak_round'] for worker in hours)
    max24=max(worker['peak_24'] for worker in hours)
    verify(maxuse<=data['rules']['max_work'] and max24<=data['rules']['rolling'],'超限 '+key)
    cross={w for w in who if len(who[w])>1}
    sample=[]
    stack=[]
    for w,left,right,trip in moves:
        if w in cross and w in loan_ids:
            stack.append((trip,w,left['begin'],left['unit'],left['finish'],left['order'],
                          right['unit'],right['begin'],right['order']))
    if stack:
        trip,w,_,src,finish,last,dst,begin,nxt=max(stack)
        outs=sorted(f'{o}/{s} {t} {a}-{b}' for a,b,o,s,t,u in chains[w]
                    if orders[o]['company']!=staff[w]['company'])
        sample=[key,labels,w,staff[w]['company'],src,last,finish,dst,nxt,begin,trip,begin-finish-trip,' | '.join(outs)]
    summary=[tag,option['id'],labels,option['phase'],limit,len(loan_ids),stats['loanPeak'],loanwork,n,len(steps),
             len(posts),grades,len(talks),len(data['events']),work,len(assigned),stats['peak'],len(cross),
             len(cross.intersection(loan_ids)),brief,travel,ot,stats['stop'],stats['finish'],
             sum(earliest[k]-plans[k]['begin'] for k in earliest),maxuse,max24,round(work/len(assigned),2),
             sum(m<=60 for m in assigned.values()),'通过']
    return summary,sample,stats,assigned


def document(records,summaries,samples,delta,sentinel):
    lines=[
        '# V8.5 候选班表独立复验',
        '',
        f'逐份复算 {len(summaries)} 条候选记录，覆盖 {len(records)} 组固定清单试验。抽取了 {len(samples)} 组跨单位且跨机组人员行程，记录 {len(delta)} 个不同的推荐候选。相同排程可能在不同试验中再次出现。所有输入均为合成样例。',
        '',
        '## 人员投入为何变化',
        '',
        '| 样本 | 推荐 | 原施工人数 | 现施工人数 | 退出 / 新增 | 原 / 现人均施工分钟 | 原 / 现全日施工不超过 1 小时的人数 | 同批施工人时 |',
        '|---|---|---:|---:|---:|---:|---:|---:|'
    ]
    for r in delta:
        if not r[0].endswith('company') or not ('精简' in r[2] or '工期' in r[2]):
            continue
        lines.append(f'| {r[0]} | {r[1]} {r[2]} | {r[5]} | {r[6]} | {r[8]} / {r[9]} | {r[10]} / {r[11]} | {r[12]} / {r[13]} | {r[4]/60:g} |')
    lines.extend([
        '',
        '逐张委托单检查工种人数和工序时长。再按工号独立累计施工人分，复算退出人员原承担的施工人分与新增、留用人员的增量。守恒关系要求原退出工号施工量减去新增工号施工量等于留用人员施工量净增加。短时参与者减少、人均直接施工提高，说明更多工作由同一批人连续或分段承接。不同试验的施工时刻可以调整，不能将净减少人数全部归因于某项算法或某一类借调。',
        '',
        '人均直接施工只计实际操作，不计日修、转场和交底。衡量相同工作量在多少人之间分配时，需同时看加班、转场、交底及峰值。精简方案按人头优先，未必代表最低成本。退出本批施工的人员仍可能有其他任务或不可用时段。附表“退出且无已知占用人数”从退出名单中扣除本批涉及任何锁定日修、不可用、交底等已知占用的工号，只是保守的排查口径，未核准个人班次、所需工种、地点和去程返程，不能直接作为可外派人数。',
        '',
        '## 覆盖范围和证据',
        '',
        '- [样例和指纹](原始样例复核.csv) 对照 100 单 J100K 及 500、1000 单 V7 共享样例的原始内容。100 单对照 V8.4 原公司统筹。两个大样例对照 V8.4 继承压力入口重跑的同范围班表，千单单位首次未找到完整班表时采用单列的稀缺工种保护试排。公司方案内的零借调候选也与该公司的原版对照比较。',
        '- [候选逐条复核](候选逐条复核.csv) 不调用 V8.5 求解器或其指标汇总。先从原始工序、岗位、人员、时窗重建派工，核对资质与等级、工时、同工号零重叠、跨单位去重及上限、交底实际名单。再运行 V7 既有校验器，逐段比对人员时间轴、锁定日修、前后地点转场、正常班与加班。直接施工人分、借调人分、施工与借调的并发峰值、交底人分和所有复机指标均与导出记录逐项相等。原始总数相同不足以单独构成验收。',
        '- [人员流入、流出与人分守恒](推荐人效差额.csv) 和 [抽查行程](跨机组支援抽查.csv) 中每个候选优先选取同时参与多台机组定修且为外单位施工的人，展示其最长一段跨机组行程及该工号的外借施工。行程起止任务可以是日修或交底。无这类工号的候选没有抽查行，全部行程仍逐段复验。',
        '- [工期下界](工期下界路径.csv) 按有向依赖图最长路径逐台重算，包含交付、交底、节点汇合、跨单搭接和试车，忽略资源竞争。达到时仅代表该样例累计工期已达此下界，不能推断总人数、借调人数或费用已最优。',
        f'- [反向测试](篡改拦截.csv) 主动改变内存中的样例，{len(sentinel)} 项均被拦截。原始文件保持不变。',
        '',
        '本复核限于五组标明的单日固定窗口样例，工序按整段执行，未对现场考勤、未登记任务、技能数据真实性、跨日拆分和外部审批进行签收。V7 原规则继续负责最长连续工时、最短有效休息、滚动 24 小时和夜间规则，复核脚本单独比对输出时段和工时。若换用新数据结构，需先检视检查器的适用条件。',
        '',
        '在 V8.5 所在目录复核。可按本机处理器数调整逻辑核编号。本命令不会重新求解。',
        '',
        '~~~powershell',
        'python -B -X utf8 verify_witness85.py --cpu 12',
        '~~~',
    ])
    (OUT/'复核说明.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


def negative_checks(d,ctx,options):
    from copy import deepcopy
    both=next((q for q in options if q['m']['loans']),None)
    probes=[]
    def reject(title,bad,hint):
        try:
            check_option(d,ctx,bad,'反例','')
        except ValueError as e:
            verify(hint in str(e),'反例拦截原因不符 '+title+' '+str(e))
            probes.append([title,'通过',str(e)[:140]])
        else:
            raise ValueError('损坏班表被接受 '+title)
    bad=deepcopy(options[0])
    bad['rows'].pop()
    reject('删除最后一段工序',bad,'工序缺漏')
    bad=deepcopy(options[0])
    bad['m']['people']-=1
    reject('虚减施工人数',bad,'指标不符 people')
    bad=deepcopy(options[0])
    bad['briefings'][0]['workers'].pop()
    reject('遗漏交底人员',bad,'参加人不符')
    if both:
        bad=deepcopy(both)
        bad['cap']=both['m']['loans']-1
        reject('实际借调超过上限',bad,'超过上限')
    bad=deepcopy(options[0])
    pick=next(row for row in bad['rows'] if row['crew'] and not ctx[3][row['order'],row['step']].get('grades'))
    t=next(iter(pick['crew']))
    pick['crew'][t][0]=next(k for k,x in ctx[5].items() if t not in x['trades'])
    reject('调入不具备工种的人员',bad,'不合格')
    return probes


def run():
    summaries=[]
    paths=[]
    records=[]
    samples=[]
    delta=[]
    for name in NAMES:
        n=int(name.split('-')[0])
        p=SRC/(name+'.json.gz')
        pack=load(p)
        source=(ROOT.parent/'调度引擎V8.2/班表示例/J100K/原输入.json' if n==100 else
                V7/'results/shared_scale'/f'{n}.input.json.gz')
        d=load(source)
        verify(pack['source']==stamp(d),'原始输入变动 '+name)
        plans={p['plan']:p for p in d['plans']}
        sites={o['id']:p for p in plans.values() for o in p['orders']}
        orders={o['id']:o for p in plans.values() for o in p['orders']}
        steps={(o['id'],s['id']):s for o in orders.values() for s in o['steps']}
        staff={w['id']:w for w in d['workers']}
        expected=sum(s['minutes']*sum(s['crew'].values()) for s in steps.values())
        pred,route=min_path(plans,orders,steps,sites,pack['edges'])
        earliest={k:v[0] for k,v in route.items()}
        lower=sum(earliest[k]-p['begin'] for k,p in plans.items())
        for k,(end,path) in sorted(route.items()):
            paths.append([name,k,plans[k]['unit'],plans[k]['begin'],end,end-plans[k]['begin'],path])
        cap=pack['limit']
        verify((cap==0 if name.endswith('unit') else 0<cap<=len(staff)) and
               len(orders)==n==pack['orders'] and len(staff)==pack['roster'] and len(steps)==pack['steps'] and
               pack['begins']=={k:p['begin'] for k,p in plans.items()} and earliest==pack['earliest'] and
               lower==pack['lower'],'场景元数据或下界不符 '+name)
        ctx=(n,plans,orders,steps,sites,staff,pred,earliest,cap,expected)
        result={}
        selections=pack['choices']
        witness=pack['options']
        verify(witness and pack['status']=='feasible','未返回班表 '+name)
        if name=='100-company':
            sentinel=negative_checks(d,ctx,witness)
        for option in witness:
            id_=option['id']
            verify(id_ not in result and 0<=option['at']<=pack['budget']+.0001,'候选编号或时限不符 '+name)
            labels='、'.join(ROLES.get(k,k) for k,v in selections.items() if v==id_)
            row,trip,m,hours=check_option(d,ctx,option,name,labels)
            summaries.append(row)
            if trip:
                samples.append(trip)
            result[id_]=(m,hours)
        verify(set(selections.values())<=result.keys() and set(pack['frontier'])<=result.keys()
               and set(pack['curve'])<=result.keys(),'推荐方案缺少见证 '+name)
        verify(pack['lower_attained']==any(m['stop']==lower for m,h in result.values()),'工期下界标志不符')
        verify(pack['first']==witness[0]['at'] and stamp(d)==pack['source'],'首解或输入不符')
        records.append((name,len(result),n,len(steps),len(d['events']),expected,lower,
                        sha256(p.read_bytes()).hexdigest(),pack['source'],'通过'))
        baseline=(ROOT.parent/'调度引擎V8.4/evidence/company.json.gz' if n==100 else
                  ROOT/'evidence/baseline'/(name+'.json.gz'))
        if not baseline.exists() and name=='1000-unit':
            baseline=ROOT/'evidence/baseline/1000-unit-repair.json.gz'
        old=load(baseline)
        past=Counter()
        for r in old['rows']:
            for crew in r['crew'].values():
                for i in crew:
                    past[i]+=r['finish']-r['begin']
        verify(sum(past.values())==expected,'对照工作量不符 '+name)
        for k in dict.fromkeys(selections.values()):
            m,hours=result[k]
            labels='、'.join(ROLES.get(s,s) for s,v in selections.items() if v==k)
            exited=past.keys()-hours.keys()
            entered=hours.keys()-past.keys()
            retained=past.keys()&hours.keys()
            verify(len(past)-len(hours)==len(exited)-len(entered)
                   and sum(past[w] for w in exited)-sum(hours[w] for w in entered)
                   ==sum(hours[w]-past[w] for w in retained),'施工人分守恒不符 '+name)
            found=next(o for o in witness if o['id']==k)
            blocked={e['worker'] for e in d['events']}
            blocked.update(w['id'] for w in d['workers'] if any(w.get(field)
                          for field in ('unavailable','busy','reserve','simulated')))
            blocked.update(i for talk in found['briefings'] for i in talk['workers'])
            delta.append([name,k,labels,baseline.name,expected,len(past),len(hours),len(past)-len(hours),
                          len(exited),len(entered),round(expected/len(past),2),round(expected/len(hours),2),
                          sum(w<=60 for w in past.values()),sum(w<=60 for w in hours.values()),
                          sum(past[w] for w in exited),sum(hours[w] for w in entered),
                          sum(hours[w]-past[w] for w in retained),m['stop'],m['finish'],m['loans'],len(exited-blocked)])
        print('PASS',name,len(result),len(steps),len(d['events']),lower,selections,flush=True)
    OUT.mkdir(parents=True,exist_ok=True)
    write('候选逐条复核.csv','样本 候选 推荐 构造方式 借调上限 实借去重 借调峰值 借调施工人分 单量 工序数 施工岗位段 等级要求数 交底场数 锁定日修 施工人分 施工去重 施工峰值 跨机组施工去重 跨单位且跨机组 交底人分 转场人分 定修加班人分 停机台分 最晚复机分钟 停机台分下界 最大连续工作分钟 滚动24小时最高工作分钟 人均直接施工分钟 施工至多60分钟人数 结果',summaries)
    write('原始样例复核.csv','样本 候选数 单量 工序数 锁定日修 直接施工人分 工期下界台分 结果压缩文件SHA256 原输入内容SHA256 结论',records)
    write('工期下界路径.csv','样本 计划号 机组 停机分钟 理论最早复机分钟 工期下界台分 路径和分钟',paths)
    write('跨机组支援抽查.csv','样本及候选 推荐 工号 所属单位 前机组 前任务 离开分钟 后机组 后任务 到达分钟 转场分钟 转场之外空档分钟 同一工号外借施工段',samples)
    write('推荐人效差额.csv','样本 候选 推荐 旧对照文件 同施工人分 原人数 现人数 净减少 退出人数 新增人数 原人均施工分钟 新人均施工分钟 原施工至多60分钟人数 新施工至多60分钟人数 原退出工号施工人分 新增工号施工人分 留用人员施工人分净增 停机台分 最晚复机分钟 借调人数 退出且无已知占用人数',delta)
    write('篡改拦截.csv','反向测试 结果 拦截依据',sentinel)
    document(records,summaries,samples,delta,sentinel)
    print('Candidates',len(summaries),'samples',len(samples),'choices',len(delta),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cpu',type=int,default=12)
    args=parser.parse_args()
    pin(args.cpu)
    run()
