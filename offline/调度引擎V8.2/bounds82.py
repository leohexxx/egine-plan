"""V8.2 read-only bounds. No bound is a promised completion date."""
from collections import Counter, defaultdict
from fractions import Fraction
from graphlib import TopologicalSorter
from itertools import combinations
from math import isfinite
import base82
from planner.calendar_policy import apply_calendars
from planner.resources import ResourceLedger

LEVELS = ('接近下界', '提醒', '重点分析', '专项复核', '管理组审查')


def classify(actual, bound, *, complete=True, unit='分钟', bound_unit=None):
    """Compare integers before displaying a ratio. An unexplained gap is not a saving."""
    def pending(reason):
        return dict(level='待核', reason=reason, ratio=None, gap=None, unit=unit)
    if not complete:
        return pending('未完成指定清单')
    if bound_unit is not None and bound_unit != unit:
        return pending('单位不同')
    if type(bound) is not int or bound <= 0:
        return pending('没有有效正下界')
    if type(actual) is not int or actual < 0:
        return pending('缺少可比工期')
    if actual < bound:
        return pending('工期小于有效下界，请复核数据或推导')
    r = Fraction(actual, bound)
    level = sum(r > threshold for threshold in (Fraction(6, 5), Fraction(3, 2), 2, 3))
    return dict(level=LEVELS[level], ratio=float(r), gap=actual-bound, unit=unit)


def _alerts(actual, labor, combined, complete, unit='分钟'):
    return {k: classify(actual, n, complete=complete, unit=unit)
            for k, n in [('labor', labor), ('combined', combined)]}


def _merge(slots):
    result = []
    for a, b in sorted(tuple(s) for s in slots):
        if a >= b:
            continue
        if not result or a > result[-1][1]:
            result.append((a,b))
        else:
            result[-1] = result[-1][0], max(result[-1][1],b)
    return result


def _clip(slots, windows):
    return _merge((max(a,x), min(b,y)) for a,b in slots for x,y in windows)


def _remove(slots, blocked):
    for s,t in _merge(blocked):
        slots = [(a,b) for x,y in slots for a,b in ((x,min(y,s)),(max(x,t),y)) if a<b]
    return slots


def _supply(people, demand, origin):
    """One person contributes at most one minute per minute, even with multiple roles."""
    deltas = Counter()
    for periods in people:
        for start,end in _merge(periods):
            deltas[start] += 1
            deltas[end] -= 1
    previous, total, count = origin, 0, 0
    hit = 0 if demand == 0 else None
    for t, change in sorted(deltas.items()):
        previous_total = total
        total += (t - previous) * count
        if hit is None and total >= demand and count:
            hit = previous - origin + (demand-previous_total+count-1)//count
        previous = t
        count += change
    return dict(demand=demand, supply=total, minutes=hit, shortage=max(0, demand-total))


def _worker_hours(data, joint, windows, notes):
    result = {}
    blocked = defaultdict(list)
    for ev in data.get('events', []):
        if ev.get('kind') == 'busy' or ev.get('locked'):
            blocked[ev['worker']].append((ev['begin'], ev['finish']))
    for w in data.get('workers', []):
        if w.get('reserve'):
            continue
        wid = w['id']
        if wid in result:
            raise ValueError('名册人员重复 '+str(wid))
        allowed = w.get('available')
        if joint or data.get('strict_overtime'):
            # The envelope includes every permitted alternative shift and overtime.
            shifts = w.get('shifts', {'normal': w.get('normal', allowed)})
            flex = w.get('shift_flex', {})
            regular = [(a-flex.get('earlier',0), b+flex.get('later',0))
                       for name, periods in shifts.items() if w.get('shift') in (None,name)
                       for a,b in (periods or [])]
            if regular or w.get('overtime'):
                options = _merge(regular+list(w.get('overtime', [])))
                allowed = options if allowed is None else _clip(options, allowed)
        if allowed is None:
            notes.add('部分人员可用日历缺失，人员供给按整个净窗放宽')
            allowed = windows
        excluded = list(w.get('unavailable', [])) + blocked[wid]
        if not joint:
            excluded.extend(w.get('busy', []))
        result[wid] = w, _remove(_clip(allowed, windows), excluded)
    return list(result.values())


