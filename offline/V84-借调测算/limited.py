"""V8.4 J100K experiment. The only scenario input is the unique borrower ceiling.
Derived from joint84.Schedule at b959a9f. No changes to the archived engine or its validator.
"""
from collections import defaultdict
from pathlib import Path
from time import perf_counter as clock
from math import ceil
import random
import copy
import sys

HERE = Path(__file__).resolve().parent
V84 = HERE.parent/'调度引擎V8.4'
sys.path.insert(0,str(V84))
import joint84 as joint
from joint84 import cp, WELD, qualified
import views84 as views


class Capped(joint.Schedule):
    def __init__(self,data,cap):
        if type(cap) is not int or not 0<=cap<=len(data['workers']):
            raise ValueError('借调上限错误')
        super().__init__(data,'company' if cap else 'unit',[])
        self.cap=cap
        self.fee=60
        self.polish_fee=25
        if any(len(s['crew'])>1 for s in self.steps.values()):
            raise ValueError('本试验只支持 J100K 的工序结构')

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
                if self.orders[j[0]]['company'] != w['company']:
                    externals[i].append(x)
                slots = range(ceil(self.early[j]/q), self.late[j]//q+1)
                permit(i,x,times[j],self.length[j],self.events[j],
                       [n for n in slots if qualified(w,WELD,n*q,n*q+self.length[j])])
                if g:
                    group_vars[i,g].append(x)
            m.add_exactly_one(list(choices[j].values()))
        flags = []
        if externals:
            for xs in externals.values():
                chosen = m.new_bool_var('')
                m.add_max_equality(chosen,xs)
                flags.append(chosen)
            m.add(sum(flags)<=self.cap)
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
        m.minimize(4*sum(ends.values())+sum(talks.values())+sum(times[j] for j in choices)+4*sum(flags))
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
        visitors = set()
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
                    if self.ws[i]['company']!=self.orders[j[0]]['company']:
                        visitors.add(i)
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
                        new = w['company']!=order['company'] and i not in visitors
                        if new and len(visitors)>=self.cap:
                            continue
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
                        scores.append((weight+rng.random()*10+self.fee*new,i,new))
                    # The sample has at most one trade per step, up to two people.
                    group=[]
                    room=self.cap-len(visitors)
                    for _,i,new in sorted(scores):
                        if new and not room:
                            continue
                        group.append(i)
                        room -= int(new)
                        if len(group)==n:
                            break
                    if len(group)<n:
                        break
                    crew[tr] = group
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
        count = Counter(w for w,jobs in work.items() for j in jobs
                        if self.ws[w]['company'] != self.orders[j[0]]['company'])
        active=sum(v>0 for v in count.values())
        for row in sorted(tasks,key=lambda r:r['begin'],reverse=True):
            if clock() >= until:
                break
            j = row['order'], row['step']
            order = self.orders[j[0]]
            firm = order['company']
            for tr, ids in row['crew'].items():
                for k,i in enumerate(ids):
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
                        before = count[i]==1 and self.ws[i]['company']!=firm
                        after = count[w]==0 and self.ws[w]['company']!=firm
                        if active+after-before>self.cap:
                            continue
                        delta = low + high - val[i] - val[w] + penalty(w)-penalty(i) + self.polish_fee*(after-before)
                        if delta < best:
                            best,chosen = delta,(w,high,after-before)
                    if chosen:
                        w,high,change = chosen
                        active+=change
                        val[i],val[w] = low,high
                        work[i] = dropped
                        work[w][j] = event
                        ids[k] = w
                        count[i] -= int(self.ws[i]['company']!=firm)
                        count[w] += int(self.ws[w]['company']!=firm)
        groups = defaultdict(set)
        for w,jobs in work.items():
            for j in jobs:
                if j[0] in self.groups:
                    groups[self.groups[j[0]]].add(w)
        return tasks,[dict(r,workers=sorted(groups[r['plan'],r['team']])) for r in talks]
