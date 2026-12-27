"""Read-only decision support. Relative clocks for legacy single-plan gap inputs are explicit."""
from copy import deepcopy
from engine86 import solve,normalize,prepare,v
from planner.fixed import gaps
from planner.protection import _executing

def shortage(plan,seconds=3):
    """Short-plan input with start_minute, relative crew calendars and bounded hypothetical assistance."""
    if 'plans' in plan or any(plan.get(k) for k in ('events','locks','published_rows','external','actual_rows')):
        raise ValueError('缺口分析请提供独立单计划及净日历，不能丢弃既有占用和约束')
    d=deepcopy(plan)
    if not all(k in d for k in ('rules','min_segment','start_minute','gap_options')):
        raise ValueError('需提供工时限制、最小作业段、停机起点与缺口配置')
    if any(w.get('simulated') for w in d['workers']):
        raise ValueError('原人员库不能混入模拟增援')
    d['workers']=[w for w in d['workers'] if not w.get('reserve') and w.get('dispatchable',True)]
    result=gaps(d,seconds=seconds)
    result.update(read_only=True,source=v.stamp(plan),simulated_only=True)
    for entry in result.get('tiers',[]):
        x=entry['support'].get('primary')
        if not x:
            continue
        add=set(x['support'])
        periods={w:[] for w in sorted(add)}
        for e in x['timeline']['events']:
            if e['worker'] in add:
                periods[e['worker']].append({k:e[k] for k in ('begin','finish','kind','trade','step','order') if k in e})
        entry['support']['support_intervals']=periods
    return result


def recommend(data,*,keep=(),drop=(),seconds=5,cap=None):
    """Explicit alternatives recomputed on a copy. Never change the official order book."""
    d=normalize(data)
    orders,plans,steps,required,defects,_,_=prepare(d)
    if defects:
        return dict(status='review',issues=defects,read_only=True)
    def closure(ids):
        out=set(ids)
        stack=list(out)
        while stack:
            for dep in orders[stack.pop()].get('requires',[]):
                if dep['order'] not in out:
                    stack.append(dep['order'])
                    out.add(dep['order'])
        return out
    keep=set(keep)
    removed=set(drop)
    if not (keep|removed)<=orders.keys():
        raise ValueError('指定工单不在本次清单')
    required=closure(required|keep|{r['order'] for r in d.get('published_rows',[])})
    for k in orders:
        if removed&closure([k]):
            removed.add(k)
    if removed&required:
        raise ValueError('必做、已下发或指定保留工单及前置不能取消')
    for p in d['plans']:
        p['orders']=[o for o in p['orders'] if o['id'] not in removed]
        for o in p['orders']:
            if o['id'] in keep:
                o['priority']='P0'
        p['mutex']=[[a,b] for a,b in p.get('mutex',[]) if not removed&{a,b}]
    result=solve(d,mode='shift',fixed=False,seconds=seconds,cap=cap)
    out=dict(status=result['status'],read_only=True,source=v.stamp(data),choices=result['choices'],
             alternatives=sorted(set(orders)-required),required=sorted(required),explicit_drop=sorted(removed),trial=result)
    if result['options']:
        top=next(r for r in result['options'] if r['id']==result['choices']['fast'])
        selected={r['order'] for r in top['rows']}
        v.require(required<=selected and not selected&removed,'候选违反选单要求')
        out.update(selected=sorted(selected),suggested=sorted(set(orders)-selected),management_confirmation=True)
    return out


def coordinate(data,*,offsets,seconds=10,cap=None):
    """Evaluate one-plan changes after trying the original window, with no write-back."""
    d=deepcopy(data)
    base=recommend(d,seconds=seconds,cap=cap)
    out=dict(original=base,write_back=False,approval_required=True,options=[],skipped=[])
    if base['status']!='unknown':
        return out
    plans={p['plan']:p for p in d['plans']}
    if set(offsets)-plans.keys():
        raise ValueError('候选机组不存在')
    for pid,changes in offsets.items():
        plan=plans[pid]
        for dt in dict.fromkeys(changes):
            if type(dt)!=int or not dt or dt%d['tick']:
                raise ValueError('调整量按非零时间步长录入')
            p=deepcopy(plan)
            p['begin']+=dt
            ranges=p.get('allowed_windows')
            if (p.get('immovable') or p.get('locked') or p['begin']<0 or
                    ranges is not None and not any(a<=p['begin'] and p['begin']+p['window']<=b for a,b in ranges)):
                out['skipped'].append([pid,dt,'明确限制'])
                continue
            trial=deepcopy(d)
            trial['plans']=[p if z['plan']==pid else z for z in trial['plans']]
            result=recommend(trial,seconds=seconds,cap=cap)
            if result['status']!='feasible':
                out['skipped'].append([pid,dt,result['status']])
                continue
            out['options'].append(dict(plan=pid,begin=p['begin'],offset=dt,protected=bool(p.get('key_unit')),proposal=result))
    out['options'].sort(key=lambda a:(a['protected'],len(a['proposal']['suggested']),abs(a['offset']),a['plan']))
    return out