def _demand(orders):
    demands = Counter()
    for order in orders:
        for s in order['steps']:
            if (s.get('pre_completed') or order.get('pre_completed')
                    or s.get('kind') in ('briefing', 'wait', 'preparation', 'prepare')):
                continue
            for role, count in s.get('crew', {}).items():
                certs = tuple(sorted(set(s.get('certificates', {}).get(role, [])) |
                                     set(order.get('certificates', {}).get(role, []))))
                grade, high = s.get('grades', {}).get(role, [0,0])
                if not (0 <= high <= count):
                    raise ValueError('等级人数与岗位人数不符')
                if high:
                    demands[role,grade,certs] += high * s['minutes']
                if count > high:
                    demands[role,0,certs] += (count-high) * s['minutes']
    return demands


def _person_bounds(data, orders, joint, windows, origin, notes):
    demand = _demand(orders)
    roster = _worker_hours(data, joint, windows, notes)
    overall = _supply((periods for _,periods in roster), sum(demand.values()), origin)
    if not roster:
        notes.add('名册缺失或无可调人员，请核对可用资源')
        overall.update(shortage=None, supply=None)
    kinds = sorted(demand)
    if not demand or not roster:
        return overall, []
    # Necessary cuts over disjoint role demands. Every cut unions each person's
    # eligible intervals, including simultaneous qualifications or overlapping shifts.
    eligible = {}
    for role, grade, certs in kinds:
        slots = {}
        for w, available in roster:
            if role not in w.get('trades',{}) or w['trades'][role] < grade:
                continue
            periods = available
            if role in w.get('validity',{}):
                periods = _clip(periods, w['validity'][role])
            for name in certs:
                periods = _clip(periods, w.get('certificates',{}).get(name,[]))
            if periods:
                slots[w['id']] = periods
        eligible[role,grade,certs] = slots
    cuts = {(k,) for k in kinds}
    cuts.add(tuple(kinds))
    cuts.update(tuple(k for k in kinds if k[0] == role and k[1] >= minimum)
                for role,minimum,_ in kinds)
    if len(kinds) <= 12:
        cuts.update(combinations(kinds,2))
    result = []
    for subset in sorted(cuts):
        slots = defaultdict(list)
        for k in subset:
            for wid, free in eligible[k].items():
                slots[wid].extend(free)
        result.append(dict(roles=[dict(trade=t, minimum=g, certificates=list(c)) for t,g,c in subset],
                           people=len(slots),
                           **_supply(slots.values(), sum(demand[k] for k in subset), origin)))
    return overall, result


def _equipment(data, plan, ids, start, end, notes):
    if data.get('resource_mode','off') == 'off':
        notes.add('共享设备未核，未据此承诺工期')
        return None
    ledger = ResourceLedger(data)
    if ledger.missing or ledger.conflicts:
        notes.add('设备日历、需求或已有占用待核')
        return None
    booked = defaultdict(list)
    for rid, entry in ledger.bookings:
        booked[rid].append(entry[:2])
    workload = Counter()
    for o in plan['orders']:
        if o['id'] in ids:
            for step in o['steps']:
                for rid,pool,n,_,_ in ledger.needs.get((o['id'],step['id']),[]):
                    workload['pool',pool] += n*step['minutes']
                    if rid:
                        workload['asset',rid] += n*step['minutes']
    result = []
    for (kind, name), amount in sorted(workload.items()):
        calendars = []
        for rid in ledger.pools[name] if kind=='pool' else [name]:
            _, units, _, free = ledger.items[rid]
            if '*' in units or plan.get('unit') in units or not plan.get('unit'):
                calendars.append(_remove(_clip(free,[(start,end)]), booked[rid]))
        result.append(dict(kind=kind, name=name, **_supply(calendars, amount, start)))
    return result


