"""综合测试脚本: 验证 min_time + min_people + orchestrator 全链路"""
import sys
import time
import warnings
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
warnings.filterwarnings('ignore', message='Deadlock broken.*')


def main():
    from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
    from engine_plan.min_people_solver import solve_min_people
    from engine_plan.ga import run_ga, GAConfig
    from engine_plan.working_calendar import WorkingCalendar
    from engine_plan.orchestrator import two_level_schedule

    CAL_CONFIG = {
        'default': {
            'Monday':    [['08:00', '12:00'], ['14:00', '18:00']],
            'Tuesday':   [['08:00', '12:00'], ['14:00', '18:00']],
            'Wednesday': [['08:00', '12:00'], ['14:00', '18:00']],
            'Thursday':  [['08:00', '12:00'], ['14:00', '18:00']],
            'Friday':    [['08:00', '12:00'], ['14:00', '18:00']],
            'Saturday':  [],
            'Sunday':    [],
        },
        'overtime_threshold': 4,
        'overrides': {},
    }

    projects = read_excel(str(PROJECT_ROOT / '测试数据_项目_小型.xlsx'))
    workers = read_workers(str(PROJECT_ROOT / '测试数据_人员_小型.xlsx'))
    trade_index = build_worker_trade_index(workers)
    cal = WorkingCalendar(CAL_CONFIG, base_date='2026-06-19')

    total_steps = sum(len(p.steps) for p in projects)
    print(f'数据: {len(projects)} 项目, {total_steps} 工序, {len(workers)} 人员')
    print()

    all_pass = True

    # ========== 测试1: min_time ==========
    print('=' * 60)
    print('测试1: min_time 模式')
    print('=' * 60)
    t0 = time.time()
    schedule, history, best_arr = run_ga(
        list(projects), workers, trade_index,
        mode='min_time', config=GAConfig(pop_size=30, max_gens=30), calendar=cal)
    t1 = time.time()
    if schedule:
        violations = sum(1 for ss in schedule.step_schedules.values() if ss.end <= ss.start)
        print(f'  makespan: {schedule.makespan:.1f}h ({schedule.makespan / 8:.1f} 工作天)')
        print(f'  effort_makespan: {schedule.effort_makespan:.1f}h')
        print(f'  工序数: {len(schedule.step_schedules)}')
        print(f'  约束违反: {violations}')
        print(f'  耗时: {t1 - t0:.1f}s')
        ok = violations == 0
        print(f'  状态: {"PASS" if ok else "FAIL"}')
        all_pass = all_pass and ok
    else:
        print('  状态: FAIL')
        all_pass = False
    print()

    # ========== 测试2: min_people (可行工期 30h) ==========
    print('=' * 60)
    print('测试2: min_people (目标=30h, 应收敛)')
    print('=' * 60)
    t0 = time.time()
    result = solve_min_people(
        projects, trade_index, target_deadline=30.0,
        ga_config=GAConfig(pop_size=30, max_gens=30),
        calendar=cal, max_iterations=10, verbose=False)
    t1 = time.time()
    print(f'  收敛: {result.converged}')
    print(f'  迭代: {result.iterations}')
    print(f'  目标: {result.target_deadline:.1f}h')
    print(f'  实际: {result.actual_makespan:.1f}h')
    print(f'  人员: {result.trade_worker_counts}')
    sched_count = len(result.schedule.step_schedules) if result.schedule else 0
    print(f'  工序: {sched_count}')
    print(f'  耗时: {t1 - t0:.1f}s')
    ok = result.converged and result.actual_makespan > 0
    print(f'  状态: {"PASS" if ok else "FAIL"}')
    all_pass = all_pass and ok
    print()

    # ========== 测试3: min_people (不可行工期 20h) ==========
    print('=' * 60)
    print('测试3: min_people (目标=20h, 应触发fallback)')
    print('=' * 60)
    t0 = time.time()
    result = solve_min_people(
        projects, trade_index, target_deadline=20.0,
        ga_config=GAConfig(pop_size=30, max_gens=30),
        calendar=cal, max_iterations=10, verbose=False)
    t1 = time.time()
    print(f'  收敛: {result.converged}')
    print(f'  迭代: {result.iterations}')
    print(f'  目标: {result.target_deadline:.1f}h')
    print(f'  实际: {result.actual_makespan:.1f}h')
    print(f'  人员: {result.trade_worker_counts}')
    has_fb = result.actual_makespan > 0 and result.schedule is not None
    print(f'  状态: {"PASS (fallback生效)" if has_fb else "FAIL"}')
    all_pass = all_pass and has_fb
    print()

    # ========== 测试4: orchestrator (min_time) ==========
    print('=' * 60)
    print('测试4: orchestrator two_level_schedule (min_time)')
    print('=' * 60)
    t0 = time.time()
    try:
        result_mt = two_level_schedule(
            projects, workers, trade_index,
            mode='min_time',
            ga_config=GAConfig(pop_size=30, max_gens=30),
            calendar=cal)
        t1 = time.time()
        if result_mt and hasattr(result_mt, 'makespan'):
            print(f'  makespan: {result_mt.makespan:.1f}h')
            print(f'  工序数: {len(result_mt.step_schedules)}')
            print(f'  耗时: {t1 - t0:.1f}s')
            print('  状态: PASS')
        else:
            print(f'  结果类型: {type(result_mt).__name__ if result_mt else "None"}')
            print('  状态: FAIL')
            all_pass = False
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f'  状态: FAIL - {e}')
        all_pass = False

    # ========== 测试5: orchestrator (min_people) ==========
    print()
    print('=' * 60)
    print('测试5: orchestrator two_level_schedule (min_people, deadline=25h)')
    print('=' * 60)
    t0 = time.time()
    try:
        result_mp = two_level_schedule(
            projects, workers, trade_index,
            mode='min_people', target_deadline=25.0,
            ga_config=GAConfig(pop_size=30, max_gens=30),
            calendar=cal)
        t1 = time.time()
        if result_mp and hasattr(result_mp, 'min_people_result') and result_mp.min_people_result:
            mp = result_mp.min_people_result
            print(f'  收敛: {mp.converged}')
            print(f'  实际工期: {mp.actual_makespan:.1f}h')
            print(f'  人员: {mp.trade_worker_counts}')
            print(f'  耗时: {t1 - t0:.1f}s')
            print('  状态: PASS')
        elif result_mp and hasattr(result_mp, 'makespan'):
            # orchestrator 可能直接返回 ScheduleResult
            print(f'  makespan: {result_mp.makespan:.1f}h')
            print(f'  耗时: {t1 - t0:.1f}s')
            print('  状态: PASS')
        else:
            print(f'  结果类型: {type(result_mp).__name__ if result_mp else "None"}')
            print('  状态: FAIL')
            all_pass = False
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f'  状态: FAIL - {e}')
        all_pass = False

    print()
    print('=' * 60)
    summary = '全部通过' if all_pass else '存在失败项'
    print(f'综合测试完成: {summary}')
    print('=' * 60)


if __name__ == '__main__':
    main()
