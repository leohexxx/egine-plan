"""用户确认的排程业务规则回归测试。"""
from openpyxl import Workbook
import pytest

from engine_plan.bottleneck import BottleneckAnalyzer, _compute_dag_lower_bound
from engine_plan.decoder import parallel_sgs
from engine_plan.force_scheduler import (
    build_overtime_calendar_config,
    evaluate_daily_hour_limits,
    force_schedule_to_deadline,
)
from engine_plan.ga import GAConfig
from engine_plan.min_people_solver import MinPeopleResult, solve_min_people
from engine_plan.models import (
    Project,
    ScheduleResult,
    Step,
    StepSchedule,
    Worker,
    WorkerAssign,
)
from engine_plan.planning_options import (
    calculate_extra_workers,
    precompute_planning_options,
)
from engine_plan.reader import read_excel
from engine_plan.working_calendar import WorkingCalendar


def _write_minimal_project(path, duration, codes="DG1,DG2,QG1", count=3):
    workbook = Workbook()
    basic = workbook.active
    basic.title = "基本信息"
    for column in range(1, 16):
        basic.cell(1, column, f"h{column}")
    basic.cell(2, 1, "P1")
    basic.cell(2, 2, "测试项目")
    basic.cell(2, 10, "一厂")

    workbook.create_sheet("工机具及材料")
    jobs = workbook.create_sheet("工种投入")
    jobs.append(["项目", "工种", "人数"])
    jobs.append(["P1", "DG-电工", 2])
    jobs.append(["P1", "QG-钳工", 1])

    steps = workbook.create_sheet("工时工序")
    steps.append([f"h{column}" for column in range(1, 21)])
    row = [None] * 20
    row[0] = "P1"
    row[3] = "一厂"
    row[5] = 1
    row[6] = 2
    row[9] = "是"
    row[12] = "联合检修"
    row[15] = codes
    row[16] = count
    row[17] = duration
    steps.append(row)
    workbook.save(path)


def test_invalid_duration_warns_and_uses_default(tmp_path, caplog):
    path = tmp_path / "invalid-duration.xlsx"
    _write_minimal_project(path, "错误时间")

    projects = read_excel(str(path))

    assert len(projects[0].steps) == 1
    assert projects[0].steps[0].duration == 1.0
    assert "使用默认 1h 并继续排程" in caplog.text


def test_negative_duration_does_not_silently_become_positive(tmp_path, caplog):
    path = tmp_path / "negative-duration.xlsx"
    _write_minimal_project(path, "-2h")

    step = read_excel(str(path))[0].steps[0]

    assert step.duration == 1.0
    assert "'-2h' 无效" in caplog.text


def test_scientific_duration_is_parsed_as_the_written_value(tmp_path):
    path = tmp_path / "scientific-duration.xlsx"
    _write_minimal_project(path, "1E2H")

    step = read_excel(str(path))[0].steps[0]

    assert step.duration == 100.0


def test_exact_trade_formula_overrides_inconsistent_total(tmp_path, caplog):
    path = tmp_path / "exact-workers.xlsx"
    _write_minimal_project(path, 2.0, codes="DG1,DG2,QG1", count=99)

    step = read_excel(str(path))[0].steps[0]

    assert step.worker_count == 3
    assert {item.trade: item.count for item in step.workers} == {
        "DG": 2,
        "QG": 1,
    }
    assert "按人员代码中的精确工种人数排程" in caplog.text


def test_three_people_two_trades_all_work_full_step_duration():
    project = Project(
        id="P1",
        name="P1",
        steps=[
            Step(
                id=1,
                step_index=1,
                name="联合检修",
                duration=2.0,
                start_node=1,
                end_node=2,
                workers=[
                    WorkerAssign("DG", 2),
                    WorkerAssign("QG", 1),
                ],
                worker_count=3,
            )
        ],
    )
    workers = [
        Worker("电工A", {"DG-电工"}),
        Worker("电工B", {"DG-电工"}),
        Worker("钳工A", {"QG-钳工"}),
    ]
    trade_index = {
        "DG-电工": workers[:2],
        "QG-钳工": workers[2:],
    }

    result = parallel_sgs(
        [project], ["P1"], workers, trade_index, calendar=None
    )
    step = result.step_schedules[("P1", 2)]

    assert len(step.assigned_names) == 3
    assert step.workers_used == {"DG-电工": 2, "QG-钳工": 1}
    assert step.occupied_intervals == [(0.0, 2.0)]