def _timing(plan):
    origin = plan.get('begin',0)
    delivery = 0 if plan.get('delivery_in_standard') else plan.get('delivery',0)
    restart = 0 if plan.get('restart_in_standard') else plan.get('restart',0)
    return origin, origin+delivery, origin+plan['window']-restart, restart


def _network(plans, ids, temporary):
    """Earliest absolute ends on the input clock. Local lengths exclude idle releases and briefings."""
    incoming = defaultdict(set)
    records, local, all_deps = {}, {}, {}
    for p in plans:
        _, start, _, _ = _timing(p)
        for o in p['orders']:
            k = o['id']
            if k not in ids:
                continue
            marked = next((s for s in o['steps'] if s.get('kind')=='briefing'),None)
            briefing = (marked.get('minutes',30) if marked else
                        o.get('briefing',30 if o.get('has_briefing') else 0))
            if temporary:
                briefing = 0
            for step in o['steps']:
                name = k,step['id']
                if name in records:
                    raise ValueError('重复工序 '+str(name))
                records[name] = o,step,start,briefing
                incoming[k,step['end']].add(name)
                incoming[k,'final'].add(name)
    for name,(o,step,_,_) in records.items():
        local[name] = set(incoming[o['id'],step['start']])
        all_deps[name] = set(local[name])
        for dep in o.get('requires',[]):
            if dep['at'] != step['start']:
                continue
            key = dep['order'], dep['node']
            if not incoming[key]:
                raise ValueError('前置节点缺失 '+str(key))
            all_deps[name].update(incoming[key])
    ends, occupied, conflicts = {}, {}, []
    critical = {}
    for key in TopologicalSorter(all_deps).static_order():
        o,step,start,briefing = records[key]
        skip = o.get('pre_completed') or step.get('pre_completed')
        explicit = step.get('kind') == 'briefing'
        duration = 0 if skip else briefing if explicit else step['minutes']
        release = start + (briefing if step.get('crew') and not explicit else 0)
        early = max(release, step.get('earliest',start)) if not skip else start
        prev = max(all_deps[key],key=lambda k:(ends[k],str(k)),default=None)
        if prev and ends[prev] > early:
            early = ends[prev]
            critical[key] = prev
        ends[key] = early+duration
        if not skip and 'latest_finish' in step and ends[key]>step['latest_finish']:
            conflicts.append(dict(order=key[0], step=key[1], earliest_finish=ends[key], limit=step['latest_finish']))
        occupied[key] = (0 if explicit else duration)+max((occupied[k] for k in local[key]),default=0)
    finish, lengths, last = {}, defaultdict(int), {}
    for key, end in ends.items():
        k = key[0]
        lengths[k] = max(lengths[k],occupied[key])
        if k not in finish or end > finish[k]:
            finish[k], last[k] = end, key
    return finish, lengths, last, critical, conflicts


def _exclusive(plan, ids, lengths, window):
    pairs, singles = [], {k for k in ids if lengths[k] > window}
    for x,y in plan.get('mutex',[]):
        if x in ids and y in ids:
            n = lengths[x]+lengths[y]
            pairs.append(dict(left=x,right=y,left_minutes=lengths[x],right_minutes=lengths[y],
                              minutes=n,gap=max(0,n-window)))
    # Any matching proves an upper bound. A count over overlapping pairs is unsound.
    independent, taken = [], set(singles)
    for p in sorted(pairs,key=lambda z:(-z['minutes'],z['left'],z['right'])):
        x,y = p['left'],p['right']
        if p['gap'] and x not in taken and y not in taken:
            taken.update((x,y))
            independent.append([x,y])
    return dict(minutes=max((q['minutes'] for q in pairs),default=0), pairs=pairs, independent=independent,
                impossible=sorted(singles), max_orders=len(ids)-len(independent)-len(singles))

