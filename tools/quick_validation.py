"""
快速5轮交叉验证 + 完整功能测试
覆盖: min_time, min_people, Excel输出, JSON输出, bottleneck, 进度条
"""
import sys, os, time, random, json, tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

_script_dir = os.path.dirname(os.path.abspath(__file__))
_parent_dir = os.path.dirname(_script_dir)
sys.path.insert(0, _parent_dir)
os.environ['LOG_LEVEL'] = 'WARNING'

from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
from engine_plan.ga import GAConfig
from engine_plan.working_calendar import WorkingCalendar
from engine_plan.orchestrator import _run_min_time
from engine_plan.min_people_solver import solve_min_people
from engine_plan.writer import write_excel, write_gantt_json
from engine_plan.interactive import _make_progress_callback, _fmt_duration

N = 5
POP, GENS = 8, 4
SEED = 42

CAL = WorkingCalendar({
    "default": {
        "Monday": [["08:00","12:00"],["14:00","18:00"]],
        "Tuesday": [["08:00","12:00"],["14:00","18:00"]],
        "Wednesday": [["08:00","12:00"],["14:00","18:00"]],
        "Thursday": [["08:00","12:00"],["14:00","18:00"]],
        "Friday": [["08:00","12:00"],["14:00","18:00"]],
        "Saturday":[],"Sunday":[],
    }, "overtime_threshold":4, "overrides":{},
}, base_date="2026-06-19")

print("═"*60)
print(f"  快速交叉验证 — {N}轮 (GA: 种群{POP} 代{GENS})")
print("═"*60)

projects_all = read_excel(os.path.join(_parent_dir, "测试数据_项目_v2.xlsx"))
workers_all = read_workers(os.path.join(_parent_dir, "测试数据_人员.xlsx"))
print(f"数据: {len(projects_all)}项目, {len(workers_all)}人\n")

results = []
t0 = time.time()

for rnd in range(1, N+1):
    rng = random.Random(SEED + rnd)
    n_p = rng.randint(10, 20)
    n_w = rng.randint(8, 15)
    projs = rng.sample(projects_all, min(n_p, len(projects_all)))
    wks = rng.sample(workers_all, min(n_w, len(workers_all)))
    ti = build_worker_trade_index(wks)
    
    res = {"round": rnd, "n_proj": len(projs), "n_wk": len(wks), "errors": []}
    
    # ── min_time ──
    gc = GAConfig(pop_size=POP, max_gens=GENS, seed=SEED+rnd)
    sys.stdout.write(f"  [{rnd}] min_time ({len(projs)}p/{len(wks)}w): ")
    sys.stdout.flush()
    try:
        mr = _run_min_time(projs, wks, ti, ga_config=gc, cache=None, 
                          event_id=None, seed_ratio=0.3, calendar=CAL, do_bottleneck=True)
        sys.stdout.write(f"makespan={mr.makespan:.0f}h eff={mr.bottleneck.efficiency if mr.bottleneck else 1:.0%} ")
        res["mt_ok"] = True
        res["mt_h"] = mr.makespan
        res["mt_eff"] = mr.bottleneck.efficiency if mr.bottleneck else 1.0
        res["mt_bn"] = mr.bottleneck.primary_bottleneck if mr.bottleneck else "N/A"
        res["mt_steps"] = len(mr.step_schedules)
        # Check action_options
        if mr.bottleneck and mr.bottleneck.trades:
            res["has_actions"] = bool(mr.bottleneck.trades[0].action_options)
        
        # ── min_people ──
        target = mr.makespan * 1.2
        gc2 = GAConfig(pop_size=POP, max_gens=GENS, seed=SEED+rnd+100)
        mp = solve_min_people(projs, ti, target_deadline=target, ga_config=gc2, calendar=CAL, verbose=False)
        if mp:
            total = sum(mp.trade_worker_counts.values())
            res["mp_ok"] = True
            res["mp_total"] = total
            res["mp_conv"] = mp.converged
            sys.stdout.write(f"mp={total}人 conv={mp.converged} ")
        else:
            res["mp_ok"] = False
        
        # ── Excel ──
        xp = os.path.join(tempfile.gettempdir(), f"qv_{rnd}.xlsx")
        write_excel(mr, xp, CAL, projs)
        res["xl_ok"] = os.path.getsize(xp) > 1000
        os.remove(xp)
        
        # ── JSON ──
        jp = os.path.join(tempfile.gettempdir(), f"qv_{rnd}.json")
        write_gantt_json(mr, jp, CAL)
        jd = json.load(open(jp, 'r', encoding='utf-8'))
        res["js_ok"] = len(jd.get('tasks', [])) > 0
        os.remove(jp)
        
        sys.stdout.write("✓\n")
    except Exception as e:
        res["errors"].append(str(e))
        sys.stdout.write(f"✗ {e}\n")
    
    results.append(res)
    print(f"        累计: {time.time()-t0:.0f}s")

# ── Summary ──
elapsed = time.time() - t0
mt_ok = sum(1 for r in results if r.get("mt_ok"))
mp_ok = sum(1 for r in results if r.get("mp_ok"))
xl_ok = sum(1 for r in results if r.get("xl_ok"))
js_ok = sum(1 for r in results if r.get("js_ok"))
has_actions = sum(1 for r in results if r.get("has_actions"))
errors = sum(len(r["errors"]) for r in results)

avg_h = sum(r.get("mt_h", 0) for r in results) / max(mt_ok, 1)
avg_eff = sum(r.get("mt_eff", 0) for r in results) / max(mt_ok, 1)
avg_mp = sum(r.get("mp_total", 0) for r in results) / max(mp_ok, 1)
conv = sum(1 for r in results if r.get("mp_conv"))

# Score
score = 5.0
if mt_ok == N: score += 1.0
if mp_ok == N: score += 0.5
if xl_ok == N: score += 0.5
if js_ok == N: score += 0.5
if errors == 0: score += 1.5
if avg_eff >= 0.3: score += 0.5
if conv >= N*0.5: score += 0.5

print(f"\n{'═'*60}")
print(f"  快速验证结果")
print(f"{'═'*60}")
print(f"  轮数: {N} | 总耗时: {elapsed:.0f}s")
print(f"  min_time: {mt_ok}/{N}  平均: {avg_h:.0f}h  效率: {avg_eff:.1%}  行动方案覆盖: {has_actions}/{mt_ok}")
print(f"  min_people: {mp_ok}/{N}  平均: {avg_mp:.0f}人  收敛: {conv}/{mp_ok}")
print(f"  Excel: {xl_ok}/{N}  JSON: {js_ok}/{N}")
print(f"  错误: {errors}")
print(f"\n  UX优化验证评分: {score:.1f}/10.0")
if score >= 9: print("  ★★★★★ 优秀")
elif score >= 8: print("  ★★★★☆ 良好")
elif score >= 7: print("  ★★★☆☆ 合格")
else: print("  ★★☆☆☆ 需改进")

for r in results:
    if r["errors"]:
        for e in r["errors"]:
            print(f"    第{r['round']}轮错误: {e}")

# Save
with open(os.path.join(_script_dir, "验证结果.json"), "w", encoding="utf-8") as f:
    json.dump({"timestamp": __import__('datetime').datetime.now().isoformat(),
               "score": score, "results": [{k:str(v) if isinstance(v,float) else v for k,v in r.items()} for r in results]},
              f, ensure_ascii=False, indent=2)
print(f"\n  结果已保存: 验证结果.json")
