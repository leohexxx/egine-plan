"""Read-only bridge from the V7 rolling forecast to one V8.6 dispatch trial."""
from copy import deepcopy
from datetime import date
import engine86
from planner.forecast import forecast


def trial(source, dispatch, standards, *, origin, plan, simulate=False, seconds=5):
    """Use a date-anchored calendar, dispatch template and versioned standards. Never create a real order."""
    data=deepcopy(dispatch)
    rows=forecast(deepcopy(source))
    table='simulation' if simulate else 'plans'
    if table not in rows or plan not in rows[table]:
        raise ValueError('未找到指定计划版本')
    row=rows[table][plan]
    stats=rows['experience']
    result=dict(status='review',plan=row,experience=stats,simulation=simulate,
                pending_restoration=row['restoration_remaining'],forecast_orders=[],official=False)
    if not row['dispatch_ready']:
        return result
    if len(data['plans'])!=1:
        raise ValueError('本入口每次选择一个计划')
    p=data['plans'][0]
    if p['unit']!=row['unit'] or p['plan']!=plan or p.get('orders'):
        raise ValueError('空计划模板的计划号、机组须与来源一致')
    day=(date.fromisoformat(row['date'])-date.fromisoformat(origin)).days
    if day<0:
        raise ValueError('计划早于人员日历原点')
    p.update(begin=day*1440+row['start_minute'], window=row['window'],orders=[])
    catalog={s['id']:s for s in source['standards']}
    current=deepcopy(row['orders'])
    ids={o['id'] for o in current}
    for item in current:
        if stats['orders'].get(item['id'],{}).get('workers'):
            result['reason']='有开工记录，转现场确认'
            return result
    if row['phase']=='预测':
        for sid in row['periodic_candidates']:
            virtual='预测/'+plan+'/'+sid
            if virtual in ids:
                raise ValueError('预测编号与实际单据冲突')
            current.append(dict(id=virtual,standard=sid,priority='P2',version=catalog[sid].get('version')))
            result['forecast_orders'].append(virtual)
    if not current:
        result['status']='no_orders'
        return result
    for item in current:
        sid=item['standard']
        record=deepcopy(standards.get(sid,{}))
        if not record.get('steps') or record.get('standard')!=sid:
            raise ValueError('未找到完整作业标准 '+sid)
        if item.get('version')!=record.get('version'):
            raise ValueError('标准版本不符 '+sid)
        if catalog[sid].get('equipment') and record.get('equipment')!=catalog[sid]['equipment']:
            raise ValueError('标准设备不符 '+sid)
        record.update(id=item['id'],priority=item['priority'])
        p['orders'].append(record)
    for w in data['workers']:
        profile=stats['profiles'].get(w['id'],{})
        for name in ['history','team_history']:
            w[name]=sorted(set(w.get(name,[]))|set(profile.get(name,[])))
    result['dispatch']=data
    scheduled=engine86.solve(data,mode='shift',fixed=True,seconds=seconds)
    result['schedule']=scheduled
    result['status']=scheduled['status']
    if not scheduled['options']:
        return result
    # Rank only feasible candidates tied on completion and inter-company borrowing.
    index={o['id']:o['standard'] for o in p['orders']}
    teams={w['id']:w['team'] for w in source.get('workers',[])}
    scores={}
    for opt in scheduled['options']:
        people={(w,index[a['order']]) for a in opt['rows'] for group in a['crew'].values() for w in group}
        score=[0]*4
        for w,sid in people:
            for i,key,key_id in [(0,'people',w),(2,'teams',teams.get(w))]:
                count=stats[key].get(key_id,{}).get(sid,{})
                score[i]+=count.get('visits',0)
                score[i+1]+=count.get('days',0)
        scores[opt['id']]=score
    def rank(opt):
        m=opt['m']
        return m['stop'],m['finish'],m['loans'],m['people'],tuple(-x for x in scores[opt['id']]),m['travel']+m['overtime']
    best=min(scheduled['options'],key=rank)
    engine86.audit(data,best['rows'],best['briefings'],best['cap'])
    result.update(recommended=best['id'],history_scores=scores,
                  complete_estimate=not result['pending_restoration'] and
                  (row['phase']=='实单' or row['reference']['restoration_mean'] is not None))
    return result
