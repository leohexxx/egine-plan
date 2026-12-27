"""Shared construction equipment. All minutes are on the same clock as the input rows."""
from bisect import bisect_left
from collections import defaultdict
from copy import copy

from .inputs import ranges


def _require(ok, text):
    if not ok:
        raise ValueError(text)


def _id(value, label):
    _require(isinstance(value, str) and value.strip(), f"{label} 缺少有效标识")
    return value


def _span(r):
    a, b = r.get("begin"), r.get("finish")
    _require(type(a) is int and type(b) is int and a < b, "设备占用应为起止有序的整数分钟")
    return a, b


def _calendar(item):
    slots = ranges(item.get("available"))
    for a, b in ranges(item.get("unavailable", [])):
        slots = [(s, t) for x, y in slots for s, t in ((x, min(y, a)), (max(x, b), y)) if s < t]
    return slots


class ResourceLedger:
    """Incremental first-fit. Each reservation is atomic, including all interrupted parts."""
    def __init__(self, case):
        self.missing, self.log, self.bookings = [], [], []
        self.pools = defaultdict(list)
        self.needs, self.items, self.busy = {}, {}, {}
        self.conflicts = []
        self.preferred = set()
        self.last_conflict = None
        try:
            self._load(case)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            self.missing.append(f"共享设备资料待核 {exc}")

    def _load(self, case):
        resources = case.get("resources")
        _require(isinstance(resources, list) and resources, "需提供设备台账 resources")
        for item in resources:
            rid = _id(item.get("id"), "设备")
            pool = _id(item.get("pool"), rid + " 资源池")
            _require(rid not in self.items, f"重复设备 {rid}")
            units = item.get("units")
            _require(isinstance(units, list) and units, f"{rid} 缺服务机组 units")
            scope = frozenset(_id(u, "服务机组") for u in units)
            delay = item.get("transfer", 0 if len(scope) == 1 and "*" not in scope else None)
            _require(type(delay) is int and delay >= 0, f"{rid} 需明确跨机组转场分钟 transfer")
            _require("available" in item, f"{rid} 缺可用日历 available")
            self.items[rid] = (pool, scope, delay, _calendar(item))
            self.pools[pool].append(rid)
            self.busy[rid] = []
        declared = False
        for plan in case.get("plans", [case]):
            for order in plan["orders"]:
                for step in order.get("steps") or []:
                    declared |= "resource_needs" in step
                    if step.get("pre_completed") or order.get("pre_completed"):
                        continue
                    key = order["id"], step["id"]
                    needs = step.get("resource_needs", [])
                    _require(isinstance(needs, list), f"{key} resource_needs 须为列表")
                    _require(not needs or step.get("kind") != "briefing", f"{key} 集中交底的设备需求需另核")
                    for need in needs:
                        _require(isinstance(need, dict) and not set(need) - {
                            "resource", "pool", "count", "release_on_pause"}, f"{key} 设备需求字段无效")
                        _require(("resource" in need) != ("pool" in need), f"{key} 必须指定设备或池，两者择一")
                        rid = _id(need["resource"], "设备") if "resource" in need else None
                        _require(rid is None or rid in self.items, f"{key} 找不到设备 {rid}")
                        pool = self.items[rid][0] if rid else _id(need["pool"], "池")
                        _require(pool in self.pools, f"{key} 找不到资源池 {pool}")
                        count = need.get("count", 1)
                        release = need.get("release_on_pause", False)
                        _require(type(count) is int and count > 0 and (not rid or count == 1)
                                 and type(release) is bool, f"{key} 数量或中断释放标志无效")
                        unit = _id(plan.get("unit", order.get("unit")), "作业机组")
                        self.needs.setdefault(key, []).append((rid, pool, count, release, unit))
                        if rid:
                            self.preferred.add(rid)
        _require(declared, "未登记工序设备需求 resource_needs，无法确认共享资源条件")
        for ids in self.pools.values():
            # Preserve specific and flexible machines when a local substitute exists.
            ids.sort(key=lambda rid: (rid in self.preferred, "*" in self.items[rid][1],
                                      len(self.items[rid][1]), rid))
        bookings = case.get("resource_bookings", [])
        _require(isinstance(bookings, list), "resource_bookings 须为列表")
        for record in sorted(bookings, key=_span):
            rid = _id(record.get("resource"), "既有占用")
            _require(rid in self.items, f"既有占用的设备不存在 {rid}")
            a, b = _span(record)
            unit = _id(record.get("unit"), f"{rid} 既有占用机组")
            part = (a, b, unit, "", "")
            self.bookings.append((rid, part))
            self.busy[rid].append(part)
        for rid, records in self.busy.items():
            if records:
                self._check_bookings(rid, records)
        self.conflicts.sort(key=lambda r: (r["begin"], r["finish"], r["resource"]))

    def _check_bookings(self, rid, records):
        """Report just the conflicting portions, even for three overlapping bookings."""
        pool, scope, delay, calendar = self.items[rid]
        changes = defaultdict(lambda: [0, 0])
        for a, b, unit, _, _ in records:
            eligible = int("*" in scope or unit in scope)
            changes[a][0] += 1
            changes[b][0] -= 1
            changes[a][1] += eligible
            changes[b][1] -= eligible
        times = sorted(set(changes) | {t for pair in calendar for t in pair})
        active = eligible = 0
        for a, b in zip(times, times[1:]):
            active += changes[a][0]
            eligible += changes[a][1]
            available = any(x <= a and b <= y for x, y in calendar)
            covered = int(available and eligible > 0)
            if active > covered:
                reason = ("超出服务机组范围" if eligible < active else
                          "设备不可用" if not available else "同台设备重复预约")
                self.conflicts.append(dict(pool=pool, resource=rid, begin=a, finish=b,
                                           demand=active, shortage=active-covered, covered=covered,
                                           reason="既有占用" + reason))
        for prior, following in zip(records, records[1:]):
            end, start = prior[1], following[0]
            if (end <= start and delay and prior[2] != following[2]
                    and not any(min(start,y)-max(end,x) >= delay for x,y in calendar)):
                self.conflicts.append(dict(pool=pool, resource=rid, begin=start, finish=following[1],
                                           shortage=1, transfer=delay, reason="既有占用之间的转场时间不足"))

    def copy(self):
        other = copy(self)
        other.log = self.log.copy()
        other.busy = {key: slots.copy() for key, slots in self.busy.items()}
        return other

    def mark(self):
        return len(self.log)

    def rollback(self, mark):
        while len(self.log) > mark:
            rid, part = self.log.pop()
            self.busy[rid].remove(part)

    def _position(self, rid, part):
        a, b, unit, _, _ = part
        _, scope, delay, calendar = self.items[rid]
        if ("*" not in scope and unit not in scope) or not any(x <= a and b <= y for x, y in calendar):
            return None
        busy = self.busy[rid]
        pos = bisect_left(busy, (a,))
        if pos:
            _, end, source, _, _ = busy[pos-1]
            if end > a or (source != unit and delay and
                    not any(min(a, y) - max(end, x) >= delay for x, y in calendar)):
                return None
        if pos < len(busy):
            start, _, dest, _, _ = busy[pos]
            if start < b or (dest != unit and delay and
                    not any(min(start, y) - max(b, x) >= delay for x, y in calendar)):
                return None
        return pos

    def _parts(self, key, rows):
        merged = ranges([_span(r) for r in rows])
        _require(merged, f"{key} 缺工序时段")
        for rid, pool, count, release, unit in sorted(self.needs[key], key=lambda n: (not n[0], n[3])):
            slots = merged if release else [(merged[0][0], merged[-1][1])]
            for a, b in slots:
                yield rid, pool, count, (a, b, unit, *key)

    def reserve(self, key, work, *, commit=True):
        self.last_conflict = None
        if self.missing or self.conflicts:
            return False
        if key not in self.needs:
            return True
        mark = self.mark()
        for specific, pool, count, part in self._parts(key, work):
            for rid in ([specific] if specific else self.pools[pool]):
                position = self._position(rid, part)
                if position is not None:
                    self.busy[rid].insert(position, part)
                    self.log.append((rid, part))
                    count -= 1
                    if not count:
                        break
            if count:
                # Capture the residual at the failing position *before* rolling back.
                # A requested machine and a generic slot in its pool cannot share one unit.
                self.last_conflict = dict(pool=pool, resource=specific, begin=part[0],
                                          finish=part[1], shortage=count, orders=[key[0]], step=key[1],
                                          reason="当前分配无法连续占用或转场时间不足，需错峰或更换设备")
                self.rollback(mark)
                return False
        if not commit:
            self.rollback(mark)
        return True

    def allocations(self):
        return [dict(resource=rid, pool=self.items[rid][0], unit=unit, order=oid, step=sid,
                     begin=a, finish=b) for rid, (a, b, unit, oid, sid) in self.log]


