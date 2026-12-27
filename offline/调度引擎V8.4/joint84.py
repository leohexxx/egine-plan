"""V8.4: J100K fixed-scope joint search with verified, individual assignments.

The compact integer model books shared briefings and the rarest welders first.
A serial decoder then fills all remaining roles, pricing each feasible insertion
on a continuous worker timeline (including both legs of the transfer).
Only a complete solution passing the unchanged V8.1/V7 audit may be returned.
"""
from collections import defaultdict
from graphlib import TopologicalSorter, CycleError
from pathlib import Path
from time import perf_counter as clock
import sys
import random
import copy
import json
from math import ceil, isfinite

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "调度引擎V8.1"))
import adaptive
from ortools.sat.python import cp_model as cp
from planner.qualification import qualified

WELD = '焊工'


def sample():
    f = Path(__file__).resolve().parent.parent / '调度引擎V8.2/班表示例/J100K/原输入.json'
    return json.loads(f.read_bytes())


def _merge(periods):
    out = []
    for a, b in sorted(periods):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


class Schedule:
    def __init__(self, data, scope, edges):
        self.data = d = adaptive.context(data)
        self.scope = scope
        self.q = d['tick']
        self.ws = ws = {w['id']: w for w in d['workers']}
        self.avail = {i: _merge(w['normal'] + w['overtime']) for i, w in ws.items()}
        self.limit = min(d['rules']['max_work'], d['rules']['rolling'])
        self.travel = d['rules']['transfer']
        self.history = defaultdict(list)
        for e in d.get('events', []):
            self.history[e['worker']].append((e['begin'], e['finish'], e['plant'], e['unit'], e['equipment']))
        self.orders, self.plans, self.steps = {}, {}, {}
        self.brief = {}
        self.pred, self.succ = defaultdict(set), defaultdict(set)
        self.groups, self.events, self.length, self.early, self.late = {}, {}, {}, {}, {}
        self.pool = {}
        self.early_groups = {p["plan"] for p in sorted(d['plans'], key=lambda x:x['begin'])[:2]}
        ends = defaultdict(list)
        for p in d['plans']:
            a, b = p['begin'] + p['delivery'], p['begin'] + p['window'] - p['restart']
            for o in p['orders']:
                k = o['id']
                self.orders[k], self.plans[k] = o, p
                if o.get('briefing'):
                    g = p['plan'], o['team']
                    self.groups[k] = g
                    self.brief[g] = (a, b, o['briefing'], p['plant'], p['unit'], '*')
                for s in o['steps']:
                    j = k, s['id']
                    self.steps[j] = s
                    self.events[j] = (p['plant'], p['unit'], o['equipment'])
                    self.length[j] = s['minutes']
                    self.early[j] = max(a+o.get('briefing', 0), s.get('earliest', a))
                    self.late[j] = min(b, s.get('latest_finish', b)) - s['minutes']
                    ends[k,s['end']].append(j)
                    for tr in s['crew']:
                        grade = s.get('grades', {}).get(tr, [1])[0]
                        self.pool[j,tr] = [w for w,info in ws.items() if
                                           info['trades'].get(tr, -1) >= grade and
                                           (scope == 'company' or info['company'] == o['company'] or
                                            (scope == 'local' and tr == WELD and grade >= 3
                                             and p['plan'] in self.early_groups))]
        for j, s in self.steps.items():
            k = j[0]
            self.pred[j].update(ends[k,s['start']])
            for link in self.orders[k].get('requires', []):
                if link['at'] == s['start']:
                    prev = ends[link['order'],link['node']]
                    if not prev:
                        raise ValueError(f'缺失前置节点 {link}')
                    self.pred[j].update(prev)
        for link in edges:
            a, b = (link['from'], link['end']), (link['to'], link['start'])
            if a not in self.steps or b not in self.steps:
                raise ValueError(f'无法定位搭接工序 {a} → {b}')
            self.pred[b].add(a)
        self.topo = list(TopologicalSorter({j: sorted(self.pred[j]) for j in self.steps}).static_order())
        for j in self.topo:
            for a in self.pred[j]:
                self.succ[a].add(j)
                self.early[j] = max(self.early[j], self.early[a] + self.length[a])
            if self.early[j] > self.late[j]:
                raise ValueError(f'工序搭接超出原停机窗口 {j[0]}/{j[1]}')
        for j in reversed(self.topo):
            for a in self.pred[j]:
                self.late[a] = min(self.late[a], self.late[j]-self.length[a])

    def distance(self, a, b):
        if a[0] != b[0]:
            return self.travel[2]
        if a[1] != b[1]:
            return self.travel[1]
        if a[2] == b[2] or '*' in (a[2], b[2]):
            return 0
        return self.travel[0]

    def covers(self, i, a, b):
        return (any(x <= a and y >= b for x,y in self.avail[i])
                and not any(x < b and y > a for x,y in self.ws[i].get('unavailable', [])))

    def bill(self, i, timeline):
        previous = None
        minutes = overtime = travel = 0
        for e in sorted(timeline):
            move = self.distance(previous[2:], e[2:]) if previous else 0
            a, b = e[0]-move, e[1]
            if (previous and previous[1] > a) or not self.covers(i,a,b):
                return None
            minutes += b-a
            if minutes > self.limit:
                return None
            travel += move
            overtime += b-a-sum(max(0, min(y,b)-max(x,a)) for x,y in self.ws[i]['normal'])
            previous = e
        return overtime, travel

    def reserve(self, seed, until, grade=3, delays=None):
        """Select skill-critical intervals jointly with flexible briefing times.

        Candidate pruning can reject a feasible schedule, so failure only means
        unknown. Timing variables use integer ticks. Travel remains in minutes.
        """
        m = cp.CpModel()
        q = self.q
        times = {j: m.new_int_var(ceil(self.early[j]/q), self.late[j]//q, '') for j in self.steps}
        talks = {g: m.new_int_var(ceil(a/q), (b-l)//q, '') for g,(a,b,l,*_) in self.brief.items()}
        for g, n in (delays or {}).items():
            m.add(talks[g]*q >= n)
        ends = {}
        for j,t in times.items():
            p = self.plans[j[0]]
            if p['plan'] not in ends:
                ends[p['plan']] = m.new_int_var(p['begin'], p['begin']+p['window'], '')
            m.add(ends[p['plan']] >= t*q+self.length[j]+p['restart'])
            for prev in self.pred[j]:
                m.add(t*q >= times[prev]*q+self.length[prev])
            g = self.groups.get(j[0])
            if g:
                m.add(t*q >= talks[g]*q + self.brief[g][2])
        trials = defaultdict(list)
        group_vars = defaultdict(list)
        def permit(i, x, t, length, site, slots):
            fixed = self.history[i]
            options = [n for n in slots if self.bill(i, fixed+[(n*q,n*q+length,*site)]) is not None]
            if not options:
                m.add(x==0)
                return
            m.add_linear_expression_in_domain(t,cp.Domain.from_values(options)).only_enforce_if(x)
            trials[i].append((x,t,length,site))
        choices = {}
        externals = defaultdict(list)
        for j,s in self.steps.items():
            if s.get('grades', {}).get(WELD, [0])[0] < grade:
                continue
            choices[j] = {}
            g = self.groups.get(j[0])
            for i in self.pool[j,WELD]:
                w = self.ws[i]
                x = choices[j][i] = m.new_bool_var('')
                if self.scope == 'local' and self.orders[j[0]]['company'] != w['company']:
                    externals[i].append(x)
                slots = range(ceil(self.early[j]/q), self.late[j]//q+1)
                permit(i,x,times[j],self.length[j],self.events[j],
                       [n for n in slots if qualified(w,WELD,n*q,n*q+self.length[j])])
                if g:
                    group_vars[i,g].append(x)
            m.add_exactly_one(list(choices[j].values()))
        if externals:
            flags = []
            for xs in externals.values():
                chosen = m.new_bool_var('')
                m.add_max_equality(chosen,xs)
                flags.append(chosen)
            m.add(sum(flags)<=2)
        for (i,g), xs in group_vars.items():
            x = m.new_bool_var('')
            m.add_max_equality(x,xs)
            a,b,l,*site = self.brief[g]
            permit(i,x,talks[g],l,site,range(ceil(a/q),(b-l)//q+1))
        for i, offers in trials.items():
            for ia,(x,t,lt,site) in enumerate(offers):
                for y,u,lu,other in offers[:ia]:
                    travel = self.distance(site,other)
                    before = m.new_bool_var('')
                    m.add(t*q+lt+travel <= u*q).only_enforce_if([x,y,before])
                    m.add(u*q+lu+travel <= t*q).only_enforce_if([x,y,~before])
        m.minimize(4*sum(ends.values())+sum(talks.values())+sum(times[j] for j in choices))
        solver = cp.CpSolver()
        solver.parameters.random_seed = seed
        solver.parameters.num_search_workers = 1
        solver.parameters.max_time_in_seconds = max(.01, min(2.0,until-clock()))
        solver.parameters.max_deterministic_time = .36
        status = solver.solve(m)
        if status not in (cp.FEASIBLE,cp.OPTIMAL):
            return None,solver.status_name(status)
        meetings = {g: solver.value(t)*q for g,t in talks.items()}
        fixed = {j: (solver.value(times[j])*q,next(i for i,x in v.items() if solver.value(x))) for j,v in choices.items()}
        return (meetings, fixed), solver.status_name(status)


    def fill(self, reserves, seed, until, strategy=0, old=None):
        """Use exact crew calendars, including both neighbouring assignments."""
        meetings, booked = reserves
        rng = random.Random(seed)
        q = self.q
        chart = defaultdict(list,{i:a[:] for i,a in self.history.items()})
        bill = {i:self.bill(i,chart[i]) for i in self.ws}
        if None in bill.values():
            return None,'已占任务与日历冲突'
        members = defaultdict(set)
        seen = defaultdict(set)
        starts = {}
        jobs = {}
        latest = self.late.copy()
        def tentative(j, begin, i):
            end = begin+self.length[j]
            g = self.groups.get(j[0])
            extra = [(begin,end,*self.events[j])]
            if g and i not in members[g]:
                t = meetings[g]
                extra.append((t,t+self.brief[g][2],*self.brief[g][3:]))
            return extra

        def record(j, begin, crew):
            starts[j] = begin
            jobs[j] = dict(order=j[0],step=j[1],begin=begin,finish=begin+self.length[j],crew=crew)
            g = self.groups.get(j[0])
            for names in crew.values():
                for i in names:
                    chart[i].extend(tentative(j,begin,i))
                    bill[i] = self.bill(i,chart[i])
                    if bill[i] is None:
                        return False
                    seen[i].add(j[0])
                    if g:
                        members[g].add(i)
            return True
        for j,(t,i) in booked.items():
            latest[j] = t
            if not record(j,t,{WELD:[i]}):
                return None, ('预排焊工时间轴冲突',j,i)
        for j in reversed(self.topo):
            for a in self.pred[j]:
                latest[a] = min(latest[a],latest[j]-self.length[a])
        early = self.early.copy()
        for j in self.topo:
            g = self.groups.get(j[0])
            if g:
                early[j] = max(early[j],meetings[g]+self.brief[g][2])
            if j in booked:
                early[j] = starts[j]
            for b in self.succ[j]:
                early[b] = max(early[b],early[j]+self.length[j])
        def priority(j):
            t = latest[j]
            slack = t-early[j]
            tie = rng.random()
            return (t if strategy==0 else t+tie*45 if strategy==1 else early[j]+slack*.3+tie*25, tie)
        todo = {j:priority(j) for j in self.topo if j not in booked}
        while todo:
            if clock()>until:
                return None,'限时'
            j = min((k for k in todo if self.pred[k] <= starts.keys()), key=todo.get)
            del todo[j]
            order = self.orders[j[0]]
            g = self.groups.get(j[0])
            start = max([early[j]]+[starts[a]+self.length[a] for a in self.pred[j]])
            s = self.steps[j]
            last = latest[j]
            chosen = None
            for t in range(start,last+1,q):
                done = t+self.length[j]
                crew = {}
                for tr,n in s['crew'].items():
                    scores = []
                    for i in self.pool[j,tr]:
                        w = self.ws[i]
                        if not qualified(w,tr,t,done):
                            continue
                        added = tentative(j,t,i)
                        if any(a[0]<b[1] and b[0]<a[1] for a in added for b in chart[i]):
                            continue
                        price = self.bill(i,chart[i]+added)
                        if not price:
                            continue
                        ot, travel = (price[k]-bill[i][k] for k in (0,1))
                        weight = ((0 if j[0] in seen[i] else 20 if seen[i] else 34)
                                  + 2*ot + 2*travel + 33*(len(added)>1)
                                  + 8*(w['main']!=tr) + 8*(w['company']!=order['company'])
                                  - 12*(order['standard'] in w.get('history',[])))
                        if old and i in old.get(j,{}).get('crew',{}).get(tr,[]):
                            weight -= 25
                        scores.append((weight+rng.random()*10,i))
                    if len(scores)<n:
                        break
                    crew[tr] = [i for _,i in sorted(scores)[:n]]
                else:
                    chosen = t,crew
                    break
            if chosen is None:
                return None,(j,start,last,s['crew'])
            if not record(j,*chosen):
                return None,('工时或转场冲突',j)
        rows = [jobs[j] for j in self.topo]
        talks = [dict(plan=g[0],team=g[1],begin=t,finish=t+self.brief[g][2],workers=sorted(members[g]))
                 for g,t in meetings.items()]
        return (rows,talks),'ok'


    def polish(self, rows, talks, until):
        """Repack at fixed times, removing transfer, overtime and roster waste.

        Each reassignment re-prices both workers including their adjacent trips.
        Billing omits no trips. Safety remains subject to a full independent audit.
        """
        from collections import Counter
        tasks = copy.deepcopy(rows)
        meetings = {(b['plan'],b['team']): b['begin'] for b in talks}
        work = defaultdict(dict)
        for row in tasks:
            j = row['order'], row['step']
            for tr,ids in row['crew'].items():
                for i in ids:
                    work[i][j] = (row['begin'],row['finish'],*self.events[j])
        def value(i, jobs):
            chart = self.history[i] + list(jobs.values())
            groups = {self.groups[j[0]] for j in jobs if j[0] in self.groups}
            for g in groups:
                chart.append((meetings[g],meetings[g]+self.brief[g][2],*self.brief[g][3:]))
            cost = self.bill(i, chart)
            if cost is None:
                return None
            return 2*sum(cost)+55*bool(jobs)+30*len(groups)
        val = {i:value(i, work[i]) for i in self.ws}
        if None in val.values():
            return None
        count = Counter((w,self.orders[j[0]]['company']) for w,jobs in work.items() for j in jobs
                        if self.ws[w]['company'] != self.orders[j[0]]['company'])
        for row in sorted(tasks,key=lambda r:r['begin'],reverse=True):
            if clock() >= until:
                break
            j = row['order'], row['step']
            order = self.orders[j[0]]
            firm = order['company']
            for tr, ids in row['crew'].items():
                for k,i in enumerate(ids):
                    if self.scope=='local' and tr==WELD and j in self.steps and self.steps[j].get('grades',{}).get(tr,[0])[0] >= 3:
                        continue
                    dropped = work[i].copy()
                    event = dropped.pop(j)
                    low = value(i,dropped)
                    if low is None:
                        continue
                    best = 0
                    chosen = None
                    def penalty(w):
                        return 9*(self.ws[w]['main']!=tr)+12*(order['standard'] not in self.ws[w].get('history',[]))
                    for w in self.pool[j,tr]:
                        if w in ids or not qualified(self.ws[w],tr,*event[:2]):
                            continue
                        if any(e[0]<event[1] and event[0]<e[1] for e in work[w].values()):
                            continue
                        high = value(w,{**work[w],j:event})
                        if high is None:
                            continue
                        before = count[i,firm]==1 and self.ws[i]['company']!=firm
                        after = count[w,firm]==0 and self.ws[w]['company']!=firm
                        delta = low + high - val[i] - val[w] + penalty(w)-penalty(i) + 25*(after-before)
                        if delta < best:
                            best,chosen = delta,(w,high)
                    if chosen:
                        w,high = chosen
                        val[i],val[w] = low,high
                        work[i] = dropped
                        work[w][j] = event
                        ids[k] = w
                        count[i,firm] -= 1
                        count[w,firm] += 1
        groups = defaultdict(set)
        for w,jobs in work.items():
            for j in jobs:
                if j[0] in self.groups:
                    groups[self.groups[j[0]]].add(w)
        return tasks,[dict(r,workers=sorted(groups[r['plan'],r['team']])) for r in talks]


    def releases(self):
        """Explore late meeting options at shift boundaries, never change a window.

        If a contractor's grade-3 staff cannot arrive for the first shift,
        stagger its last meeting so workers from the earlier stops can return.
        Release offsets only generate candidates; no extra lock is passed to
        the verifier. Include unshifted meetings as an alternative.
        """
        q = self.q
        first = min(self.brief.values())[0] if self.brief else 0
        last = max(self.brief.values())[0] if self.brief else 0
        firms = {o['team']:o['company'] for o in self.orders.values() if o.get('briefing')}
        scarce = {f for f in firms.values() if not any(
            w['company']==f and w['trades'].get(WELD,0)>=3 and self.covers(i,first,first+q)
            for i,w in self.ws.items())}
        options = [(1,0,4), (1,1,4), (1,0,0), (0,0,0), (1,2,4), (1,4,4), (1,0,3)]
        if self.scope == 'company':
            options = [(1,0,0), (0,0,0), (1,0,4), (1,1,0), (0,1,0)]
        elif self.scope == 'local':
            options[0],options[1] = options[1], options[0]
        seen = set()
        for early, late, crowded in options:
            delays = {g:a + q*(early if a!=last else crowded if firms[g[1]] in scarce else late)
                      for g,(a,*_) in self.brief.items()}
            signature = tuple(delays.values())
            if signature not in seen:
                yield delays
                seen.add(signature)


def audit(s, rows, talks):
    scope = 'unit' if s.scope=='unit' else 'company'
    z = adaptive.score(s.data,rows,talks,goal='time',scope=scope)
    if z['deferred'] or set(z['selected']) != set(s.orders):
        raise ValueError('原委托单清单未全部保留')
    if len(rows)!=len(s.steps):
        raise ValueError('固定样例仅接受每道工序完整连续实施')
    lookup = {(r['order'],r['step']):r for r in rows}
    if set(lookup)!=set(s.steps):
        raise ValueError('工序集合发生变化')
    borrowed = set()
    for j, row in lookup.items():
        if any(lookup[p]['finish']>row['begin'] for p in s.pred[j]):
            raise ValueError(f'新增搭接未满足 {j}')
        for tr, ids in row['crew'].items():
            for i in ids:
                if s.ws[i]['company'] != s.orders[j[0]]['company']:
                    if s.scope=='unit' or i not in s.pool[j,tr]:
                        raise ValueError(f'越权调用 {i}')
                    borrowed.add(i)
    if s.scope=='local' and len(borrowed)>2:
        raise ValueError('超过两名外借人员')
    z['loan_ids'] = sorted(borrowed)
    return z


def solve(data, scope='unit', seconds=12, seed=113, history=None, edges=None):
    """Fixed-list J100K trial. Optional edges supplement existing constraints.

    unit uses only workers of each contractor. local allows at most two borrowed
    grade-3 welders for the first two plans. company searches the entire roster.
    The same seed and time budget can be used for all three modes.
    """
    t = clock()
    if scope not in ('unit','local','company') or type(seed) is not int:
        raise ValueError('无效的调配范围或随机种子')
    if type(seconds) not in (float,int) or not isfinite(seconds) or seconds<=0:
        raise ValueError('时间预算必须为正')
    until = t+seconds
    meta = dict(scope=scope,budget=seconds,seed=seed,version='8.4',status='unknown',trace=[],
                attempts=0, approved=0, memory='cold', optimality_proven=False)
    def finish(**kwargs):
        return {**meta,'elapsed':round(clock()-t,4),**kwargs}
    try:
        s = Schedule(data,scope,edges or [])
        meta['signature'] = adaptive.fingerprint([data,scope,edges or []])
    except (KeyError,IndexError,TypeError,ValueError) as e:
        return finish(status='review',message='循环依赖' if isinstance(e,CycleError) else str(e)[:240])
    best = None
    best_rank = None
    def offer(pair, source):
        nonlocal best,best_rank
        meta['attempts'] += 1
        try:
            z = audit(s,*pair)
        except (TypeError,ValueError,KeyError,IndexError,AttributeError) as e:
            meta.setdefault('rejection',str(e)[:160])
            return False
        if clock()>until:
            return False
        meta['approved'] += 1
        # Stop minutes first, then overtime and transfer minutes, then staffing.
        rank = z['finish'], z['overtime']+z['transfer'], z['people'], z['cost']
        if best_rank is None or rank < best_rank:
            best_rank,best = rank,z
            best['source'] = source
            meta['trace'].append(dict(at=round(clock()-t,4),method=source,people=z['people'],
                                      finish=z['finish'],overtime=z['overtime'],transfer=z['transfer']))
        return True

    old = None
    if isinstance(history,dict) and history.get('rows') and history.get('briefings') is not None:
        if offer((copy.deepcopy(history['rows']),copy.deepcopy(history['briefings'])), '复核历史'):
            if history.get('signature') == meta['signature']:
                return finish(**best,status='feasible',message='相同输入，完整复验沿用历史排程',memory='replayed')
            meta['memory'] = 'candidate'
        else:
            meta['memory'] = 'rejected'
        old = {(r['order'],r['step']):r for r in history['rows']
               if isinstance(r,dict) and isinstance(r.get('order'),str) and isinstance(r.get('step'),str)
               and isinstance(r.get('crew'),dict)}
    for i, releases in enumerate(s.releases()):
        if clock() >= until-.18:
            break
        reserve, state = s.reserve(seed+i,until-.15,delays=releases)
        if not reserve:
            meta['last_stage'] = state
            continue
        for k in range(6):
            if clock() >= until-.16:
                break
            trial,reason = s.fill(reserve, (seed-113)+k,until-.12,k%3,old)
            if trial is None:
                meta['last_stage'] = reason
                continue
            offer(trial,'稀缺岗位与交底联排')
        if best and clock() < until-.16:
            updated = s.polish(best['rows'],best['briefings'],until-.10)
            if updated:
                offer(updated,'联合排程与岗位精修')
    if best:
        meta.pop('last_stage',None)
        return finish(**best,status='feasible',message='原窗口及完整清单已复核')
    return finish(message='预算内未取得完整可核验方案，不能据此判定无解')


if __name__ == '__main__':
    target = Path(__file__).resolve().parent/'outputs/solver'
    target.mkdir(exist_ok=True,parents=True)
    for mode in sys.argv[1:] or ['unit','local','company']:
        z = solve(sample(),mode)
        print(mode,z['status'],z.get('people'),z.get('resume'),z.get('finish'),
              z.get('overtime'),z.get('transfer'),len(z.get('loan_ids',[])),z['elapsed'],
              z.get('last_stage',''),z.get('rejection',''),flush=True)
        (target/f'{mode}.json').write_text(json.dumps(z,ensure_ascii=False),encoding='utf8')
