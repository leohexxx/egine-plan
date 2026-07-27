"""诊断人员利用率低的根因"""
import json
import os
import sys
from pathlib import Path
os.environ['LOG_LEVEL'] = 'ERROR'
from collections import defaultdict
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

with (WEB_DIR / '甘特图数据_V6_fixed.json').open('r', encoding='utf-8') as f:
    data = json.load(f)
tasks = data['tasks']

base_date = datetime(2026, 6, 19)

def cal_str_to_ts(s):
    try:
        return (datetime.strptime(s, '%Y-%m-%d %H:%M') - base_date).total_seconds() / 3600.0
    except:
        return None

makespan = data['makespan']
print(f'makespan: {makespan:.1f}h ({makespan/8:.1f}工作天)')
print(f'总工序数: {len(tasks)}')
print()

# 1. 工序时间跨度 vs 实际工时
print('=== 1. 工序时间跨度分析 ===')
raw_spans = [t['end'] - t['start'] for t in tasks]
work_hours = []
for t in tasks:
    slots = t.get('work_slots', [])
    wh = 0.0
    for slot in slots:
        s = cal_str_to_ts(slot[0])
        e = cal_str_to_ts(slot[1])
        if s is not None and e is not None:
            wh += e - s
    if wh == 0:
        wh = t['duration']
    work_hours.append(wh)

total_work = sum(work_hours)
total_raw = sum(raw_spans)
print(f'总实际工时(sum work_hours): {total_work:.0f}h')
print(f'总原始跨度(sum raw_spans): {total_raw:.0f}h')
print(f'跨度/工时比: {total_raw/total_work:.2f} (越接近1越好, >1说明有浪费)')
print(f'浪费在跨度上的时间: {total_raw - total_work:.0f}h')
print()

# 2. 按工种统计
print('=== 2. 按工种统计 ===')
from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
from engine_plan.decoder import _build_trade_code_map, _normalize_trade, reset_trade_cache

projects = read_excel(str(PROJECT_ROOT / '测试数据_项目_v2.xlsx'))
workers = read_workers(str(PROJECT_ROOT / '测试数据_人员.xlsx'))
trade_index = build_worker_trade_index(workers)
trade_code_map = _build_trade_code_map(trade_index)
reset_trade_cache()

trade_stats = defaultdict(lambda: {'count': 0, 'work_h': 0.0, 'raw_h': 0.0, 'people': 0})
for trade, wlist in trade_index.items():
    trade_stats[trade]['people'] = len(wlist)

for t in tasks:
    slots = t.get('work_slots', [])
    wh = 0.0
    for slot in slots:
        s = cal_str_to_ts(slot[0])
        e = cal_str_to_ts(slot[1])
        if s is not None and e is not None:
            wh += e - s
    if wh == 0:
        wh = t['duration']

    for trade, cnt in t.get('workers', {}).items():
        normalized = _normalize_trade(trade, trade_code_map, trade_index)
        trade_stats[normalized]['count'] += 1
        trade_stats[normalized]['work_h'] += wh * cnt
        trade_stats[normalized]['raw_h'] += (t['end'] - t['start']) * cnt

print(f'{"工种":12s} {"人数":4s} {"工序":4s} {"需求人时":10s} {"可用人时":10s} {"利用率":8s}')
total_demand = 0
total_available = 0
for trade, s in sorted(trade_stats.items(), key=lambda x: x[1]['work_h'], reverse=True):
    available = s['people'] * makespan
    util = s['work_h'] / available * 100 if available > 0 else 0
    total_demand += s['work_h']
    total_available += available
    print(f'{trade:12s} {s["people"]:4d} {s["count"]:4d} {s["work_h"]:10.0f}h {available:10.0f}h {util:7.1f}%')

print(f'{"合计":12s} {sum(s["people"] for s in trade_stats.values()):4d} {"":4s} {total_demand:10.0f}h {total_available:10.0f}h {total_demand/total_available*100:7.1f}%')
print()

# 3. 时间线负载分析
print('=== 3. 时间线负载分析(按天) ===')
hour_buckets = defaultdict(float)
for t in tasks:
    slots = t.get('work_slots', [])
    for slot in slots:
        s = cal_str_to_ts(slot[0])
        e = cal_str_to_ts(slot[1])
        if s is None or e is None:
            continue
        n_workers = sum(t.get('workers', {}).values())
        h = int(s)
        while h < e:
            overlap = min(h + 1, e) - max(h, s)
            if overlap > 0:
                hour_buckets[h] += n_workers * overlap
            h += 1