def _plan(data, plan, orders, network, row_ends, complete, notes):
    origin, start, end, restart = _timing(plan)
    window = end-start
    if window < 0:
        raise ValueError('预留时间大于停机窗口')
    finish, lengths, last, critical, conflicts = network
    ids = {o['id'] for o in orders}
    path = []
    k = max(sorted(ids),key=lambda k: finish[k])
    tip = last[k]
    while tip:
        path.append(list(tip))
        tip = critical.get(tip)
    labor, trades = _person_bounds(data,orders,'plans' in data,[(start,end)],start,notes)
    assets = _equipment(data, plan, ids, start, end, notes)
    mutex = _exclusive(plan,ids,lengths,window)
    net_chain = max(0,finish[k]-start)
    lower = dict(chain=net_chain, mutex=mutex['minutes'], labor=labor['minutes'],
                 trades=max((z['minutes'] for z in trades if z['minutes'] is not None),default=None),
                 resources=max((z['minutes'] for z in assets or [] if z['minutes'] is not None),default=None))
    strict = max(n for n in lower.values() if n is not None)
    deficient = [z for z in [labor,*trades,*(assets or [])] if z['shortage']]
    if deficient:
        notes.add('可用日历无法覆盖需求，不假设延窗后的可用时段')
    reserve = start-origin+restart
    actual = max(row_ends[i] for i in ids)-origin+restart if complete else None
    return dict(plan=plan.get('plan'), begin=origin, window=plan['window'], delivery=start-origin,
                restart=restart, net_window=window, actual=actual, count=len(ids), work=labor['demand'],
                labor=None if not labor['demand'] or labor['minutes'] is None else reserve+labor['minutes'],
                combined=reserve+strict, net_lower=lower, net_combined=strict,
                bottlenecks=[name for name,t in lower.items() if t==strict],
                critical_path=path[::-1], mutex=mutex, max_orders=mutex['max_orders'],
                window_shortage=max(0,strict-window) if strict>window or not deficient else None,
                staff=labor, trades=trades, resources=assets, insufficient=bool(deficient),
                window_conflicts=[z for z in conflicts if z['order'] in ids])


def _scope(data, plans, ids, rows, completed, notes):
    covered = ids & completed
    complete = bool(ids) and ids == covered
    row_ends = {oid:max(r['finish'] for r in rows[oid]) for oid in covered}
    temporary = data.get('temporary_transfers') or any(p.get('temporary_transfers') for p in plans)
    network = _network(plans,ids,temporary)
    parts, windows, all_orders = [], [], []
    for p in plans:
        orders = [o for o in p['orders'] if o['id'] in ids]
        if not orders:
            continue
        all_orders.extend(orders)
        _,a,b,_ = _timing(p)
        windows.append((a,b))
        parts.append(_plan(data,p,orders,network,row_ends,all(o['id'] in covered for o in orders),notes))
    def total(key):
        return sum(p[key] for p in parts) if parts and all(p[key] is not None for p in parts) else None
    labor, bound, actual = total('labor'), total('combined'), total('actual')
    deficit = any(p['insufficient'] or p['window_conflicts'] or p['window_shortage'] for p in parts)
    span, span_lower, span_labor = None,None,None
    if parts:
        start = min(p['begin'] for p in parts)
        span_lower = max(p['begin']+p['combined'] for p in parts)-start
        if complete:
            span = max(p['begin']+p['actual'] for p in parts)-start
        if len(parts)>1:
            # A second, single-roster cut over the union of all plan windows
            # can only constrain the calendar span, not the stopping-time sum.
            capacity, cuts = _person_bounds(data,all_orders,True,_merge(windows),start,notes)
            restore = min(p['restart'] for p in parts)
            if capacity['minutes'] is not None:
                span_labor = capacity['minutes']+restore
            span_lower = max([span_lower]+[z['minutes']+restore for z in [capacity,*cuts]
                                          if z['minutes'] is not None])
            if any(z['shortage'] for z in [capacity,*cuts]):
                notes.add('合并日历去重后，全公司可用产能不足')
                deficit = True
        else:
            span_labor = labor
    amount = sum(p['work'] for p in parts)
    planned = sum(_demand(o for o in all_orders if o['id'] in covered).values())
    state = '完成' if complete else '未完成' if ids else '无清单'
    return dict(count=len(ids), ids=sorted(ids), complete=complete, status=state,
                work=amount, scheduled_work=planned, missing_work=amount-planned,
                scheduled=sorted(covered), missing=sorted(ids-covered), max_orders=total('max_orders'),
                actual=actual, labor=labor, combined=bound, insufficient=deficit,
                alerts=_alerts(actual,labor,bound,complete), plans=parts, span=span, span_labor=span_labor,
                span_combined=span_lower, span_alerts=_alerts(span,span_labor,span_lower,complete))


