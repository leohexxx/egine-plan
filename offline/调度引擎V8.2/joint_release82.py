"""Conservative reductions with every joint order, slot and resumption frozen.

Transfer a person's entire work to one already active, fully briefed colleague.
The reduced roster never adds names to a briefing. Each accepted candidate
must survive the original joint verifier with all external events intact.
"""
from __future__ import annotations

import base82
from collections import Counter, defaultdict
from copy import deepcopy
from math import isfinite
from time import perf_counter

import adaptive
from hybrid import fingerprint, ERR
from planner.qualification import qualified
from planner.timeline import _calendars
from release82 import contract, checked, people


def _attending(q):
    return people(q['rows']) | {w for meeting in q['briefings'] for w in meeting['workers']}


def _index(q):
    tasks = defaultdict(list)
    meetings = defaultdict(set)
    for r in q['rows']:
        for trade, crew in r['crew'].items():
            for w in crew:
                tasks[w].append((r['begin'],r['finish'],trade))
    for idx,meeting in enumerate(q['briefings']):
        for w in meeting['workers']:
            meetings[w].add(idx)
    return tasks,meetings


def _screen(w, work, other, needs, attended):
    if not needs.issubset(attended):
        return False
    for a,b,trade in work:
        if not qualified(w,trade,a,b):
            return False
        if any(a<z and y<b for y,z,_ in other):
            return False
        if any(a<z and y<b for y,z in w.get('unavailable',[])):
            return False
        if 'available' in w and not any(y<=a and b<=z for y,z in w['available']):
            return False
    return True


def _merge(d, base, q, source, target, scope):
    rows=[]
    for row in q['rows']:
        crew = {trade:[target if k==source else k for k in names]
                for trade,names in row['crew'].items()}
        rows.append(dict(row,crew=crew))
    talks = [dict(r,workers=[k for k in r['workers'] if k!=source]) for r in q['briefings']]
    result=checked(d,base,rows,talks=talks,scope=scope)
    if result['resume']!=base['resume']:
        raise ValueError('复机时点改变')
    if _attending(result)!=_attending(q)-{source}:
        raise ValueError('参会或施工名单变化超出替换范围')
    return result


def _eligible(w,plans):
    if 'normal' not in w and 'shifts' not in w:
        return False
    if not w.get('trades'):
        return False
    for _,normal,overtime,dt in _calendars(w):
        for a,b in [(a+dt,b+dt) for a,b in normal]+list(overtime):
            for start,finish in plans:
                for y,z in w.get('available',[(a,b)]):
                    if max(start,a,y)<min(finish,b,z):
                        return True
    return False


def _lower_bound(q):
    # Current briefing numbers may shrink; only fixed construction slots certify a floor.
    diff=Counter()
    for row in q['rows']:
        count=sum(len(team) for team in row['crew'].values())
        diff[row['begin']]+=count
        diff[row['finish']]-=count
    active=high=0
    for _,n in sorted(diff.items()):
        active+=n
        high=max(high,active)
    return high


def _exclusions(d):
    # Even earlier work can constrain rest. Avoid claiming any such worker is transferable.
    exclude={e['worker'] for e in d.get('events',[])}
    exclude.update(w['id'] for w in d['workers'] if w.get('busy') or w.get('unavailable'))
    return exclude