def support(data, *, original,seconds=10,cap=None):
    """Hold the donor's submitted schedule first. Then allow internal work to move inside its window."""
    d=deepcopy(data)
    if not original or _executing(d) or d.get('published_rows'):
        raise ValueError('仅接受一份未开工的调出方基准安排')
    orders,_,steps,*_=prepare(normalize(d))
    included={r['order'] for r in original}
    if set((x['order'],x['step']) for x in original)!={k for k in steps if k[0] in included}:
        raise ValueError('调出方原安排不完整')
    locked=[dict(r,lock_time=True,lock_workers=True) for r in original]
    held=solve(dict(d,published_rows=locked,stage='issued'),mode='shift',seconds=seconds,cap=cap)
    flexible=solve(dict(d,published_rows=deepcopy(original),stage='issued'),mode='shift',seconds=seconds,cap=cap)
    return dict(source=v.stamp(data),read_only=True,direct=held,internal=flexible,
                preferred='direct' if held['options'] else 'internal' if flexible['options'] else 'review')


def repair(data, *, previous, roster, seconds=10, cap=None):
    """Try preserving unchanged operations. Never override published or actual facts."""
    from engine86 import audit
    if any(s.get(k) for s in (data,previous) for k in ('published_rows','locks','issued','stage','actual_rows')):
        raise ValueError('已有下发或锁定时不能自动覆盖基准')
    audit(previous,roster['rows'],roster['briefings'])
    def index(d):
        return {o['id']:(o,{k:v for k,v in p.items() if k!='orders'}) for p in d['plans'] for o in p['orders']}
    old,new=index(previous),index(data)
    keep={k for k in old if k in new and new[k]==old[k]}
    pinned=[dict(r,lock_time=True,lock_workers=True) for r in roster['rows'] if r['order'] in keep]
    out=dict(source=v.stamp(data),read_only=True,attempted=sorted(keep))
    if pinned:
        check=solve(dict(data,published_rows=pinned),mode='shift',seconds=seconds/2,cap=cap)
        if check['options']:
            for r in check['options']:
                audit(data,r['rows'],r['briefings'],cap)
            out.update(strategy='保留未变安排',reused=sorted(keep),trial=check)
            return out
    out.update(strategy='重新计算',reused=[],trial=solve(data,mode='shift',seconds=seconds/2 if pinned else seconds,cap=cap))
    return out


def interruption(data,*,assignment,max_extension,seconds=4,scanned=()):
    """Only measure a *specified* emergency draw on one not-yet-started plan.
    Treat people and intervals as locked facts in a shadow calendar. Never authorize a draw.
    """
    from planner.qualification import qualified
    if len(data['plans'])!=1 or not assignment or type(max_extension)!=int or max_extension<0:
        raise ValueError('请给定一个计划、拟抽调人员和非负延长上限')
    if _executing(data) or scanned or data.get('published_rows') or data.get('locks') or data.get('stage')=='issued':
        return dict(status='review',management_confirmation=True,read_only=True,reason='下发、锁定或开工后仅允许现场核实')
    d=deepcopy(data)
    p=d['plans'][0]
    cutoff=p['begin']+p['window']
    people={w['id']:w for w in d['workers']}
    orders={o['id']:o for o in p['orders']}
    for e in assignment:
        w=people[e['worker']]
        if (not w.get('dispatchable',True) or not qualified(w,e['trade'],e['begin'],e['finish'])
            or e.get('order') in orders or not all(e.get(k) for k in ('plant','unit','equipment','order','step'))
            or e['finish']<=e['begin']):
            raise ValueError('指定的抢修占用缺少有效人员资格、作业地点或时段')
        d.setdefault('events',[]).append(dict(e,kind='work',locked=True,category='抢修'))
    # Never enlarge a confirmed hard window. Only drop P2 with all required predecessors retained.
    keep=[o for o in orders if orders[o]['priority']!='P2']
    out=dict(source=v.stamp(data),management_confirmation=True,read_only=True,status='unknown',extension=None)
    old=recommend(data,keep=keep,seconds=seconds)
    if old['status']!='feasible':
        return dict(out,reason='原案无法验证，不判定新增影响')
    for delta in range(0,max_extension+1,d['tick']):
        p['window']=cutoff+delta-p['begin']
        z=recommend(d,keep=keep,seconds=seconds)
        if z['status']=='feasible':
            return dict(out,status='proposal',extension=delta,proposal=z)
    return dict(out,reason='给定调整范围内未找到完整保护方案')