def _shortages(ledger, grouped, failed):
    """Report concurrent demand by distinct time slices, including pre-existing bookings."""
    pools = {need[1] for key in failed for need in ledger.needs[key]}
    tasks = defaultdict(list)
    for key, rows in grouped.items():
        for rid, pool, count, part in ledger._parts(key, rows):
            if pool in pools:
                tasks[pool].append((rid, count, part))
    for rid, part in ledger.bookings:
        pool = ledger.items[rid][0]
        if pool in pools:
            tasks[pool].append((rid, 1, part))
    conflicts = []
    explained = set()
    for pool, jobs in tasks.items():
        ids = ledger.pools[pool]
        times = sorted({t for _, _, part in jobs for t in part[:2]} |
                       {t for rid in ids for span in ledger.items[rid][3] for t in span})
        for a, b in zip(times, times[1:]):
            active = [(rid, n, part) for rid, n, part in jobs if part[0] <= a < part[1]]
            keys = {p[3:] for _, _, p in active if p[3]}
            if keys.isdisjoint(failed):
                continue
            slots = []
            outside_scope = False
            for rid, count, part in active:
                eligible = []
                in_scope = False
                for r in ([rid] if rid else ids):
                    _, scope, _, calendar = ledger.items[r]
                    if "*" in scope or part[2] in scope:
                        in_scope = True
                        if any(x <= a and b <= y for x, y in calendar):
                            eligible.append(r)
                outside_scope |= not in_scope
                slots.extend([eligible] * min(len(ids), count))
            # Maximum cardinality for this interval. One machine cannot fill two positions.
            paired = {}
            def place(options, seen):
                for rid in options:
                    if rid in seen:
                        continue
                    seen.add(rid)
                    if rid not in paired or place(paired[rid], seen):
                        paired[rid] = options
                        return True
                return False
            for choices in sorted(slots, key=len):
                if len(paired) == len(ids):
                    break
                place(choices, set())
            demand = sum(n for _, n, _ in active)
            if len(paired) < demand:
                conflicts.append(dict(pool=pool, begin=a, finish=b, demand=demand,
                                      covered=len(paired), shortage=demand-len(paired),
                                      orders=sorted({k[0] for k in keys}),
                                      reason="超出设备服务机组范围" if outside_scope else "指定设备或可用台数冲突"))
                for key in keys.intersection(failed):
                    detail = failed[key]
                    if pool == detail["pool"] and detail["begin"] < b and detail["finish"] > a:
                        explained.add(key)
    conflicts.extend(record for key, record in failed.items() if key not in explained)
    return sorted(conflicts, key=lambda r: (r["begin"], r["finish"], r["pool"]))


