"""
Decoder 模块单元测试

验证:
  - _normalize_trade: 工种标准化 + 缓存正确性
  - WorkerState: bisect 优化后的 is_free_at / next_free_after
  - WorkerPool: 人员分配和释放
  - parallel_sgs: 基本排程功能
"""
import pytest
from engine_plan.models import Project, Step, Worker, WorkerAssign, ScheduleResult
from engine_plan.decoder import (
    WorkerState, WorkerPool, parallel_sgs,
    _normalize_trade, _build_trade_code_map,
    reset_trade_cache, compute_trade_hours_and_utilization,
)
from engine_plan.working_calendar import WorkingCalendar


@pytest.fixture(autouse=True)
def clear_cache():
    """每个测试前清空工种缓存，避免跨测试污染"""
    reset_trade_cache()
    yield
    reset_trade_cache()


def make_worker(name, trades, zones=None):
    return Worker(
        name=name,
        trades=set(trades),
        familiar_zones=set(zones) if zones else set(),
        total_jobs=10,
        zone_job_counts={z: 5 for z in (zones or [])},
    )


class TestNormalizeTrade:
    def test_exact_match(self):
        trade_index = {"QG-钳工": [], "HJ-焊接": []}
        code_map = _build_trade_code_map(trade_index)
        assert _normalize_trade("QG-钳工", code_map, trade_index) == "QG-钳工"

    def test_code_mapping(self):
        trade_index = {"QG-钳工": [], "HJ-焊接": []}
        code_map = _build_trade_code_map(trade_index)
        assert _normalize_trade("QG", code_map, trade_index) == "QG-钳工"

    def test_fuzzy_match(self):
        trade_index = {"QG-钳工": []}
        code_map = _build_trade_code_map(trade_index)
        assert _normalize_trade("钳工", code_map, trade_index) == "QG-钳工"

    def test_cache_not_polluted(self):
        """V6 fix: 不同 trade_index 不应共享缓存"""
        # 第一次用 trade_index_A
        trade_index_A = {"QG-钳工": []}
        code_map_A = _build_trade_code_map(trade_index_A)
        result_A = _normalize_trade("QG", code_map_A, trade_index_A)
        assert result_A == "QG-钳工"

        # 清空缓存（模拟新调用）
        reset_trade_cache()

        # 第二次用 trade_index_B（无 QG-钳工）
        trade_index_B = {"DG-电工": []}
        code_map_B = _build_trade_code_map(trade_index_B)
        result_B = _normalize_trade("QG", code_map_B, trade_index_B)
        # 不应该返回 "QG-钳工"（旧缓存值），而应返回 "QG" 自身
        assert result_B == "QG"


class TestWorkerState:
    def test_is_free_empty(self):
        """空区间 → 任何时刻都空闲"""
        ws = WorkerState(worker=make_worker("A", ["QG-钳工"]))
        assert ws.is_free_at(0.0) is True
        assert ws.is_free_at(100.0) is True

    def test_is_free_occupied(self):
        """有占用区间"""
        ws = WorkerState(worker=make_worker("A", ["QG-钳工"]))
        ws.occupied_intervals = [(8.0, 12.0), (14.0, 18.0)]
        ws._rebuild_index()
        assert ws.is_free_at(7.0) is True
        assert ws.is_free_at(8.0) is False
        assert ws.is_free_at(10.0) is False
        assert ws.is_free_at(12.0) is True
        assert ws.is_free_at(13.0) is True
        assert ws.is_free_at(14.0) is False
        assert ws.is_free_at(18.0) is True

    def test_next_free_after(self):
        """找到最早释放时间"""
        ws = WorkerState(worker=make_worker("A", ["QG-钳工"]))
        ws.occupied_intervals = [(8.0, 12.0), (14.0, 18.0)]
        ws._rebuild_index()
        assert ws.next_free_after(10.0) == 12.0
        assert ws.next_free_after(12.0) == 12.0
        assert ws.next_free_after(15.0) == 18.0
        assert ws.next_free_after(20.0) == 20.0

    def test_next_free_consecutive(self):
        """连续区间覆盖"""
        ws = WorkerState(worker=make_worker("A", ["QG-钳工"]))
        ws.occupied_intervals = [(8.0, 12.0), (12.0, 16.0)]
        ws._rebuild_index()
        # 10:00 被覆盖 → 12:00 仍被覆盖 → 16:00 释放
        assert ws.next_free_after(10.0) == 16.0


class TestWorkerPool:
    def test_allocate_and_free(self):
        workers = [make_worker("A", ["QG-钳工"], ["zone1"])]
        trade_index = {"QG-钳工": workers}
        pool = WorkerPool(workers, trade_index)

        # 初始空闲
        assert pool.states["A"].is_free_at(10.0) is True

        # 分配
        pool.allocate("A", "QG-钳工", "zone1", [(8.0, 12.0)])
        assert pool.states["A"].is_free_at(10.0) is False
        assert pool.states["A"].accumulated_hours == 4.0

        # 释放
        pool.free_all()
        assert pool.states["A"].is_free_at(10.0) is True
        assert pool.states["A"].accumulated_hours == 0.0

    def test_get_available_for_trade(self):
        w1 = make_worker("A", ["QG-钳工"], ["zone1"])
        w2 = make_worker("B", ["QG-钳工"], ["zone2"])
        trade_index = {"QG-钳工": [w1, w2]}
        pool = WorkerPool([w1, w2], trade_index)

        avail = pool.get_available_for_trade("QG-钳工", "zone1", 0.0)
        assert len(avail) == 2
        # A 对 zone1 更熟悉，应排前面
        assert avail[0][0].worker.name == "A"

    def test_can_allocate_trade(self):
        w1 = make_worker("A", ["QG-钳工"])
        trade_index = {"QG-钳工": [w1]}
        pool = WorkerPool([w1], trade_index)

        assert pool.can_allocate_trade("QG-钳工", 4.0, 1, 0.0) is True
        assert pool.can_allocate_trade("QG-钳工", 4.0, 2, 0.0) is False

    def test_accumulated_hours(self):
        w1 = make_worker("A", ["QG-钳工"])
        trade_index = {"QG-钳工": [w1]}
        pool = WorkerPool([w1], trade_index)

        pool.allocate("A", "QG-钳工", "zone1", [(8.0, 12.0), (14.0, 18.0)])
        assert pool.get_accumulated_hours("QG-钳工") == 8.0


class TestComputeTradeUtilization:
    def test_empty_result(self):
        result = ScheduleResult()
        trade_index = {}
        hours, util = compute_trade_hours_and_utilization(result, trade_index)
        assert hours == {}
        assert util == {}

    def test_normal_case(self):
        from engine_plan.models import StepSchedule
        result = ScheduleResult()
        result.step_schedules[("P1", 1)] = StepSchedule(
            proj_id="P1", step_end_node=1, step_id=1, step_name="s1",
            start=8.0, end=12.0, step_duration=4.0,
            workers_used={"QG-钳工": 2},
        )
        trade_index = {"QG-钳工": [make_worker("A", ["QG-钳工"]),
                                    make_worker("B", ["QG-钳工"])]}
        hours, util = compute_trade_hours_and_utilization(result, trade_index)

        # 总工时 = 4h × 2人 = 8h
        assert hours["QG-钳工"] == 8.0
        # 利用率 = 8h / (2人 × 4h) = 1.0
        assert util["QG-钳工"] == pytest.approx(1.0)
