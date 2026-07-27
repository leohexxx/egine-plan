"""
WorkingCalendar 单元测试

验证 bisect 优化后的正确性:
  - is_working_time
  - next_working_start
  - working_hours_between
  - add_working_hours
"""
import pytest
from engine_plan.working_calendar import WorkingCalendar


@pytest.fixture
def calendar():
    """标准工作日历: 周一到周五 08:00-12:00, 14:00-18:00"""
    config = {
        "default": {
            "Monday": [["08:00", "12:00"], ["14:00", "18:00"]],
            "Tuesday": [["08:00", "12:00"], ["14:00", "18:00"]],
            "Wednesday": [["08:00", "12:00"], ["14:00", "18:00"]],
            "Thursday": [["08:00", "12:00"], ["14:00", "18:00"]],
            "Friday": [["08:00", "12:00"], ["14:00", "18:00"]],
            "Saturday": [],
            "Sunday": [],
        },
        "overtime_threshold": 4,
        "overrides": {},
    }
    return WorkingCalendar(config, base_date="2026-06-19")


class TestIsWorkingTime:
    def test_working_time_morning(self, calendar):
        """08:00-12:00 是工作时间"""
        assert calendar.is_working_time(8.0) is True
        assert calendar.is_working_time(10.0) is True
        assert calendar.is_working_time(11.99) is True

    def test_lunch_break(self, calendar):
        """12:00-14:00 午休"""
        assert calendar.is_working_time(12.0) is False
        assert calendar.is_working_time(13.0) is False
        assert calendar.is_working_time(13.99) is False

    def test_working_time_afternoon(self, calendar):
        """14:00-18:00 是工作时间"""
        assert calendar.is_working_time(14.0) is True
        assert calendar.is_working_time(16.0) is True
        assert calendar.is_working_time(17.99) is True

    def test_after_hours(self, calendar):
        """18:00 之后非工作"""
        assert calendar.is_working_time(18.0) is False
        assert calendar.is_working_time(22.0) is False

    def test_weekend(self, calendar):
        """周六（day_offset=2, 因为 2026-06-19 是周五）非工作"""
        # 2026-06-19 是周五, 06-20 是周六
        # day_offset=1 → 周六, 时间戳 24.0~48.0
        assert calendar.is_working_time(24.0 + 8.0) is False
        assert calendar.is_working_time(24.0 + 10.0) is False

    def test_midnight(self, calendar):
        """凌晨非工作"""
        assert calendar.is_working_time(0.0) is False
        assert calendar.is_working_time(3.0) is False
        assert calendar.is_working_time(7.99) is False


class TestNextWorkingStart:
    def test_already_working(self, calendar):
        """在工作时间内，返回自身"""
        assert calendar.next_working_start(10.0) == 10.0

    def test_lunch_break(self, calendar):
        """午休时间 → 返回 14:00"""
        assert calendar.next_working_start(12.5) == 14.0

    def test_midnight(self, calendar):
        """凌晨 → 返回 08:00"""
        assert calendar.next_working_start(3.0) == 8.0

    def test_after_hours(self, calendar):
        """下班后 → 返回下一个工作日 08:00（跳过周末）"""
        # 2026-06-19 是周五, 下班后 → 周一 08:00 = 3*24+8 = 80.0
        assert calendar.next_working_start(22.0) == 80.0


class TestWorkingHoursBetween:
    def test_same_time(self, calendar):
        """相同时间 → 0"""
        assert calendar.working_hours_between(10.0, 10.0) == 0.0

    def test_within_morning(self, calendar):
        """上午内 08:00→10:00 = 2h"""
        assert calendar.working_hours_between(8.0, 10.0) == 2.0

    def test_span_lunch(self, calendar):
        """跨午休 10:00→16:00 = 4h（上午2h + 下午2h，午休2h扣除）"""
        assert calendar.working_hours_between(10.0, 16.0) == 4.0

    def test_full_day(self, calendar):
        """整天 08:00→18:00 = 8h"""
        assert calendar.working_hours_between(8.0, 18.0) == 8.0

    def test_span_overnight(self, calendar):
        """跨夜 10:00→次日08:00 = 6h（当天上午2h+下午4h, 次日周六无工作）"""
        assert calendar.working_hours_between(10.0, 32.0) == pytest.approx(6.0)

    def test_reverse(self, calendar):
        """t2 < t1 → 0"""
        assert calendar.working_hours_between(10.0, 8.0) == 0.0


class TestAddWorkingHours:
    def test_simple_morning(self, calendar):
        """08:00 + 2h = 10:00（不跨午休）"""
        assert calendar.add_working_hours(8.0, 2.0) == 10.0

    def test_span_lunch(self, calendar):
        """10:00 + 4h = 16:00（跨午休2h）"""
        assert calendar.add_working_hours(10.0, 4.0) == 16.0

    def test_overtime_mode(self, calendar):
        """allow_overtime=True → 直接加"""
        assert calendar.add_working_hours(10.0, 4.0, allow_overtime=True) == 14.0

    def test_start_at_lunch(self, calendar):
        """从午休开始 → 跳到 14:00 开始"""
        assert calendar.add_working_hours(12.0, 2.0) == 16.0

    def test_zero_hours(self, calendar):
        """0 小时 → 返回起点"""
        assert calendar.add_working_hours(10.0, 0.0) == 10.0

    def test_negative_hours(self, calendar):
        """负小时 → 返回起点"""
        assert calendar.add_working_hours(10.0, -1.0) == 10.0

    def test_span_overnight(self, calendar):
        """跨夜: 16:00 + 4h = 周一 10:00（周五2h + 周一2h, 跳过周末）"""
        result = calendar.add_working_hours(16.0, 4.0)
        # 周五 16-18 = 2h, 周一 08-10 = 2h, 周一 10:00 = 3*24+10 = 82.0
        assert result == pytest.approx(82.0)