def test_multi_skilled_worker_is_not_double_counted_across_trades():
    project = Project(
        id="P1",
        name="P1",
        steps=[
            Step(
                id=1,
                step_index=1,
                name="联合检修",
                duration=2.0,
                start_node=1,
                end_node=2,
                # 故意先写钳工，验证不会因公式顺序抢走唯一组合。
                workers=[
                    WorkerAssign("QG", 1),
                    WorkerAssign("DG", 2),
                ],
                worker_count=3,
            )
        ],
    )
    multi = Worker("多能工", {"DG-电工", "QG-钳工"})
    electrician = Worker("电工A", {"DG-电工"})
    fitter = Worker("钳工A", {"QG-钳工"})
    workers = [multi, electrician, fitter]

    result = parallel_sgs(
        [project],
        ["P1"],
        workers,
        {
            "DG-电工": [multi, electrician],
            "QG-钳工": [multi, fitter],
        },
    )
    step = result.step_schedules[("P1", 2)]

    assert len(set(step.assigned_names)) == 3
    assert step.workers_used == {"DG-电工": 2, "QG-钳工": 1}


def test_familiarity_does_not_change_worker_shortage_count():
    familiar = Worker(
        name="熟练电工",
        trades={"DG-电工"},
        familiar_zones={"一厂"},
        total_jobs=10,
        zone_job_counts={"一厂": 10},
    )
    newcomer = Worker(name="新电工", trades={"DG-电工"})
    project = Project(
        id="P1",
        name="P1",
        zone="一厂",
        steps=[
            Step(
                id=1,
                step_index=1,
                name="s",
                duration=2,
                start_node=1,
                end_node=2,
                workers=[WorkerAssign("DG", 3)],
                worker_count=3,
            )
        ],
    )

    extra = calculate_extra_workers(
        [project],
        {"DG-电工": [familiar, newcomer]},
        {"DG-电工": 3},
    )

    # 熟悉度只影响排程倾向；3 人需求减 2 名实际人员，缺口就是 1。
    assert extra == {"DG-电工": 1}


def test_extra_worker_count_does_not_double_count_multi_skilled_person():
    multi = Worker("双证人员", {"DG-电工", "QG-钳工"})

    extra = calculate_extra_workers(
        [],
        {
            "DG-电工": [multi],
            "QG-钳工": [multi],
        },
        {
            "DG-电工": 1,
            "QG-钳工": 1,
        },
    )

    assert sum(extra.values()) == 1


def test_bottleneck_uses_actual_headcount_not_familiarity_factor():
    familiar = Worker(
        "熟练电工",
        {"DG-电工"},
        {"一厂"},
        total_jobs=5,
        zone_job_counts={"一厂": 5},
    )
    newcomer = Worker("新电工", {"DG-电工"})
    schedule = ScheduleResult(
        step_schedules={
            ("P1", 2): StepSchedule(
                "P1", 2, 1, "电气",
                start=0.0,
                end=10.0,
                step_duration=10.0,
                workers_used={"DG-电工": 1},
                zone="一厂",
            )
        },
        makespan=10.0,
    )

    report = BottleneckAnalyzer().analyze(
        schedule,
        [Project("P1", "P1", zone="一厂")],
        [familiar, newcomer],
        {"DG-电工": [familiar, newcomer]},
    )

    assert report.trades[0].worker_count == 2
    assert report.trades[0].utilization == pytest.approx(10 / 20, abs=0.001)


def test_bottleneck_missing_trade_reports_shortage_without_division_by_zero():
    schedule = ScheduleResult(
        step_schedules={
            ("P1", 2): StepSchedule(
                "P1", 2, 1, "焊接",
                start=0.0,
                end=2.0,
                step_duration=2.0,
                workers_used={"HJ-焊接": 1},
            )
        },
        makespan=2.0,
    )

    report = BottleneckAnalyzer().analyze(
        schedule,
        [Project("P1", "P1")],
        [],
        {},
    )

    assert report.trades[0].worker_count == 0
    assert report.trades[0].recommendation == "建议增加 1 名HJ-焊接人员"


def test_planning_options_are_precomputed_before_selection():
    shortest = ScheduleResult(makespan=80.0)
    target_schedule = ScheduleResult(makespan=64.0)
    project = Project(id="P1", name="P1", zone="一厂")
    worker = Worker(name="电工A", trades={"DG-电工"})
    calls = {"people": 0}

    def people_runner(deadline):
        calls["people"] += 1
        return MinPeopleResult(
            schedule=target_schedule,
            target_deadline=deadline,
            actual_makespan=deadline,
            converged=True,
            trade_worker_counts={"DG-电工": 2},
        )

    planning = precompute_planning_options(
        [project],
        [worker],
        {"DG-电工": [worker]},
        target_deadline=64.0,
        cached_shortest=shortest,
        min_people_runner=people_runner,
    )

    assert set(planning.options) == {
        "shortest",
        "add_people",
        "extend_deadline",
    }
    assert calls["people"] == 1
    assert planning.options["extend_deadline"].extension_hours == 16.0
    assert planning.options["add_people"].schedule is target_schedule
    planning.select("extend_deadline")
    planning.select("add_people")
    assert calls["people"] == 1


