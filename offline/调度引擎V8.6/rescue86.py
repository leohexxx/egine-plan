"""Read-only emergency or daily recommendations for a verified V8.6 baseline.
Times are absolute minutes. The caller supplies the same case and optionally
request.solution, request.choice, scanned, locked, and rescue_order. Without
a baseline, a fresh plan is computed before looking for anyone.
"""
import argparse
from collections import defaultdict,Counter
from copy import deepcopy
import json
from pathlib import Path
from engine86 import solve,normalize,_metrics,return_trips,v,tl
from planner import rescue as old
from planner.qualification import certified
from planner.protection import _locked_steps,partial_locks


def _window(d,w,q,events,arrivals,item,now):
    # Rebuild routes from duties, never count old generated transfers twice.
    keep=old._retained(events,set(item['release']),now)
    start=q['begin']
    def verify(end):
        t,leave,moves=old._test(d['rules'],w,q,keep,end,now)
        if t['errors'] or t['warnings']:
            return None
        t=return_trips(t,{w['id']:w},d['rules'])
        if not t['ok'] or t['warnings'] or leave<now:
            return None
        # Existing non-released handover arrivals remain unavailable even if
        # changing the predecessor would otherwise shorten this leg.
        for e in arrivals:
            if e.get('order') not in item['release'] and e['begin']<end and leave<e['finish']:
                return None
        if not certified(w,q.get('certificates',{}).get(item['trade'],[]),start,end):
            return None
        return t
    end=item['available_until']
    if not verify(end):
        if q.get('finish') is not None:
            return None
        lo,hi=start,end
        while lo<hi:
            mid=(lo+hi+1)//2
            if verify(mid):lo=mid
            else:hi=mid-1
        end=lo
        if end<=start:return None
    clock=verify(end)
    if not clock:return None
    result=dict(item,minutes=end-start,available_until=end)
    nxt=item.get('next_task')
    if nxt:
        departure=min([nxt['depart']]+[e['begin'] for e in clock['events']
                       if e['kind']=='transfer' and e['finish']==nxt['begin']]+[
                           e['begin'] for e in arrivals if e['finish']==nxt['begin'] and e.get('order') not in item['release']])
        result['next_task']=dict(nxt,depart=departure)
    return result


