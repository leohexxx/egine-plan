"""
Fitness 模块单元测试

验证:
  - count_cross_day_steps: 跨天工序统计
  - count_team_switches: 班组切换统计
  - calc_zone_penalty: 作业区不熟悉惩罚
  - build_resource_profile: 资源峰值提取
  - fitness_min_time: 适应度计算
"""
import pytest
from engine_plan.models import ScheduleResult, StepSchedule
from engine_plan.fitness import (
    count_cross_day_steps, count_team_switches, calc_zone_penalty,
    build_resource_profile, fitness_min_time,
    P_CROSS_DAY, P_TEAM_SWITCH, P_ZONE_UNFAMILIAR,
)


def make_schedule_entry(pid, node, start, end, duration=None,
                         workers=None, names=None, penalties=None):
    return StepSchedule(
        proj_id=pid, step_end_node=node, step_id=node, step_name=f"s{node}",
        start=start, end=end,
        step_duration=duration if duration else end - start,
        workers_used=workers or {"QG-钳工": 1},
        assigned_names=names or ["W1"],
        zone_penalties=penalties or [],
    )


class TestCountCrossDay:
    def test_no_cross(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry("P1", 1, 8.0, 10.0)
        assert count_cross_day_steps(result) == 0

    def test_cross_day(self):
        result = ScheduleResult()
        # 10:00 → 次日 10:00 (跨天)
        result.step_schedules[("P1", 1)] = make_schedule_entry("P1", 1, 10.0, 34.0)
        assert count_cross_day_steps(result) == 1


class TestCountTeamSwitches:
    def test_no_switch(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry(
            "P1", 1, 8.0, 10.0, names=["W1", "W2"])
        result.step_schedules[("P1", 2)] = make_schedule_entry(
            "P1", 2, 10.0, 12.0, names=["W1", "W2"])
        assert count_team_switches(result) == 0

    def test_one_switch(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry(
            "P1", 1, 8.0, 10.0, names=["W1"])
        result.step_schedules[("P2", 1)] = make_schedule_entry(
            "P2", 1, 10.0, 12.0, names=["W1"])
        assert count_team_switches(result) == 1


class TestZonePenalty:
    def test_no_penalty(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry("P1", 1, 8.0, 10.0)
        assert calc_zone_penalty(result) == 0.0

    def test_with_penalty(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry(
            "P1", 1, 8.0, 10.0,
            penalties=[("W1", "zone1", 0.5)])
        assert calc_zone_penalty(result) == 0.5 * P_ZONE_UNFAMILIAR


class TestBuildResourceProfile:
    def test_single_trade(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry(
            "P1", 1, 8.0, 10.0, workers={"QG-钳工": 3})
        result.step_schedules[("P1", 2)] = make_schedule_entry(
            "P1", 2, 10.0, 12.0, workers={"QG-钳工": 2})
        profile = build_resource_profile(result)
        assert profile["QG-钳工"] == 3

    def test_multi_trade(self):
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = make_schedule_entry(
            "P1", 1, 8.0, 10.0, workers={"QG-钳工": 2, "HJ-焊接": 1})
        profile = build_resource_profile(result)
        assert profile["QG-钳工"] == 2
        assert profile["HJ-焊接"] == 1


class TestFitnessMinTime:
    def test_basic_fitness(self):
        result = ScheduleResult()
        result.makespan = 100.0
        result.trade_utilization = {"QG-钳工": 0.5}
        result.step_schedules[("P1", 1)] = make_schedule_entry("P1", 1, 8.0, 10.0)
        fit = fitness_min_time(result)
        assert fit >= 100.0  # 至少 makespan

    def test_overload_penalty(self):
        result = ScheduleResult()
        result.makespan = 100.0
        result.trade_utilization = {"QG-钳工": 1.5}  # 150% 过载
        result.step_schedules[("P1", 1)] = make_schedule_entry("P1", 1, 8.0, 10.0)
        fit = fitness_min_time(result)
        # V6.1: 阶梯式过载惩罚 (1.5-1.0=50% excess)
        #   10%*500 + 10%*5000 + 30%*50000 = 1,555,000
        assert fit >= 100.0 + 100000.0  # 保守下界