def test_planning_options_reject_non_finite_deadline_before_running():
    calls = {"time": 0}

    def time_runner():
        calls["time"] += 1
        return ScheduleResult(makespan=8.0)

    with pytest.raises(ValueError, match="有限数"):
        precompute_planning_options(
            [],
            [],
            {},
            target_deadline=float("nan"),
            min_time_runner=time_runner,
        )

    assert calls["time"] == 0


def test_min_people_rejects_nonpositive_deadline():
    with pytest.raises(ValueError, match="大于 0 的有限数"):
        solve_min_people([], {}, 0)


def test_overtime_feedback_checks_each_person_and_trade_limit():
    schedule = ScheduleResult(
        step_schedules={
            ("P1", 2): StepSchedule(
                proj_id="P1",
                step_end_node=2,
                step_id=1,
                step_name="焊接",
                assigned_names=["焊工A"],
                assigned_trades={"焊工A": "HJ-焊接"},
                occupied_intervals=[(8.0, 12.0), (14.0, 20.0)],
            )
        }
    )

    assert evaluate_daily_hour_limits(
        schedule, {"HJ-焊接": 10.0}
    ) == []
    violations = evaluate_daily_hour_limits(
        schedule, {"HJ-焊接": 8.0}
    )
    assert len(violations) == 1
    assert "工作 10.0h" in violations[0]


def test_overtime_feedback_sums_multi_trade_work_per_person_day():
    schedule = ScheduleResult(
        step_schedules={
            ("P1", 2): StepSchedule(
                "P1", 2, 1, "电气",
                assigned_names=["多能工"],
                assigned_trades={"多能工": "DG-电工"},
                occupied_intervals=[(8.0, 14.0)],
            ),
            ("P1", 3): StepSchedule(
                "P1", 3, 2, "钳工",
                assigned_names=["多能工"],
                assigned_trades={"多能工": "QG-钳工"},
                occupied_intervals=[(14.0, 20.0)],
            ),
        }
    )

    violations = evaluate_daily_hour_limits(
        schedule, {"DG-电工": 12.0, "QG-钳工": 8.0}
    )

    assert len(violations) == 1
    assert "工作 12.0h" in violations[0]
    assert "最低填写上限 8.0h" in violations[0]


def test_overtime_deadline_is_compared_in_working_days(monkeypatch):
    import engine_plan.force_scheduler as force_module

    monkeypatch.setattr(
        force_module,
        "_run_min_time",
        lambda **kwargs: ScheduleResult(
            makespan=12.0,
            total_calendar_days=1.0,
        ),
    )
    worker = Worker("焊工A", {"HJ-焊接"})

    result = force_schedule_to_deadline(
        [],
        [worker],
        {"HJ-焊接": [worker]},
        target_hours=8.0,  # 1个标准工作日
        ga_config=GAConfig(pop_size=1, max_gens=1),
        daily_hour_limits={"HJ-焊接": 12.0},
        verbose=False,
    )

    assert result.makespan_days == 1.0
    assert result.deadline_achievable is True


def test_decoder_defaults_to_eight_hour_daily_limit():
    project = Project(
        id="P1",
        name="P1",
        steps=[
            Step(
                1, 1, "第一步", 6.0, 1, 2,
                workers=[WorkerAssign("HJ", 1)],
                worker_count=1,
            ),
            Step(
                2, 2, "第二步", 6.0, 2, 3,
                workers=[WorkerAssign("HJ", 1)],
                worker_count=1,
            ),
        ],
    )
    worker = Worker("焊工A", {"HJ-焊接"})
    calendar = WorkingCalendar(
        build_overtime_calendar_config(12.0),
        base_date="2026-07-27",
    )

    result = parallel_sgs(
        [project],
        ["P1"],
        [worker],
        {"HJ-焊接": [worker]},
        calendar=calendar,
    )

    assert len(result.step_schedules) == 2
    assert evaluate_daily_hour_limits(
        result, {"HJ-焊接": 8.0}
    ) == []
    second = result.step_schedules[("P1", 3)]
    assert second.start >= 32.0  # 下一工作日08:00，而非首日继续加班


def test_global_dag_lower_bound_uses_exact_cross_project_step():
    project_a = Project(
        id="A",
        name="A",
        steps=[
            Step(1, 1, "A-short", 2.0, 1, 2),
            Step(2, 2, "A-long", 4.0, 1, 3),
        ],
    )
    project_b = Project(
        id="B",
        name="B",
        steps=[
            Step(
                3, 1, "B", 3.0, 1, 2,
                dep_proj="A", dep_step=2,
            )
        ],
    )

    # B only depends on A-short (2h), so the cross-project path is 2+3=5h.
    assert _compute_dag_lower_bound([project_a, project_b]) == 5.0