if hour_buckets:
    max_h = max(hour_buckets.keys())
    print(f'每天工作负载 (30人 x 8h = 240人时/天最大):')
    low_days = 0
    for day in range(int(max_h / 24) + 2):
        day_start = day * 24
        day_end = day_start + 24
        day_total = sum(v for h, v in hour_buckets.items() if day_start <= h < day_end)
        if day_total > 0:
            util = day_total / (30 * 8) * 100
            bar = '#' * max(1, int(util / 5))
            dow = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][(day + 4) % 7]
            flag = ' <--- 低负载' if util < 30 else ''
            print(f'  Day{day+1:3d} ({dow}): {day_total:6.0f}人时  {util:5.1f}% {bar}{flag}')
            if util < 30:
                low_days += 1
    print(f'\n低负载天数(<30%): {low_days}')

# 4. 工序间隔分析
print()
print('=== 4. 项目内工序间隔分析 ===')
proj_tasks = defaultdict(list)
for t in tasks:
    proj_tasks[t['project']].append(t)

gaps = []
for proj, pts in proj_tasks.items():
    pts.sort(key=lambda x: x['start'])
    for i in range(1, len(pts)):
        gap = pts[i]['start'] - pts[i-1]['end']
        if gap > 0.1:
            gaps.append({
                'project': proj,
                'from': pts[i-1]['id'],
                'to': pts[i]['id'],
                'gap': gap,
            })

if gaps:
    total_gap = sum(g['gap'] for g in gaps)
    print(f'项目内工序间有间隔: {len(gaps)}处')
    print(f'总间隔时间: {total_gap:.0f}h ({total_gap/8:.0f}工作天)')
    print(f'平均间隔: {total_gap/len(gaps):.1f}h')
    big_gaps = [g for g in gaps if g['gap'] > 24]
    print(f'大于3天的间隔: {len(big_gaps)}处')
    if big_gaps:
        big_gaps.sort(key=lambda x: x['gap'], reverse=True)
        for g in big_gaps[:10]:
            print(f'  {g["project"]}: {g["from"]} -> {g["to"]} 间隔{g["gap"]:.1f}h ({g["gap"]/8:.1f}天)')

# 5. 并行度分析
print()
print('=== 5. 并行度分析 ===')
parallel_buckets = defaultdict(int)
for t in tasks:
    slots = t.get('work_slots', [])
    for slot in slots:
        s = cal_str_to_ts(slot[0])
        e = cal_str_to_ts(slot[1])
        if s is None or e is None:
            continue
        h = int(s)
        while h < e:
            overlap = min(h + 1, e) - max(h, s)
            if overlap > 0:
                parallel_buckets[h] += 1
            h += 1

if parallel_buckets:
    active_hours = len(parallel_buckets)
    total_hours = int(makespan)
    idle_hours = total_hours - active_hours
    vals = list(parallel_buckets.values())
    print(f'有工序运行的工作小时: {active_hours} / {total_hours}')
    print(f'完全无工序的小时(纯闲置): {idle_hours} ({idle_hours/total_hours*100:.0f}%)')
    print(f'平均并行工序数: {sum(vals)/len(vals):.1f}')
    print(f'最大并行工序数: {max(vals)}')
    print(f'并行<3的小时: {sum(1 for v in vals if v < 3)} ({sum(1 for v in vals if v < 3)/len(vals)*100:.0f}%)')

# 6. 跨项目依赖等待分析
print()
print('=== 6. 跨项目依赖等待分析 ===')
proj_map = {p.id: p for p in projects}
cross_dep_count = 0
cross_dep_waiting = 0
for t in tasks:
    p = proj_map.get(t['project'])
    if not p:
        continue
    for s in p.steps:
        if s.end_node == t['step'] and s.dep_proj and s.dep_step is not None:
            cross_dep_count += 1
            # 找依赖工序
            dep_task = None
            for dt in tasks:
                if dt['project'] == s.dep_proj and dt['step'] == s.dep_step:
                    dep_task = dt
                    break
            if dep_task:
                wait = t['start'] - dep_task['end']
                if wait > 0.1:
                    cross_dep_waiting += wait
                    if wait > 24:
                        print(f'  {t["id"]} 等待 {dep_task["id"]} 完成后 {wait:.1f}h ({wait/8:.1f}天) 才开始')

print(f'跨项目依赖总数: {cross_dep_count}')
print(f'跨项目依赖等待总时间: {cross_dep_waiting:.0f}h ({cross_dep_waiting/8:.0f}工作天)')
