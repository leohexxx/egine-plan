"""Preflight the original order graph, then solve a detached V8.6 trial.

links only adds temporary node dependencies. To remove an existing constraint use
a V7 scoped decision with a matching plan, standard, and authorization snapshot.
All trial results are local proposals and never mutate the maintenance standard.
"""
from collections import defaultdict
from copy import deepcopy

import engine86
from planner.intake import inspect_plan, _reach
from planner.short_scope import _briefing_steps, _decide


def _missing_operational_fields(checked):
    # V7 intake validates graph and labor. These fields are additionally needed
    # for dispatching people, and a bad location must not erase valid neighbors.
    after=defaultdict(set)
    for order in checked['data']['orders']:
        target=order['id']
        for field in ('equipment','company','team'):
            if field=='team' and not (order.get('briefing') or order.get('has_briefing')
                or any(isinstance(s,dict) and s.get('kind')=='briefing' for s in (order.get('steps') if isinstance(order.get('steps'),list) else []))):
                continue
            if not isinstance(order.get(field),str) or not order[field].strip():
                name=dict(equipment='设备号',company='承接单位',team='交底班组')[field]
                checked['errors'].append(dict(order=target,field=field,step=None,
                    standard=order.get('standard'),message='需补充'+name))
        deps=order.get('requires')
        for link in deps if isinstance(deps,list) else []:
            if isinstance(link,dict) and isinstance(link.get('order'),str):
                after[link['order']].add(target)
    direct={e['order'] for e in checked['errors']}
    excluded=_reach(direct,after)
    checked['ready']=[oid for oid in checked['ready'] if oid not in excluded]
    checked['blocked']=sorted(excluded-direct)
    checked['missing_required']=sorted(set(checked['required'])-set(checked['ready']))


def review(data,*,patches=(),links=(),decisions=(),seconds=10,**kwargs):
    if engine86._executing(data):
        raise ValueError('已进入执行阶段，禁止按编制流程重新试排')
    trial=deepcopy(data)
    source=engine86.v.stamp(data)
    if (trial.get('patches') and patches) or (trial.get('decisions') and decisions):
        raise ValueError('同一类修正只允许一个输入来源')
    patches=list(patches or trial.pop('patches',[]))
    decisions=list(decisions or trial.pop('decisions',[]))
    links=deepcopy(list(links))
    if kwargs.get('edges') or kwargs.get('fixed') is False:
        raise ValueError('仅试排本批正常清单，临时节点请使用 links')
    kwargs.update(fixed=True,mode='shift')
    owners={}
    orders={}
    plans=set()
    for p in trial['plans']:
        code=p['plan']
        if code in plans:
            raise ValueError('重复计划号')
        plans.add(code)
        for o in p['orders']:
            oid=o['id']
            if oid in owners:
                raise ValueError('跨计划重复单号')
            owners[oid]=code
            orders[oid]=o
    grouped=defaultdict(list)
    for kind,items,key in [('patch',patches,'order'),('decision',decisions,'target'),('link',links,'target')]:
        for row in items:
            if not isinstance(row,dict) or row.get(key) not in owners:
                raise ValueError('本次调整找不到目标单')
            code=owners[row[key]]
            if row.get('plan',code)!=code:
                raise ValueError('调整范围与所属计划不符')
            grouped[code,kind].append(row)
    log=dict(source=source,original_orders=list(orders),patches=[],decisions=[],links=links,
             errors=[],blocked=[],missing_required=[],required=[],prepared=[],active_orders=[])
    for p in trial['plans']:
        code=p['plan']
        original=deepcopy(p)
        original['tick']=trial['tick']
        if 'link_roles' in trial and 'link_roles' not in original:
            original['link_roles']=deepcopy(trial['link_roles'])
        saved=_briefing_steps(original)
        log['decisions']+=_decide(original,grouped[code,'decision'],True)
        local={o['id']:o for o in original['orders']}
        for row in grouped[code,'link']:
            if not {'order','at','node','target'}<=row.keys() or row.keys()-{'order','at','node','target','plan'}:
                raise ValueError('请给出 target、order、at 和 node')
            target=local[row['target']]
            dep={field:row[field] for field in ('order','at','node')}
            if dep in target.setdefault('requires',[]):
                raise ValueError('与已有搭接重复')
            target['requires'].append(dep)
        checked=inspect_plan(original,grouped[code,'patch'])
        for (i,j),step in saved.items():
            seq=checked['data']['orders'][i]['steps']
            seq[j]=dict(step,minutes=seq[j]['minutes'])
        _missing_operational_fields(checked)
        for field in ['errors','patches']:
            log[field].extend(dict(x,plan=code) for x in checked[field])
        for field in ['blocked','missing_required','required']:
            log[field].extend(checked[field])
        good=set(checked['ready'])
        p['orders']=[o for o in checked['data']['orders'] if o['id'] in good]
        if 'mutex' in p:
            p['mutex']=[pair for pair in p['mutex'] if not set(pair).intersection(local.keys()-good)]
    active=engine86.prepare(engine86.normalize(trial),completed=log['prepared'])[0]
    log['active_orders']=sorted(active)
    log['isolated']=sorted({r['order'] for r in log['errors']}|set(log['blocked']))
    if active:
        result=engine86.solve(trial,seconds=seconds,**kwargs)
        done=result['status']=='feasible'
    else:
        done=bool(log['prepared'])
        result=dict(status='prepared' if done else 'review',options=[],choices={})
    log.update(trial=trial,trial_result=result,complete=bool(orders) and done and not log['isolated']
               and not log['missing_required'])
    log['status']='review' if log['isolated'] or log['missing_required'] else result['status']
    if log['missing_required']:
        log['message']='必做范围存在缺失或受阻，不能判断整批按期。请点检员核对异常与前置单。'
    elif log['isolated']:
        log['message']='已隔离异常，结果仅代表本次正常委托单。'
    elif done:
        log['message']='本次副本已核实，未写回原始计划或标准。'
    else:
        log['message']='未得到完整试排方案。'
    return log