def audit_resources(case, rows):
    """Rebuild from the original equipment roster and first appearance of each named step."""
    mode = case.get("resource_mode", "off")
    _require(mode in ("off", "check", "joint"), "resource_mode 须为 off、check 或 joint")
    result = dict(mode=mode, ok=mode == "off", verified=False, status="off", conflicts=[],
                  allocations=[], missing=[], optimality_proven=False,
                  notice="只核人员，共享施工设备容量须另行确认。")
    if mode == "off":
        return result
    ledger = ResourceLedger(case)
    if ledger.missing:
        return dict(result, status="review", missing=ledger.missing, notice="设备资料不完整，待现场核实。")
    if ledger.conflicts:
        return dict(result, status="conflict", conflicts=ledger.conflicts, notice="请核实设备既有占用。")
    grouped = defaultdict(list)
    for row in rows:
        key = row["order"], row["step"]
        if key in ledger.needs:
            grouped[key].append(row)
    failed = {}
    for key, parts in grouped.items():
        if not ledger.reserve(key, parts):
            failed[key] = ledger.last_conflict
    if failed:
        conflicts = _shortages(ledger, grouped, failed)
        return dict(result, status="conflict", conflicts=conflicts, allocations=ledger.allocations(),
                    notice="当前施工设备分配有冲突，请核实错峰或另调设备。")
    return dict(result, ok=True, verified=True, status="verified", allocations=ledger.allocations(),
                notice="已复核本次排入工序中明示的共享设备需求。")