def _analyze(data, choice):
    joint = 'plans' in data
    plans = data.get('plans',[data])
    orders = {o['id']:o for p in plans for o in p['orders']}
    if len(orders) != sum(len(p['orders']) for p in plans):
        raise ValueError('跨计划委托号重复')
    declared = choice.get('required',[])
    required = {k for k,o in orders.items() if o['priority']=='P0'}
    if not isinstance(declared,int):
        required.update(declared)
    todo = list(required)
    while todo:
        extra = {q['order'] for q in orders[todo.pop()].get('requires',[])}-required
        required.update(extra)
        todo.extend(extra)
    if isinstance(declared,int) and len(required)!=declared:
        raise ValueError('原班表必做及前置单数与当前输入不一致')
    rows = defaultdict(list)
    records = {(o['id'],s['id']):s for o in orders.values() for s in o['steps']}
    assignments = defaultdict(list)
    events = Counter()
    for r in choice.get('rows',[]):
        if r['order'] not in orders or r['finish']<=r['begin']:
            raise ValueError('施工行缺失委托或时刻错误')
        step = records[r['order'],r['step']]
        allocated = r.get('crew',{})
        needed = {} if step.get('kind')=='wait' else step.get('crew',{})
        if {t:len(members) for t,members in allocated.items()} != needed:
            raise ValueError('班表岗位人数与维标不符')
        for team in allocated.values():
            for worker in team:
                assignments[worker].append((r['begin'],r['finish']))
        rows[r['order']].append(r)
        events[r['order'],r['step']] += r['finish']-r['begin']
    for worker, periods in assignments.items():
        ordered = sorted(periods)
        if any(y>x for (_,y),(x,_) in zip(ordered,ordered[1:])):
            raise ValueError('施工期间同一人员重复占用 '+str(worker))
    complete = {k for k in rows if all(events[k,s['id']]==s['minutes'] for s in orders[k]['steps']
                if s.get('kind')!='briefing' and not s.get('pre_completed'))}
    selected = set(choice.get('selected',rows.keys()))
    if selected != set(rows) or complete != selected:
        raise ValueError('入选清单与工序时长或施工明细不一致')
    notes = set()
    if not choice.get('hours_checked',False):
        notes.add('需另核原方案个人工时，诊断不能替代排班验收')
    if not rows:
        notes.add('未取得班表，仅检查清单必要条件')
    if joint:
        notes.add('联合主指标按机组停机时长求和，各机组放宽为可独享全名册。另报跨机组跨度及去重人员供给下界')
    if any(p.get('actual_rows') for p in [data,*plans]):
        notes.add('含实绩，须另核已完和剩余量，当前仅为输入清单的计划口径')
    day_size = data.get('standard_day_minutes',480)
    if type(day_size) is not int or day_size<=0:
        raise ValueError('标准工日分钟数无效')
    cache = {}
    for name,ids in [('full',set(orders)), ('required',required), ('selected',selected)]:
        report = _scope(data,plans,ids,rows,complete,notes)
        report['standard_workdays'] = report['work']/day_size
        cache[name] = report
    comparison = None
    reported = data.get('reported_workdays')
    if reported is not None:
        if type(reported) not in (int, float) or not isfinite(reported) or reported<0:
            notes.add('外部填报工日无效，未作差异比较')
        else:
            comparison = dict(reported=reported, source=data.get('reported_source','外部填报'),
                              standard=cache['full']['standard_workdays'],
                              difference_days=reported-cache['full']['standard_workdays'])
    return dict(joint=joint, status='已核算' if rows else '仅下界', notes=sorted(notes),
                clock='联合绝对分钟' if joint else '单计划相对分钟',
                origin=0 if joint else data.get('start_minute'), day_minutes=day_size,
                reported_comparison=comparison, unit='各机组停机分钟之和' if joint else '停机分钟', **cache)


