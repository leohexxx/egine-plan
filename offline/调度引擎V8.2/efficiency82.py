"""Read-only V8.2 diagnostics. No assignment, approval, publishing or history writes."""
from copy import deepcopy
from time import perf_counter
import base82,adaptive,bounds82,utilization82,scenarios82,release82
from hybrid import fingerprint,score
from planner.timeline import audit_rows

ERR=(ValueError,KeyError,TypeError,IndexError,AttributeError,ArithmeticError)
TITLES={'primary':'主方案','balanced':'平衡方案'}


def objective_input(data,result):
    d=deepcopy(data)
    if result.get('fixed'):
        for p in d.get('plans',[d]):
            for o in p['orders']:o['priority']='P0'
    return d


def guard(data,result):
    if result.get('input')!=fingerprint(data):return '输入摘要与班表不匹配，不能拼接不同版本'
    if result.get('solver_error') or not result.get('verified') or not result.get('business_verified'):
        return result.get('warning') or result.get('reason') or '缺工时规则或原方案未通过业务核验'
    if result.get('status') in ('partial','unknown','review','infeasible') or not result.get('primary'):
        return '未获得可核查的主方案，不能证明零缺口'
    return None


def _roster(d,assignment):
    """A reporting override is never a permit to move work into unavailable slots."""
    if not assignment:return None
    if assignment.get('source')=='actual':raise ValueError('现场实绩不作重排')
    fields=set(assignment)-{'workers','date','source','reported_days'}
    if fields:raise ValueError('观察期或额外事件请先回填原始计划日历再试算')
    omitted=set()
    roster={w['id'] for w in d['workers'] if not w.get('reserve')}
    for wid,w in assignment.get('workers',{}).items():
        if w.get('assigned')==[]:omitted.add(wid)
        elif w:raise ValueError('人效口径有临时区间、释放或限制，须先合入人员日历再试算')
    return roster-omitted if omitted else None


def analyze(data,result,*,assignment=None,release_seconds=0,simulation=None,seed=113,choices=None):
    start=perf_counter()
    stamp=fingerprint([data,result,assignment,simulation])
    doc=dict(version='8.2',analysis='offline',input=fingerprint(data),origin=stamp,production_writes=0,
             source=(assignment or {}).get('source','plan'),history=result.get('history'),
             seed=seed,objective=result.get('objective'),scope=result.get('scope','company'),
             notices=[],choices={},status='ok',solver_budget=result.get('budget'))
    reason=guard(data,result)
    if reason:
        doc.update(status='review',reason=reason)
        return doc
    source=objective_input(data,result)
    d=adaptive.context(source)
    if result.get('model_input') and result['model_input']!=fingerprint(d):
        return dict(doc,status='review',reason='归一化计划与原求解输入不符')
    if result.get('fixed'):doc['notices'].append('全清单试算，按原优先级另核，全部必须入选')
    if 'plans' in data and data.get('resource_mode','off')=='off':
        doc['notices'].append('设备容量未核。结果只对现有人员、时间及已启用的限制有效。')
    if result.get('history')=='replayed':
        doc['notices'].append('历史回放已经复核，使用重放的完整班表。')
    shared={}
    for label in choices or TITLES:
        if label not in TITLES:raise ValueError('方案名称错误')
        choice=result.get(label)
        if not choice:continue
        key=fingerprint([choice['rows'],choice.get('briefings',[])])
        try:
            fresh=score(d,choice['rows'],choice.get('briefings',[]),result.get('objective','time'),doc['scope'])
            for k in ('rank','selected','people','resume','required','deferred'):
                if k in choice and fingerprint(fresh[k])!=fingerprint(choice[k]):raise ValueError('与施工行不一致 '+k)
            if result.get('fixed') and fresh['deferred']:raise ValueError('固定清单未完成')
            if not fresh['hours_checked']:raise ValueError('个人工时未核')
            if key in shared:
                doc['choices'][label]=dict(shared[key],duplicate_of='primary')
                continue
            choice=score(adaptive.context(data),fresh['rows'],fresh['briefings'],'time',doc['scope'])
            b=bounds82.analyze(adaptive.planned_reserves(data),choice)
            u=utilization82.analyze(data,choice,assignment=assignment)
            current=dict(baseline=key,bounds=b,utilization=u,selected=sorted(choice['selected']),
                    original_priorities={o['id']:o['priority'] for p in data.get('plans',[data]) for o in p['orders']},
                    complete=not choice['deferred'],finish=choice['finish'],resume=choice['resume'],rank=fresh['rank'],
                    status='ok',release=None,simulation=None)
            if (u['status']!='ok' or u.get('difference')!=0 or b['status']=='待核' or
                    b['selected'].get('work')!=u.get('posted')):
                current.update(status='review',reason='口径、工时或时间去向待核，详见各表说明')
                doc['status']='review'
            if release_seconds or simulation:
                try:
                    if current['status']!='ok':raise ValueError('先核查人效基础数据')
                    pool=_roster(data,assignment)
                    if release_seconds:
                        current['release']=release82.analyze(data,choice,seconds=release_seconds,
                            seed=seed,scope=doc['scope'],allocated=pool)
                        if current['release'].get('status')!='verified':doc['status']='review'
                    if simulation:
                        if pool is not None:raise ValueError('试算人员范围应在原始输入中锁定')
                        trial=scenarios82.analyze(data,choice,options=simulation)
                        current['simulation']=trial
                        if trial.get('status') in ('not_comparable','unverified'):doc['status']='review'
                except ERR as exc:
                    current['trial_warning']=str(exc)[:500]
                    doc['status']='review'
            doc['choices'][label]=shared[key]=current
        except ERR as e:
            doc['choices'][label]=dict(status='review',reason=str(e)[:500])
            doc['status']='review'
    if not doc['choices']:doc.update(status='review',reason='无可核验班表')
    if stamp!=fingerprint([data,result,assignment,simulation]):raise ValueError('原始输入被改动')
    doc['seconds']=perf_counter()-start
    return doc
