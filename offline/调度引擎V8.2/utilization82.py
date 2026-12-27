"""Read-only labour ledger. Absolute integer-minute half-open intervals throughout.

Input V8.1 plans retain the solver's native clock. All optional evidence and
manual ledger records use the absolute clock. The case evaluator is at the end.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import base82
from planner.calendar_policy import apply_calendars
from planner.timeline import _merge, _interval, audit_rows, audit_timeline

DAY = 1440
CATEGORIES = ('work', 'briefing', 'prepare', 'transfer', 'wait', 'unassigned')
DEDUCTIONS = ('busy', 'unavailable', 'break', 'release')
DIMS = ('company', 'plant', 'unit', 'team', 'trade', 'worker', 'shift')
UNKNOWN = '未明确'
POOL = '共享未分配'


def _number(n, d=1):
    if not d:
        return None
    return float((Decimal(n) / d).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _span(periods):
    return sum(y - x for x, y in _merge(list(periods), '时间并集'))


def _inside(periods, at):
    return any(x <= at < y for x, y in periods)


def _shift(periods, origin):
    return [[x + origin, y + origin] for x, y in _merge(periods, '班次')]


def _periods(day0, minute):
    if day0 is None:
        return {'day': str(minute // DAY)}
    t = day0 + timedelta(days=minute // DAY)
    y, w, _ = t.isocalendar()
    return {'day': t.isoformat(), 'week': f'{y:04d}-W{w:02d}', 'month': t.isoformat()[:7]}


class _Total:
    """Supply and delivery are separate for e.g. a mechanic filling a welding post."""
    def __init__(self):
        self.staff, self.used = set(), set()
        self.n, self.peaks = Counter(), Counter()
        self.unknown = set()

    def add(self, s, supply=True, delivery=True):
        n = self.n
        a, b = s['begin'], s['finish']
        k, wid, minutes = s['kind'], s['worker'], b - a
        if supply:
            self.staff.add(wid)
            if s['calendar'] == 'unknown':
                self.unknown.add(wid)
            if s.get('permitted'):
                n['authorized_overtime'] += minutes
            if k == 'off':
                return
            if k in DEDUCTIONS:
                n[k] += minutes
                if k == 'release' and s['net']:
                    n['net_release'] += minutes
            else:
                n[k] += minutes
                n['invested'] += minutes
                n[s['calendar']] += minutes
                if s['night']:
                    n['night'] += minutes
                if s['calendar'] == 'normal':
                    if s['net']:
                        n['net'] += minutes
                    if k == 'work':
                        n['assigned_direct'] += minutes
        if delivery and k == 'work':
            self.used.add(wid)
            self.peaks[a] += 1
            self.peaks[b] -= 1
            n['posted'] += minutes
            if s['net']:
                n['posted_net'] += minutes
            if s['calendar'] == 'normal':
                n['direct'] += minutes
                if s['net']:
                    n['net_direct'] += minutes
            elif s['calendar'] == 'overtime':
                n['direct_overtime'] += minutes
            else:
                self.unknown.add(wid)

    def result(self, duration):
        n = self.n
        active = peak = 0
        for t in sorted(self.peaks):
            active += self.peaks[t]
            peak = max(peak, active)
        missing = bool(self.unknown)
        gross, net = n['normal'], n['net']
        direct, nd = n['direct'], n['net_direct']
        def known(v):
            return None if missing else v
        flags = []
        if missing:
            flags.append('班次待核')
        if not gross or not net:
            flags.append('零分母')
        if direct > gross or nd > net:
            flags.append('施工超过供给，核对借调及重复')
        by_kind = {k: n[k] for k in CATEGORIES}
        fields = dict(workers=len(self.staff), used=len(self.used), peak=peak,
                      direct=known(direct), net_direct=known(nd),
                      gross=known(gross), net=known(net),
                      gross_original=known(gross+n['release']),
                      original_pct=known(_number(100*direct, gross+n['release'])),
                      original_net_pct=known(_number(100*nd, net+n['net_release'])),
                      net_original=known(net+n['net_release']),
                      whole_pct=known(_number(100*direct, gross)),
                      net_pct=known(_number(100*nd, net)),
                      assigned_direct=known(n['assigned_direct']), posted=n['posted'],
                      authorized_overtime=known(n['authorized_overtime']),
                      overtime=known(n['overtime']), direct_overtime=known(n['direct_overtime']),
                      night=n['night'], invested=known(n['invested']),
                      invested_hours=known(_number(n['invested'], 60)),
                      direct_hours=known(_number(direct, 60)),
                      posted_hours=_number(n['posted'], 60),
                      average_concurrent=_number(n['posted_net'], duration),
                      totals=by_kind, deductions={k: n[k] for k in DEDUCTIONS},
                      difference=known(gross+n['overtime']-sum(by_kind.values())),
                      notes=flags)
        return fields


def _calendar(w, extra, audited, active):
    """Resolve selected normal shifts without silently assigning idle workers."""
    wid = w['id']
    if 'normal' in extra:
        return extra.get('shift', '确认班次'), extra['normal'], '指定'
    info = audited.get(wid, {})
    if 'shifts' in w:
        shifts = w['shifts']
        name = w.get('shift')
        if not name and len(shifts) == 1:
            name = next(iter(shifts))
        if not name and not active:
            return UNKNOWN, None, '多个备选班次尚未指定'
        name = name or info.get('shift')
        base = shifts.get(name)
    else:
        name, base = 'normal', w.get('normal')
    if base is None and 'shifts' not in w and w.get('_legacy'):
        return name, w.get('available'), '可用时段推定正常班'
    if base is None or (w.get('shift_flex') and not active):
        return UNKNOWN, None, '缺少正常班次或平移量'
    return name, info.get('actual_normal', base), w.get('calendar_origin', '人员日历')


def _reason(s, evidence):
    """Only explicit facts, or one verified rule with a candidate job, can explain a gap."""
    labels = sorted({str(x['reason']) for x in evidence if x.get('reason')})
    if labels:
        s['possible'] = labels
        s['evidence'] = [{k: x[k] for k in ('record', 'rule', 'order', 'step', 'reason', 'verified')
                          if k in x} for x in evidence]
    if s['kind'] not in ('wait', 'unassigned'):
        s['basis'] = '有记录'
        return
    s['basis'] = '待核'
    if len(labels) != 1:
        return
    if any(x.get('record') and x.get('reason') == labels[0] for x in evidence):
        s['basis'] = '有记录'
    elif any(x.get('verified') is True and x.get('reason') == labels[0]
             and x.get('order') and x.get('step') and x.get('rule') for x in evidence):
        s['basis'] = '模型推断'


def _calendar_parts(w, extra, normal):
    slots = {'normal': normal or (), 'available': w.get('available'),
             'overtime': w.get('overtime', ()), 'assigned': extra.get('assigned'),
             'busy': w.get('busy', ()), 'unavailable': w.get('unavailable', ()),
             'break': w.get('breaks', ()), 'release': extra.get('release', ())}
    if 'plan_grants' in w:
        slots['overtime'] = [[max(a,x),min(b,y)] for a,b in slots['overtime']
                             for x,y in w['plan_grants'] if a<y and x<b]
    for k, attr in (('busy', 'busy'), ('unavailable', 'unavailable'), ('break', 'breaks')):
        slots[k] = [*slots[k], *extra.get(attr, ())]
    return {k: _merge(v, k) for k, v in slots.items() if v is not None}


def _events_by_person(records, ids, label):
    indexed = defaultdict(list)
    for x in records:
        wid = x['worker']
        if wid not in ids:
            raise ValueError(f'{label} 未知人员 {wid}')
        _interval((x['begin'], x['finish']), label)
        indexed[wid].append(x)
    return indexed


def _active_rows(records, t):
    return [e for e in records if e['begin'] <= t < e['finish']]


def _classify(wid, a, b, rows, slots, unknown):
    selected = []
    external = False
    for r in rows:
        k = r['kind']
        if k == 'busy' or r.get('external'):
            external = True
        elif k not in CATEGORIES[:-1]:
            raise ValueError(f'{wid} 未识别事件 {k}')
        elif not r.get('covered_by'):
            selected.append(r)
    for x in rows:
        if x.get('covered_by') and not (x['kind'] in ('prepare','briefing') and
                                         x['covered_by'] in ('prepare','briefing','transfer')):
            raise ValueError(f'{wid} [{a},{b}) 只有准备、补交底允许合并')
        if x.get('covered_by') and not any(q['kind'] == x['covered_by'] for q in selected):
            raise ValueError(f"{wid} [{a},{b}) 补交底或准备缺原占用")
    hard = [e for e in selected if e['kind'] != 'wait']
    waits = [e for e in selected if e['kind'] == 'wait']
    if len(hard) > 1 or len(waits) > 1:
        raise ValueError(f'{wid} [{a},{b}) 同时占用冲突')
    event = (hard or waits or [{}])[0]
    normal = _inside(slots['normal'], a)
    covered = 'assigned' not in slots or _inside(slots['assigned'], a)
    blocked = next((k for k in DEDUCTIONS if _inside(slots[k], a)), None)
    if external:
        blocked = 'busy'
    if 'available' in slots and not _inside(slots['available'], a):
        blocked = blocked or 'unavailable'
    if event and (blocked or not covered):
        raise ValueError(f'{wid} [{a},{b}) 施工或占用与 {blocked or "非分配时段"} 冲突')
    if not covered:
        return None
    permitted = not normal and not blocked and _inside(slots['overtime'], a)
    if not normal and not event:
        if not permitted and not unknown:
            return None
        return 'off', 'unknown' if unknown else 'off', permitted, {}
    return (blocked or event.get('kind', 'unassigned'),
            'unknown' if unknown else 'normal' if normal else 'overtime', permitted, event)


def ledger(workers, events, windows, *, assignment=None, night=(), audited=None):
    """Diagnose already timed, in-scope events. No travel or waiting is invented.

    windows are the absolute net construction windows, as [start,end] or
    {begin,finish,plan,plant,unit}. Workers, supplementary evidence and the
    optional observation period are on the same clock. Overtime is counted
    only if occupied, never as extra roster capacity.
    """
    assignment = assignment or {}
    audited = audited or {}
    source = assignment.get('source', 'plan')
    day0 = date.fromisoformat(assignment['date']) if assignment.get('date') else None
    observe = _interval(assignment['observation'], '观察期') if 'observation' in assignment else None
    periods = [p if isinstance(p, dict) else dict(begin=p[0], finish=p[1]) for p in windows]
    if any(type(p[k]) is not int for p in periods for k in ('begin', 'finish')) or any(
            p['finish'] < p['begin'] for p in periods):
        raise ValueError('净窗边界须为有效整数分钟')
    spans = [(p['begin'], p['finish']) for p in periods if p['begin'] < p['finish']]
    if observe:
        spans = [(max(x, observe[0]), min(y, observe[1])) for x, y in spans
                 if x < observe[1] and observe[0] < y]
    duration = _span(spans)
    ids = {w['id'] for w in workers}
    if len(ids) != len(workers):
        raise ValueError('名册编号重复')
    notes = []
    assignments = assignment.get('workers', {})
    if assignments.keys() - ids:
        raise ValueError('分配名册存在未知人员')
    rows = _events_by_person([*events, *assignment.get('events', [])], ids, '事件')
    causes = _events_by_person(assignment.get('causes', []), ids, '原因')
    all_stats = _Total()
    by = {k: defaultdict(_Total) for k in DIMS}
    times = {k: defaultdict(_Total) for k in (('day', 'week', 'month') if day0 else ('day',))}
    period_ranges = defaultdict(set)
    for begin,end in _merge(spans, '范围'):
        while begin < end:
            cut = min(end, (begin // DAY + 1)*DAY)
            for key, value in _periods(day0, begin).items():
                period_ranges[key,value].add((begin,cut))
            begin = cut
    segments, skipped, unknown, inferred = [], [], [], []
    clock = _merge(night, '夜间')
    personal = {}
    for w in workers:
        wid = w['id']
        aux = assignments.get(wid, {})
        person_rows = rows[wid]
        working = any(x['kind'] != 'busy' and not x.get('external') for x in person_rows)
        if w.get('reserve') or aux.get('assigned') == []:
            if working:
                raise ValueError(f'{wid} 未纳入名册却有占用')
            skipped.append(wid)
            continue
        shift, norm, origin = _calendar(w, aux, audited, working)
        if norm is None:
            unknown.append(wid)
            all_stats.unknown.add(wid)
        if origin == '可用时段推定正常班':
            inferred.append(wid)
        slots = _calendar_parts(w, aux, norm)
        selected = aux.get('plans')
        allowed = [p for p in periods if selected is None or p.get('plan') in selected]
        if selected is not None and (set(selected)-{p.get('plan') for p in periods}):
            raise ValueError(f'{wid} 机组分配引用未知计划')
        slots['net'] = _merge([[p['begin'], p['finish']] for p in allowed if p['begin'] < p['finish']], '净施工窗')
        dims = dict(worker=wid, shift=shift, company=aux.get('company', w.get('company')) or UNKNOWN,
                    team=aux.get('team', w.get('team')) or UNKNOWN,
                    trade=aux.get('trade', w.get('main')) or UNKNOWN)
        for key in ('plant','unit'):
            values = {x.get(key) for x in allowed}
            dims[key] = aux.get(key) or ((next(iter(values)) or UNKNOWN) if len(values)==1 else POOL)
        personal[wid] = dict(calendar=origin, shift=shift, normal=norm, plans=selected)
        pieces = aux.get('allocations', [])
        boundaries = {t for v in slots.values() for pair in v for t in pair}
        if pieces:
            boundaries.update(t for p in allowed for t in (p['begin'],p['finish']))
        for e in [*person_rows, *causes[wid], *pieces]:
            boundaries.update(_interval([e['begin'], e['finish']], '时段'))
        if observe:
            boundaries = {t for t in boundaries if observe[0] < t < observe[1]} | set(observe)
        all_stats.staff.add(wid)
        by['worker'][wid].staff.add(wid)
        if norm is None:
            by['worker'][wid].unknown.add(wid)
        if not boundaries:
            continue
        lo, hi = min(boundaries), max(boundaries)
        for day in range(lo // DAY, (hi-1) // DAY + 1):
            base = day * DAY
            for m in (0, *(m for pair in clock for m in pair)):
                if lo < base + m < hi:
                    boundaries.add(base + m)
        marks = sorted(boundaries)
        for a,b in zip(marks, marks[1:]):
            alloc = _active_rows(pieces, a)
            if len(alloc) > 1:
                raise ValueError(f'{wid} [{a},{b}) 分配重复')
            allocation = alloc[0] if alloc else {}
            labels = {k: allocation.get(k, v) for k,v in dims.items()}
            finding = _classify(wid,a,b,_active_rows(person_rows,a),slots,norm is None)
            if not finding:
                continue
            k, cal, permit, ev = finding
            if k == 'work' and selected is not None and ev.get('unit') and not any(
                    p.get('unit') == ev['unit'] and (not ev.get('plant') or p.get('plant') == ev['plant'])
                    for p in allowed):
                raise ValueError(f'{wid} [{a},{b}) 实际施工机组超出分配范围')
            net = _inside(slots['net'], a)
            if 'plan' in allocation:
                dest = [x for x in allowed if x.get('plan') == allocation['plan']]
                if len(dest) != 1:
                    raise ValueError(f'{wid} [{a},{b}) 分配计划不明确')
                net = dest[0]['begin'] <= a < dest[0]['finish']
                for key in ('plant','unit'):
                    labels[key] = dest[0].get(key) or UNKNOWN
            s = dict(worker=wid, begin=a, finish=b, kind=k, calendar=cal, net=net,
                     night=_inside(clock,a % DAY), shift=shift)
            if permit:
                s['permitted'] = True
            for key in ('order','step','trade','plant','unit','from_order','record','tier'):
                if key in ev:
                    s[key] = ev[key]
            if k != 'off':
                if alloc:
                    s['allocation'] = allocation
                _reason(s, _active_rows(causes[wid],a))
                segments.append(s)
            all_stats.add(s)
            for key, val in labels.items():
                delivered = ev.get(key) or UNKNOWN if key in ('trade','plant','unit') else val
                if key != 'trade' and delivered == UNKNOWN:
                    delivered = val
                if k == 'work' and delivered != val:
                    by[key][val].add(s, delivery=False)
                    by[key][delivered].add(s, supply=False)
                else:
                    by[key][val].add(s)
            for key,value in _periods(day0,a).items():
                times[key][value].add(s)
    if unknown:
        notes.append('部分班次或归属不明，整体分母待核。')
    if inferred:
        notes.append('沿用旧版日历口径，由可用时段推定正常班。')
    result = all_stats.result(duration)
    if result['notes']:
        notes.extend(result['notes'])
    if result['difference'] not in (0,None):
        raise AssertionError('人员时间未对平')
    groups = {dim:{name:x.result(duration) for name,x in sorted(z.items())} for dim,z in by.items()}
    for dim, units in groups.items():
        for key, record in units.items():
            if key in (UNKNOWN, POOL):
                record['notes'].append(f'{dim} 归属待核')
                for column in ('whole_pct','net_pct','original_pct','original_net_pct'):
                    record[column]=None
    sliced = {dim:{name:x.result(_span(period_ranges[dim,name])) for name,x in sorted(z.items())}
              for dim,z in times.items()}
    if not day0:
        notes.append('未给分钟零点日期，不作自然周和月统计。')
    result.update(status='review' if result['notes'] else 'ok', warnings=notes, errors=[],
                  source=source, net_duration=duration, observation=observe, date=assignment.get('date'),
                  periods=sliced, groups=groups, segments=segments, calendar=personal,
                  skipped=skipped, unknown_calendar=unknown, inferred_calendar=inferred)
    return result


def _off_result(reasons):
    return dict(status='review', errors=list(reasons), warnings=[], groups={}, totals={}, segments=[],
                **{k:None for k in ('direct','gross','net','net_direct','workers','used','peak',
                                    'whole_pct','net_pct','overtime','difference')})


def analyze(data, choice, *, assignment=None):
    """Rebuild the V8.1 timeline on detached records, then account each minute once."""
    if not data.get('rules') or choice.get('hours_checked') is False:
        return _off_result(['缺工时规则或班表工时未经核验'])
    try:
        if 'plans' in data:
            from adaptive import context
            from planner.dispatch import validate_dispatch
            d = context(data)
            # Pre-existing work belongs to another request unless explicitly in scope.
            # Its derived transfer into that external job must be excluded as well.
            d['events'] = [dict(e, external=not e.get('in_scope',False)) for e in d.get('events',[])]
            check = validate_dispatch(d, choice['rows'], choice.get('briefings',[]))
            if not check['ok'] or check.get('defects'):
                return _off_result([*check['errors'], *check.get('defects',[])])
            timeline = check['timeline']
            plans = d['plans']
            workers = d['workers']
            if all('overtime' in p for p in plans):
                grants = _merge([slot for p in plans for slot in p['overtime']], '计划授权')
                workers = [dict(w, plan_grants=grants) for w in workers]
        else:
            d = apply_calendars(data)
            timeline = audit_rows(d,choice['rows'])
            origin = d.get('start_minute',0)
            plans = [dict(d,begin=origin)]
            workers = []
            for w in d['workers']:
                q = dict(w, _legacy=(assignment or {}).get('source') != 'actual')
                if 'overtime' in d:
                    q['plan_grants'] = _shift(d['overtime'],origin)
                for key in ('normal','available','overtime','unavailable','busy','breaks'):
                    if key in w:
                        q[key] = _shift(w[key], origin)
                if 'normal' in q and 'available' in q and 'overtime' not in q:
                    q['overtime'] = q['available']
                if 'shifts' in w:
                    q['shifts'] = {k:_shift(periods,origin) for k,periods in w['shifts'].items()}
                workers.append(q)
        if not timeline.get('ok'):
            return _off_result(timeline['errors'])
        windows = []
        for p in plans:
            opening = p['begin'] + (0 if p.get('delivery_in_standard') else p.get('delivery',0))
            closing = p['begin'] + p['window'] - (0 if p.get('restart_in_standard') else p.get('restart',0))
            windows.append(dict(begin=opening,finish=closing,plant=p.get('plant'),unit=p.get('unit'),
                                plan=p.get('plan')))
        result = ledger(workers, timeline['events'], windows, assignment=assignment,
                        night=d['rules']['night'], audited=timeline['workers'])
        result['timeline_overtime'] = timeline['totals']['overtime']
        result['external_overtime'] = sum(e['overtime_minutes'] for e in timeline['events'] if e.get('external'))
        result['timeline_transfer'] = timeline['totals']['transfer']
        result['external_transfer'] = sum(e['minutes'] for e in timeline['events']
                                          if e.get('external') and e['kind']=='transfer')
        if timeline.get('warnings'):
            result['warnings'].extend(timeline['warnings'])
            result['status']='review'
        return result
    except (KeyError, TypeError, ValueError) as e:
        return _off_result([str(e)])


def _example(kind, a, b, **fields):
    return dict(worker='A',kind=kind,begin=a,finish=b,**fields)


def _require(ok, label):
    if not ok:
        raise AssertionError(label)


def _summary(r):
    return {k:r[k] for k in ('workers','used','peak','direct','net_direct','gross','net',
                              'whole_pct','net_pct','totals','deductions','overtime','difference')}


def _standby(conflict=False):
    # Same 180-minute standby fixture as V7 tests/test_timeline.py.
    def job(a,b,oid='O1',unit='U',kind='work'):
        return _example(kind,a,b,plant='一厂',order=oid,unit=unit,equipment='E')
    people = [dict(id='A',normal=[[480,1140]])]
    raw = [job(480,720),job(720,900,kind='wait'),job(900,1140),
           job(750,871 if conflict else 810,'O2','V')]
    t = audit_timeline(dict(workers=people,events=raw,
        rules=dict(max_work=720,rest=480,rolling=840,transfer=[10,30,60],night=[[0,360],[1320,1440]])))
    if not t['ok']:
        return _off_result(t['errors'])
    return ledger(people,t['events'],[[480,1140]],assignment={'source':'synthetic'})


def _breakdown():
    people = [dict(id='A',normal=[[0,480]])]
    raw = [_example('work',0,300), _example('briefing',300,330),
           _example('transfer',330,390), _example('wait',390,420)]
    causes = [dict(worker='A',begin=420,finish=480,reason=name,order='O1',
                   step='S1',rule=name,verified=True) for name in ('行车不可用','吊车占用')]
    return ledger(people,raw,[[0,480]],assignment=dict(source='synthetic',causes=causes))


def _no_labor():
    # A no-crew process extends elapsed time but must never be charged to a worker.
    worker = dict(id='A',normal=[[0,180]],available=[[0,180]],main='钳')
    d = dict(plan='U',workers=[worker],window=180,
             rules=dict(max_work=480,rest=480,rolling=600,transfer=[0,0,0],night=[]),
             orders=[dict(id='O',steps=[dict(id='1'),dict(id='2',kind='wait')])])
    choice = dict(rows=[dict(order='O',step='1',begin=0,finish=60,crew={'钳':['A']}),
                        dict(order='O',step='2',begin=60,finish=180,crew={})])
    extra = [_example('transfer',60,90),_example('briefing',60,80,covered_by='transfer')]
    return analyze(d,choice,assignment={'source':'synthetic','events':extra})


def cases():
    """Return checked acceptance evidence from raw event fixtures and the archived dual plan."""
    import json
    out = {}
    d = json.loads((base82.V8/'examples/两方案演示.json').read_bytes())
    archived = json.loads((base82.V8/'班表示例/两方案演示/result.json').read_bytes())
    out['2A'] = {}
    for label, expected in [('primary',2),('balanced',1)]:
        r = analyze(d, archived[label], assignment={'source':'synthetic'})
        _require((r['used'],r['direct'],r['gross'],r['net'],r['whole_pct'],r['net_pct'])==
                 (expected,90,720,600,12.5,15.0),('2A',label))
        out['2A'][label] = _summary(r)

    dual = dict(id='A',trades={'焊':2,'钳':3},main='钳',normal=[[1410,1530]])
    r = ledger([dual],[_example('work',1410,1470,trade='焊')],[[1410,1530]],
               assignment={'source':'synthetic','date':'2026-01-31'})
    jan,feb = [r['periods']['month'][k] for k in ('2026-01','2026-02')]
    _require((jan['direct'],jan['gross'],feb['direct'],feb['gross'],r['whole_pct'])==
             (30,30,30,90,50.0),'2B')
    out['2B'] = dict(first=_summary(jan),second=_summary(feb),combined=_summary(r))

    w = dict(id='A',normal=[[0,300]],unavailable=[[60,180]],busy=[[0,120]])
    gross, net, none = [ledger([dict(w,available=a)],[],[[0,300]],assignment={'source':'synthetic'})
                         for a in ([[0,300]], [[180,300]], [])]
    _require((gross['gross'],net['gross'],none['whole_pct'])==(120,120,None),'2C')
    out['2C'] = dict(before=_summary(gross),net_input=_summary(net),zero=_summary(none))

    r, invalid = _standby(), _standby(True)
    _require([r['totals'][k] for k in ('work','transfer','wait')]==[540,60,60] and
             r['invested']==660 and r['difference']==0 and
             invalid['gross'] is None and 'A OVERLAP' in str(invalid['errors']),'4A')
    out['4A'] = dict(_summary(r),conflict=invalid['errors'])
    r = _breakdown()
    _require(r['whole_pct']==62.5 and r['totals']['unassigned']==60 and
             r['segments'][-1]['basis']=='待核' and len(r['segments'][-1]['possible'])==2,'4B')
    out['4B'] = dict(_summary(r),gap=r['segments'][-1])
    r = _no_labor()
    _require(r['difference']==0 and r['totals']==dict(work=60,briefing=0,transfer=30,
             wait=0,prepare=0,unassigned=90) and 'actual_idle_pct' not in r,'4C')
    out['4C'] = _summary(r)
    return out