def analyze(data,choice,*,seconds=10,seed=113,scope='company',allocated=None):
    start=perf_counter()
    if type(seconds) not in (float,int) or not isfinite(seconds) or not 0<seconds<=86400:
        raise ValueError('秒限必须为正且不超过一天')
    if scope not in ('unit','company') or type(seed) is not int:
        raise ValueError('单位范围或种子不符')
    stamp=fingerprint([data,choice])
    if not data.get('plans') or not data.get('rules') or choice.get('hours_checked') is False:
        raise ValueError('缺联合计划、工时规则或原班表工时未核')
    d=adaptive.context(data)
    if d.get('resource_mode','off')=='off' and (d.get('resources') or
            any(s.get('resource_needs') for p in d['plans'] for o in p['orders'] for s in o['steps'])):
        raise ValueError('存在设备条件却未启用核验')
    base=contract(d,deepcopy(choice),scope)
    old=_attending(base)
    workers={w['id']:w for w in d['workers']}
    if len(workers)!=len(d['workers']):
        raise ValueError('重复人员编号')
    if any(workers[k].get('reserve') or workers[k].get('simulated') for k in old):
        raise ValueError('不能将专门保驾或模拟人员计为可调人员')
    if any('normal' not in workers[k] and 'shifts' not in workers[k] for k in old):
        raise ValueError('原班表缺正常班次，不能确认加班与休息')
    excluded=_exclusions(d)
    spans=[(p['begin']+p['delivery'],base['resume'][p['plan']]-p['restart']) for p in d['plans']]
    potential={k for k,w in workers.items() if k not in excluded and not w.get('reserve')
               and not w.get('simulated') and _eligible(w,spans)}
    allowed=old|potential
    if allocated is None:
        roster=allowed
    else:
        requested=set(allocated)
        if not old<=requested or not requested<=set(workers):
            raise ValueError('核实名册漏派工或含未知人员')
        roster=requested & allowed
    # Excluded participants remain counted as retained, never as available for release.
    lower=_lower_bound(base)
    attempts=0
    deadline=start+seconds
    q=base
    moves=[]
    reasons=Counter()
    stop='local_end'
    tasks,talks=_index(q)
    loads={k:sum(b-a for a,b,_ in tasks[k]) for k in old}
    for source in sorted(old-excluded,key=lambda k:(loads[k],k)):
        if perf_counter()>=deadline:
            stop='deadline'
            break
        if len(loads)<=lower:
            stop='bound'
            break
        for target in sorted(set(loads)-{source}-excluded,key=lambda k:(-loads[k],k)):
            if perf_counter()>=deadline:
                stop='deadline'
                break
            if not _screen(workers[target],tasks[source],tasks[target],talks[source],talks[target]):
                continue
            attempts+=1
            try:
                candidate=_merge(d,base,q,source,target,scope)
            except ERR as exc:
                reasons[str(exc)[:140]]+=1
                continue
            if perf_counter()>=deadline:
                stop='deadline'
                break
            q=candidate
            moves.append(dict(removed=source,retained=target,minutes=loads[source]))
            loads[target]+=loads.pop(source)
            tasks[target]+=tasks.pop(source)
            break
    retained=_attending(q)
    freed=roster-retained
    if freed & excluded or retained-roster or retained!=set(loads):
        raise ValueError('人员守恒检查失败')
    # Recheck independently even when the first candidate exhausted the budget.
    q=checked(d,base,q['rows'],talks=q['briefings'],scope=scope)
    if q['resume']!=base['resume'] or q['people']!=len(retained):
        raise ValueError('最终清单、人员或机组复机不符')
    stats=dict(status=stop,algorithm='whole_worker_merge',attempts=attempts,
               moves=moves,rejected=sum(reasons.values()),examples=dict(reasons.most_common(3)))
    fixed=dict(verified=True,retained=len(retained),release=len(freed),original_unused=len(roster-old),
               removed=len(old-retained),added=0,net_new=len(old-retained),people_lb=lower,
               release_ceiling=len(roster)-lower,proven=lower==len(retained),
               retained_ids=sorted(retained),release_ids=sorted(freed),original_unused_ids=sorted(roster-old),
               removed_ids=sorted(old-retained),added_ids=[],stats=stats,result=q,
               main=dict(Counter(workers[k].get('main','未维护') for k in sorted(freed))))
    if fingerprint([data,choice])!=stamp:
        raise ValueError('源数据发生变化')
    return dict(status='verified',orders=len(base['selected']),ids=sorted(base['selected']),input=stamp,
                budget=seconds,seconds=perf_counter()-start,seed=seed,roster=len(roster),
                baseline_used=len(old),resume=base['resume'],fixed=fixed,
                protected_ids=sorted(excluded&set(workers)),outside_ids=sorted(set(workers)-roster),
                device_check=d.get('resource_mode','off'),scope=scope,
                note='联合固定时刻，整人合并并复核原机组复机与交底。未做联合调时。外部占用、不可用及保驾人员不列为可释放。释放仅指本批，跨机组借调须另核。')
