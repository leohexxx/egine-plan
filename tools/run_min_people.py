"""min_people 模式: 给定工期,求每工种最少需要多少人"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import warnings, traceback
warnings.filterwarnings('ignore')
os.environ['LOG_LEVEL'] = 'ERROR'

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    from engine_plan.reader import read_excel, read_workers, build_worker_trade_index
    from engine_plan.ga import GAConfig
    from engine_plan.working_calendar import WorkingCalendar
    from engine_plan.min_people_solver import solve_min_people

    projects = read_excel(os.path.join(PROJECT_ROOT, '测试数据_项目_v2.xlsx'))
    workers = read_workers(os.path.join(PROJECT_ROOT, '测试数据_人员.xlsx'))
    trade_index = build_worker_trade_index(workers)

    cal_config = {
        'default': {
            'Monday': [['08:00','12:00'],['14:00','18:00']],
            'Tuesday': [['08:00','12:00'],['14:00','18:00']],
            'Wednesday': [['08:00','12:00'],['14:00','18:00']],
            'Thursday': [['08:00','12:00'],['14:00','18:00']],
            'Friday': [['08:00','12:00'],['14:00','18:00']],
            'Saturday': [], 'Sunday': [],
        },
        'overtime_threshold': 4, 'overrides': {},
    }
    calendar = WorkingCalendar(cal_config, base_date='2026-06-19')

    print('目标工期: 211h')
    print()

    result = solve_min_people(
        projects, trade_index,
        target_deadline=211.0,
        calendar=calendar,
        ga_config=GAConfig(pop_size=10, max_gens=10, seed=42, early_stop_gens=5),
        max_iterations=5,
    )

    print()
    print('=== 每工种最少需要人数 ===')
    for trade in sorted(trade_index.keys()):
        need = result.trade_worker_counts.get(trade, 0)
        have = len(trade_index.get(trade, []))
        gap = max(0, need - have)
        print(f'  {trade}: 需{need}人 (现有{have}, 缺{gap})')


if __name__ == '__main__':
    main()