def run(case,request):
    """Return a proposal only. No reservation, rescanning or mutation."""
    d=normalize(case)
    raw=dict(request)
    batch=raw.pop('solution',None)
    choice=raw.pop('choice',None)
    kind=raw.pop('kind','rescue')
    if kind not in ('daily','rescue'):raise ValueError('仅支持日修或抢修')
    now=raw.pop('now',raw.get('begin'))
    scans=raw.pop('scanned',{})
    locked=raw.pop('locked',[])
    ticket=deepcopy(raw.pop('rescue_order',None))
    if batch is None:
        if choice is not None:raise ValueError('指定班表须同时提交原求解结果')
        batch=solve(case,seconds=10)
    if batch.get('source')!=v.stamp(case) or batch.get('status')!='feasible' or batch.get('version')!='8.6':
        raise ValueError('必须提供同一输入的 V8.6 合格班表')
    if choice is None:choice=batch['choices']['fast']
    sol,=[x for x in batch['options'] if x['id']==choice]
    edges=batch.get('edges',[])
    _,clock,_=_metrics(d,deepcopy(sol['rows']),deepcopy(sol['briefings']),
                       min(batch['limit'],sol['cap']),edges,batch.get('fixed',True))
    orders={o['id']:o for p in d['plans'] for o in p['orders']}
    if (not isinstance(scans,dict) or not isinstance(locked,list) or
            (set(scans)|set(locked))-orders.keys() or any(type(k)!=bool for k in scans.values())):
        raise ValueError('扫码或锁定须使用原单号及明确状态')
    # Freeze existing locks before adding inquiry-only scan status. A positive
    # inquiry scan is a lower-priority tier, never an instruction to edit.
    for oid,sid in _locked_steps(d)|set(partial_locks(d)):
        if oid in orders:orders[oid]['locked']=True
    for oid,state in scans.items():
        o=orders[oid]
        if o.get('scanned') and not state:raise ValueError('不能撤销已有开工扫码')
        o['scanned']=state
    for oid in locked:orders[oid]['locked']=True
    for e in edges:
        if e['from']!=e['to']:
            orders[e['to']].setdefault('requires',[]).append(dict(order=e['from']))
    if ticket:
        if ticket['id'] in orders or raw.get('order',ticket['id'])!=ticket['id']:
            raise ValueError('临时工单号与原单或请求冲突')
        raw['order']=ticket['id']
        orders[ticket['id']]=ticket
    elif 'order' in raw:raise ValueError('请随请求提供抢修或日修委托单对象 rescue_order')
    raw.setdefault('allow_night',False)
    q,slots=old._request(raw,orders,strict=d.get('strict_overtime',False))
    if any(not isinstance(q.get(k),str) or not q[k].strip() for k in ('plant','unit','equipment')):
        raise ValueError('缺少厂部、机组或设备，无法核对转场')
    if type(now)!=int or now>q['begin']:raise ValueError('通知时间不能晚于到岗时间')
    if any(e.get('order') in orders for e in d.get('events',[])):
        raise ValueError('独立日修与计划委托编号冲突，请先核实')
    staff={w['id']:w for w in d['workers']}
    visits=defaultdict(list)
    arrivals=defaultdict(list)
    generated={'交底-'+str(b['plan'])+'-'+str(b['team']) for b in sol['briefings']}
    if generated & orders.keys() or any(e.get('order') in generated for e in d.get('events',[])):
        raise ValueError('交底事件号与已知任务重复')
    for e in d.get('events',[]):visits[e['worker']].append(e)
    for e in clock['events']:
        wid=e['worker']
        if e['kind']=='transfer':
            if e.get('handover'):arrivals[wid].append(e)
            if e['begin']<now<e['finish'] and e.get('order') in orders:
                orders[e['order']]['locked']=True
        elif (e['kind']=='work' and e.get('order') in orders) or (e['kind']=='briefing' and e['order'] in generated):
            visits[wid].append(e)
    for wid,w in staff.items():
        if (kind=='daily' and w.get('reserve')) or not w.get('dispatchable',True):
            w['trades']={}
        if 'shifts' in w or w.get('shift_flex'):
            info=clock['workers'][wid]
            if visits[wid]:
                # Assigned shifts and offsets must not be silently changed.
                normal=info.get('actual_normal')
                if normal is None:normal=w['shifts'][info['shift']]
                w['normal']=normal
                for key in ['shift','shifts','shift_flex']:w.pop(key,None)
    if kind=='daily':
        for o in orders.values():o['locked']=True
    args=dict(workers=list(staff.values()),orders=list(orders.values()),request=raw,
              strict_overtime=d.get('strict_overtime',False),
              events=[e for group in visits.values() for e in group],rules=d['rules'],now=now)
    old_result=old.recommend_rescue(args)
    if old_result['status']=='invalid':raise ValueError(str(old_result['errors']))
    candidates=[]
    for c in old_result['candidates']:
        wid=c['worker']
        ok=_window(d,staff[wid],q,visits[wid],arrivals[wid],c,now)
        if ok:candidates.append(ok)
    candidates.sort(key=lambda x:(x['tier'],-x['score'],-x['minutes'],x['worker'],x['trade']))
    selected,missing=old._match(slots,candidates)
    selected,cohesion=old._cooperate(slots,candidates,selected,missing,1)
    release=sorted({a for x in selected for a in x['release']})
    impact=old._impacts(orders,set(release))
    shortage=dict(Counter(x['trade'] for x in missing))
    messages=['只读试算，未占用人员或变更委托。现场需确认当前位置及未登记任务。']
    if release:messages.append('暂缓及受影响的后续委托须管理人员确认。')
    if any(x['tier']==2 for x in selected):messages.append('已扫码项目需另核现场停工条件及接替人选。')
    if shortage:messages.append('人员仍有缺口。保护必做及前置，不自动抽调。')
    if q.get('finish') is None:messages.append('时长未知，按个人截止时刻协调。')
    return dict(status='recommended' if not shortage else 'partial' if selected else 'shortage',
                kind=kind,read_only=True,write_back=False,management_required=True,delay_measured=False,
                source=batch['source'],choice=choice,begin=q['begin'],finish=q.get('finish'),
                selected=selected,candidates=candidates,shortage=shortage,unfilled=missing,
                release=release,impacted=impact,protected=old_result['protected'],
                common_until=min((x['available_until'] for x in selected),default=None) if not missing else None,
                warnings=messages,cooperation=cohesion)


if __name__=='__main__':
    p=argparse.ArgumentParser(description='V8.6 日修与抢修只读人员建议，绝对分钟')
    p.add_argument('case',type=Path)
    p.add_argument('request',type=Path)
    p.add_argument('--solution',type=Path)
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    req=v.read(args.request)
    if args.solution:req['solution']=v.read(args.solution)
    text=json.dumps(run(v.read(args.case),req),ensure_ascii=False,allow_nan=False,indent=2)
    if args.out:
        with args.out.open('x',encoding='utf8') as stream:stream.write(text+'\n')
    else:print(text)