def analyze(data, choice):
    """Analyze normalized, previously checked V8.1 rows. Never edit input or infer completion from counts."""
    try:
        return _analyze(apply_calendars(data),choice or {})
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        empty = dict(ids=[], count=None, complete=False, status='待核', work=None, plans=[], max_orders=None,
                     actual=None, labor=None, combined=None, span=None, alerts=_alerts(None,None,None,False))
        return dict(joint='plans' in data,status='待核',notes=[str(exc)], full=empty, required=empty, selected=empty)

def day_analysis(jobs, skills, calendar, *, faces=None, rows=(), day_minutes=480):
    """Full-shift tasks on consecutive *working* days. A limited model for witnessed comparisons.

    jobs = [{id, crew: {role: count}, after: [predecessor ids]}].
    skills maps personnel ids to their trades. Each calendar entry lists the staff
    actually reserved for that working day. No overtime or fractional shifts.
    """
    if type(day_minutes) is not int or day_minutes <= 0:
        raise ValueError('每个工作日的标准分钟数须为正整数')
    if faces is not None and (type(faces) is not int or faces <= 0):
        raise ValueError('作业面数量须为正整数')
    tasks = {x['id']:x for x in jobs}
    if not tasks or len(tasks) != len(jobs):
        raise ValueError('须提供不重复的单号')
    pool = [set(day) for day in calendar]
    if any(not p.issubset(skills) for p in pool):
        raise ValueError('日历含未知人员')
    demands = Counter()
    links = {}
    for name,job in tasks.items():
        links[name] = set(job.get('after',[]))
        if not links[name].issubset(tasks):
            raise ValueError('未知前置项目')
        if not job['crew'] or any(type(v) is not int or v <= 0 for v in job['crew'].values()):
            raise ValueError('每个整班任务须有有效岗位人数')
        demands.update(job['crew'])
    ends = {}
    for name in TopologicalSorter(links).static_order():
        ends[name] = 1+max((ends[k] for k in links[name]),default=0)
    need = sum(demands.values())

    def cover(volume, eligible):
        for i,day in enumerate(pool,1):
            volume -= len(day & eligible)
            if volume <= 0:
                return i
        return None

    labor = cover(need,set(skills))
    role_days = {t:cover(n,{w for w in skills if t in skills[w]}) for t,n in demands.items()}
    roles = sorted(demands)
    combinations_days = {}
    if 1<len(roles)<=8:
        for size in range(2,len(roles)+1):
            for group in combinations(roles,size):
                people = {w for w in skills if set(group).intersection(skills[w])}
                combinations_days['+'.join(group)] = cover(sum(demands[g] for g in group),people)
    face_days = (len(tasks)+faces-1)//faces if faces else None
    chain = max(ends.values())
    evidence = [labor,*role_days.values(),*combinations_days.values()]
    combined = max([chain, face_days or 0]+[v for v in evidence if v is not None])
    # Reconstruct every allocation without trusting a supplied count or finish time.
    used = set()
    sites = set()
    days = {}
    for r in rows:
        k,day = r['id'],r['day']
        if k not in tasks or k in days or type(day) is not int or not 1<=day<=len(pool):
            raise ValueError('工日班表存在未知单号、重单或日期异常')
        if set(r['crew']) != set(tasks[k]['crew']):
            raise ValueError('缺少岗位')
        for t,staff in r['crew'].items():
            if len(staff)!=tasks[k]['crew'][t]:
                raise ValueError('岗位人数错误')
            for w in staff:
                if w not in pool[day-1] or t not in skills[w] or (day,w) in used:
                    raise ValueError('人员重复占用、工种不符或日历不可用')
                used.add((day,w))
        if faces is not None:
            place = r.get('face')
            if type(place) is not int or not 1<=place<=faces or (day,place) in sites:
                raise ValueError('作业面重复或越界')
            sites.add((day,place))
        days[k] = day
    for k,day in days.items():
        if any(p not in days or days[p]>=day for p in links[k]):
            raise ValueError('未满足前置项目')
    complete = days.keys()==tasks.keys()
    actual = max(days.values()) if complete else None
    gross = sum(len(d) for d in pool[:actual]) if complete else None
    bottlenecks = [k for k,v in [('纯人力',labor),('前置链',chain),('作业面',face_days),
                   *role_days.items(),*combinations_days.items()] if v==combined]
    return dict(unit='工作日',day_minutes=day_minutes,count=len(tasks),completed=len(days),complete=complete,
                work=need*day_minutes, scheduled_work=len(used)*day_minutes,
                required_worker_days=need, reserved_worker_days=gross, direct_ratio=need/gross if gross else None,
                outside_direct_days=gross-need if gross else None, labor=labor, chain=chain, trades=role_days,
                role_subsets=combinations_days, faces=face_days, combined=combined, bottlenecks=bottlenecks,
                insufficient_calendar=any(v is None for v in evidence), actual=actual,
                alerts=_alerts(actual,labor,combined,complete,'工作日'),
                advice=('作业面受限，复核人员保留计划' if face_days==combined and labor and labor<combined
                        else '按现场证据检查投入范围、工种和前置关系'),
                status='有合格整班排程' if complete else '未完成，只有必要下界')


