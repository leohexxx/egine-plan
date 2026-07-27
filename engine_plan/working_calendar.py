"""
工作时段系统 V4 — WorkingCalendar

核心功能:
  - 每天可配置多个工作时段（默认 08:00-12:00, 14:00-18:00）
  - 支持午休、周末独立配置
  - 不可打断工序可连续穿透午休等非工作时段
  - 日期覆盖（特殊情况如加班日/法定假日）
  - 日历时间与绝对时间戳互转

时间戳模型:
  0.0 = base_date 00:00
  单位: 小时
  例: base_date + 8.0 = base_date 08:00

V6 优化:
  - 使用 bisect 二分查找替代线性扫描，O(n) → O(log n)
  - 预构建排序的 start 时间数组用于快速定位
"""
from bisect import bisect_right, bisect_left
from datetime import datetime, timedelta
from engine_plan.models import WorkingHoursConfig


class WorkingCalendar:
    """工作时段管理器"""

    DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    DAY_NAMES_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    def __init__(self, config: WorkingHoursConfig | dict, base_date: datetime | str = None):
        if isinstance(config, dict):
            self.config = WorkingHoursConfig(
                schedule=config.get("default", {}),
                overtime_threshold=config.get("overtime_threshold", 4.0),
                overrides=config.get("overrides", {}),
                base_date=config.get("base_date", "2026-06-19"),
            )
        else:
            self.config = config

        if base_date is None:
            base_date = self.config.base_date
        if isinstance(base_date, str):
            self.base_date = datetime.strptime(base_date, "%Y-%m-%d")
        else:
            self.base_date = base_date

        self.overtime_threshold = self.config.overtime_threshold

        # 日期字符串缓存（分钟粒度）
        self._date_cache: dict[int, str] = {}

        # 构建绝对时间戳的工作时段区间列表（将 days 转为绝对时间戳）
        self._build_intervals()

    def _build_intervals(self):
        """构建有序的 (start_abs, end_abs) 区间列表，覆盖足够长的范围（200天）"""
        self._intervals: list[tuple[float, float]] = []
        self._interval_map: dict[str, list[tuple[float, float]]] = {}  # 按日期索引

        total_days = 500  # 覆盖约 16 个月

        for day_offset in range(total_days):
            current_date = self.base_date + timedelta(days=day_offset)
            date_str = current_date.strftime("%Y-%m-%d")
            day_name = self.DAY_NAMES[current_date.weekday()]

            # 检查是否有日期覆盖
            if date_str in self.config.overrides:
                slots = self.config.overrides[date_str]
            else:
                slots = self.config.schedule.get(day_name, [])

            day_start_hour = day_offset * 24.0
            day_intervals = []

            for slot in slots:
                start_str, end_str = slot
                start_h, start_m = map(int, start_str.split(":"))
                end_h, end_m = map(int, end_str.split(":"))
                start_abs = day_start_hour + start_h + start_m / 60.0
                end_abs = day_start_hour + end_h + end_m / 60.0
                self._intervals.append((start_abs, end_abs))
                day_intervals.append((start_abs, end_abs))

            self._interval_map[date_str] = day_intervals

        # 确保按开始时间排序
        self._intervals.sort(key=lambda x: x[0])

        # V6 优化: 预构建 start 数组用于 bisect 二分查找
        self._interval_starts: list[float] = [s for s, _ in self._intervals]
        self._interval_ends: list[float] = [e for _, e in self._intervals]

    def is_working_time(self, timestamp: float) -> bool:
        """判断某个绝对时间是否落在工作时段内（O(log n) bisect）"""
        if not self._intervals:
            return False
        # 用 bisect 找到第一个 start > timestamp 的位置，检查前一个区间
        idx = bisect_right(self._interval_starts, timestamp)
        if idx > 0:
            s, e = self._intervals[idx - 1]
            if s <= timestamp < e:
                return True
        return False

    def next_working_start(self, timestamp: float) -> float:
        """
        返回 timestamp 之后最近的工作开始时间。
        如果 timestamp 在工作时段内，返回 timestamp 本身。

        O(log n) bisect 查找。
        """
        # 如果已经在工作时段内，直接返回
        if self.is_working_time(timestamp):
            return timestamp

        # 用 bisect 找到第一个 start >= timestamp 的区间
        idx = bisect_left(self._interval_starts, timestamp)
        if idx < len(self._intervals):
            return self._intervals[idx][0]

        # 如果找不到，返回最后时段之后
        if self._intervals:
            return self._intervals[-1][0]
        return timestamp

    def working_hours_between(self, t1: float, t2: float) -> float:
        """计算 t1 到 t2 之间的有效工作小时数（扣除休息时段）

        O(log n + k) 其中 k 是重叠区间数（通常很小）
        """
        if t2 <= t1:
            return 0.0

        # 用 bisect 快速定位起始区间，跳过完全在 t1 之前的区间
        total = 0.0
        # 找到第一个可能重叠的区间（end > t1）
        idx = bisect_right(self._interval_ends, t1)

        for i in range(idx, len(self._intervals)):
            start, end = self._intervals[i]
            if start >= t2:
                break
            overlap_start = max(t1, start)
            overlap_end = min(t2, end)
            if overlap_end > overlap_start:
                total += overlap_end - overlap_start
        return total

    def add_working_hours(self, start: float, hours: float,
                          allow_overtime: bool = False) -> float:
        """
        从 start 开始，经过 hours 个工作小时后，结束时间是多少。

        如果 allow_overtime=True：
          忽略非工作时段边界，工序连续执行。
          即 end = start + hours（直接加上，不管中间有没有休息）。

        如果 allow_overtime=False：
          遇到非工作时段自动跳过。
          例: start=10:00, hours=4 → 经过 12:00-14:00 午休，实际结束 16:00。

        O(log n + k) bisect 定位起始区间。
        """
        if hours <= 0:
            return start

        if allow_overtime:
            return start + hours

        remaining = hours
        current = self.next_working_start(start)

        # 用 bisect 定位起始区间（用 ends 而非 starts，确保不跳过包含 current 的区间）
        idx = bisect_right(self._interval_ends, current)

        for i in range(idx, len(self._intervals)):
            seg_start, seg_end = self._intervals[i]

            if seg_start > current:
                current = seg_start

            if current >= seg_end:
                continue

            available = seg_end - current
            if available <= 0:
                continue

            if remaining <= available:
                return current + remaining
            else:
                remaining -= available
                current = seg_end

        # 如果超出所有工作时段，加到最后一个时段之后
        if self._intervals:
            return self._intervals[-1][1] + remaining
        return start + remaining

    def total_working_hours_in_range(self, t1: float, t2: float) -> float:
        """t1 到 t2 之间总共有多少工作小时"""
        return self.working_hours_between(t1, t2)

    def get_date_from_timestamp(self, timestamp: float) -> str:
        """将绝对小时时间戳转为日历日期字符串 'YYYY-MM-DD HH:MM'（带缓存）"""
        # 以分钟粒度缓存，避免重复 strftime
        cache_key = int(timestamp * 60)  # minute-level key
        cached = self._date_cache.get(cache_key)
        if cached is not None:
            return cached
        days = int(timestamp // 24)
        hours_remainder = timestamp % 24
        h = int(hours_remainder)
        m = int((hours_remainder - h) * 60)
        target_date = self.base_date + timedelta(days=days)
        result = target_date.strftime("%Y-%m-%d") + f" {h:02d}:{m:02d}"
        self._date_cache[cache_key] = result
        return result

    def get_timestamp_from_date(self, date_str: str) -> float:
        """将日历日期字符串转为绝对小时时间戳"""
        dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M")
        delta = dt - self.base_date
        return delta.total_seconds() / 3600.0

    def get_day_of_week(self, timestamp: float) -> str:
        """返回时间戳对应的星期几"""
        days = int(timestamp // 24)
        target_date = self.base_date + timedelta(days=days)
        return self.DAY_NAMES[target_date.weekday()]

    def get_date_str(self, timestamp: float) -> str:
        """返回日期字符串 'YYYY-MM-DD'"""
        days = int(timestamp // 24)
        target_date = self.base_date + timedelta(days=days)
        return target_date.strftime("%Y-%m-%d")

    def get_working_intervals(self) -> list[tuple[float, float]]:
        """🆕 V6: 返回所有工作时段区间列表 [(start_abs, end_abs), ...]"""
        return self._intervals

    def get_slots_for_range(self, t1: float, t2: float) -> list[tuple[str, str]]:
        """
        返回 t1→t2 之间的工作时段字符串列表。
        用于 work_slots 记录。

        O(log n + k) bisect 定位起始区间。
        """
        slots = []
        if not self._intervals:
            return slots
        # 用 bisect 快速定位起始区间
        idx = bisect_right(self._interval_ends, t1)

        for i in range(idx, len(self._intervals)):
            start, end = self._intervals[i]
            if start >= t2:
                break
            s = max(t1, start)
            e = min(t2, end)
            if e > s:
                slots.append((self.get_date_from_timestamp(s),
                              self.get_date_from_timestamp(e)))
        return slots


def load_working_calendar(yaml_path: str = None,
                          config_dict: dict = None,
                          base_date: str = "2026-06-19") -> WorkingCalendar:
    """工厂函数：从 YAML 文件或 dict 加载工作时段配置"""
    if config_dict:
        return WorkingCalendar(config_dict, base_date=base_date)

    import yaml
    with open(yaml_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    return WorkingCalendar(config, base_date=base_date)
