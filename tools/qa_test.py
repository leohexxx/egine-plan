"""V6 QA Batch Test — 5 runs with analysis"""
import sys, time, os, json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def main():
    # 只在脚本真正执行时调整编码，避免 pytest 导入模块时替换并关闭捕获流。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
    from engine_plan.working_calendar import WorkingCalendar
    from engine_plan.orchestrator import two_level_schedule
    from engine_plan.ga import GAConfig

    projects = read_excel(str(PROJECT_ROOT / '测试数据_项目_v2.xlsx'))
    workers = read_workers(str(PROJECT_ROOT / '测试数据_人员.xlsx'))
    trade_index = build_worker_trade_index(workers)

    config = {'default': {'Monday': [['08:00','12:00'],['14:00','18:00']],
        'Tuesday': [['08:00','12:00'],['14:00','18:00']],
        'Wednesday': [['08:00','12:00'],['14:00','18:00']],
        'Thursday': [['08:00','12:00'],['14:00','18:00']],
        'Friday': [['08:00','12:00'],['14:00','18:00']],
        'Saturday': [],'Sunday': []},'overtime_threshold': 4,'overrides': {}}
    calendar = WorkingCalendar(config, base_date='2026-06-19')

    results = []
    for run_id in range(1, 6):
        ga_config = GAConfig(pop_size=12, max_gens=12, seed=run_id*10)
        t0 = time.time()
        result = two_level_schedule(projects, workers, trade_index, mode='min_time',
            ga_config=ga_config, cache=None, event_id=None, seed_ratio=0.0,
            calendar=calendar, do_bottleneck=True)
        elapsed = time.time() - t0
        r = {
            'run': run_id, 'seed': run_id*10,
            'makespan': result.makespan if result else 0,
            'effort': result.effort_makespan if result else 0,
            'steps': len(result.step_schedules) if result else 0,
            'eff': result.bottleneck.efficiency if result and result.bottleneck else 0,
            'bn': result.bottleneck.primary_bottleneck if result and result.bottleneck else '',
            'theo': result.bottleneck.theoretical_makespan if result and result.bottleneck else 0,
            'actual': result.bottleneck.actual_makespan if result and result.bottleneck else 0,
            'time': round(elapsed, 1),
            'utils': {t: round(u,3) for t,u in (result.trade_utilization or {}).items()},
        }
        results.append(r)
        ok = 'OK' if r['steps']==439 and r['eff']<=1.0 else 'FAIL'
        print(f'Run {run_id} (s={r["seed"]}): {ok} steps={r["steps"]} span={r["makespan"]:.0f}h eff={r["eff"]:.3f} bn={r["bn"]} t={r["time"]:.0f}s')
        for t,u in sorted(r['utils'].items(), key=lambda x:x[1], reverse=True):
            print(f'  {t}: {u:.1%}')

    print()
    makes = [r['makespan'] for r in results if r['steps']==439]
    effs = [r['eff'] for r in results if r['steps']==439]
    if makes:
        print(f'--- SUMMARY ({len(makes)} valid runs) ---')
        print(f'  makespan:   min={min(makes):.0f}h max={max(makes):.0f}h avg={sum(makes)/len(makes):.0f}h')
        print(f'  efficiency: min={min(effs):.3f} max={max(effs):.3f} avg={sum(effs)/len(effs):.3f}')
        print(f'  eff>1.0:    {sum(1 for e in effs if e>1.0)}/{len(effs)}')
        print(f'  util>1.0:   {sum(1 for r in results if r["steps"]==439 and any(u>1.0 for u in r["utils"].values()))}/{len(effs)}')
    failed = sum(1 for r in results if r['steps']!=439)
    print(f'  failed:     {failed}/{len(results)}')


if __name__ == '__main__':
    main()