def demonstration(width=10, *, workers=20, faces=None, completed=200):
    """Concrete assignment witness for identical two-person jobs, audited separately."""
    jobs = [dict(id=f'工单-{j+1:03d}',crew={'钳工':2}) for j in range(200)]
    if not (0 < width <= workers//2) or not 0<=completed<=len(jobs):
        raise ValueError('班组数或入选数量不合规')
    staff = [f'W{i+1:02d}' for i in range(workers)]
    skills = {w:['钳工'] for w in staff}
    witness = []
    for j,job in enumerate(jobs[:completed]):
        day,place = divmod(j,width)
        witness.append(dict(id=job['id'], day=day+1, face=place+1,
                            crew={'钳工':staff[place*2:place*2+2]}))
    result = day_analysis(jobs,skills,[staff]*len(jobs),faces=faces,rows=witness)
    result['rows'] = witness
    return result


def _trade_example():
    jobs = [dict(id=f'串联{i}',crew={'钳工':1},after=[f'串联{i-1}'] if i else []) for i in range(24)]
    jobs.extend(dict(id=f'焊接{i}',crew={'焊工':1}) for i in range(56))
    jobs.extend(dict(id=f'独立{i}',crew={'钳工':1}) for i in range(320))
    skills = {f'W{i}':['钳工','焊工'] if i<2 else ['钳工'] for i in range(20)}
    return day_analysis(jobs,skills,[list(skills)]*100)


def _mutex_example():
    orders = [dict(id=name,priority='P0',steps=[
        dict(id='s',start=1,end=2,minutes=duration,crew={'钳工':1})])
        for name,duration in [('A',240),('B',210)]]
    staff = [dict(id=f'W{i}',trades={'钳工':1},available=[[0,480]]) for i in range(2)]
    return dict(plan='1C',window=480,delivery=30,restart=30,orders=orders,
                mutex=[['A','B']],workers=staff)


def cases():
    """Executable acceptance evidence, including the named working-day witnesses."""
    partial = demonstration(completed=100)
    alerts = [dict(actual=n,bound=100,**classify(n,100,unit='工作日'))
              for n in (120,121,150,151,200,201,300,301)]
    return {'1A':dict(demonstration(),partial=dict(actual=partial['actual'],complete=partial['complete'],
                                          count=partial['completed'],alerts=partial['alerts'])),
            '1B':_trade_example(), '1C':analyze(_mutex_example(),None)['full']['plans'][0],
            '3A':demonstration(width=2),'3B':demonstration(width=2,faces=2),
            '3C':dict(boundaries=alerts,zero=classify(100,0),partial=classify(100,20,complete=False),
                      mixed=classify(100,20,unit='分钟',bound_unit='工作日'),error=classify(19,20),
                      four_staff={k:v for k,v in demonstration(2,workers=4).items() if k!='rows'})}
