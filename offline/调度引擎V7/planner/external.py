"""Q83. Import external decisions, check plan windows and export aggregate results only."""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from http.client import HTTPConnection, HTTPException
from math import isfinite
import json
from pathlib import Path
from threading import RLock

DEFAULT_SOURCES = ("生产", "物流", "能介")
_CLOCK_END = 2147483647
_FIELDS = ("allowed_windows", "forbidden_windows", "offset_range", "max_extend", "locked")
_BASE_FIELDS = ("begin", "window", "unit", "allowed_windows", "offset_range", "max_extend", "locked")


class _Anchors(dict):
    """Only internal snapshots retain the original window across candidate evaluations."""


def _integer(value, name):
    if type(value) is not int or abs(value) > _CLOCK_END:
        raise ValueError(f"{name} 必须是整数分钟")
    return value


def _pair(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{name} 需给出两个整数分钟")
    a, b = (_integer(v, name) for v in value)
    if a > b or (name != "offset_range" and (a == b or a < 0)):
        raise ValueError(f"{name} 区间无效")
    return [a, b]


def _intervals(items, name):
    if not isinstance(items, list):
        raise ValueError(f"{name} 需给出时间段列表")
    out = []
    for a, b in sorted(_pair(item, name) for item in items):
        if out and a < out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _intersection(left, right):
    i = j = 0
    result = []
    while i < len(left) and j < len(right):
        a, b = left[i]
        x, y = right[j]
        if max(a, x) < min(b, y):
            result.append([max(a, x), min(b, y)])
        if b <= y:
            i += 1
        else:
            j += 1
    return result


def _clock(value):
    if type(value) is int:
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError("有效期和测算时刻须为 ISO 日期时间或同一基准的整数分钟")


def _period(record, as_of):
    start, end = record.get("valid_from"), record.get("valid_until")
    if start is None and end is None:
        return "active"
    at = _clock(as_of)
    a = _clock(start) if start is not None else None
    b = _clock(end) if end is not None else None
    if a is not None and b is not None and a >= b:
        raise ValueError("有效期倒置")
    return "future" if a is not None and at < a else "expired" if b is not None and at >= b else "active"


def _rule(record):
    if record.get("status") not in ("confirmed", "advisory", "pending"):
        raise ValueError("未知的外部确认状态")
    if type(record.get("hard", False)) is not bool:
        raise ValueError("hard 必须为布尔值")
    if record.get("hard") and not any(k in record for k in _FIELDS):
        raise ValueError("硬约束缺少可识别的限制字段")
    for key in ("allowed_windows", "forbidden_windows"):
        if key in record:
            _intervals(record[key], key)
    if "offset_range" in record:
        _pair(record["offset_range"], "offset_range")
    if "max_extend" in record and _integer(record["max_extend"], "max_extend") < 0:
        raise ValueError("延长上限不可为负")
    if type(record.get("locked", False)) is not bool:
        raise ValueError("禁移标记须为布尔值")


def _select(records, as_of, unit):
    if not records:
        return dict(state="missing", version=None, ignored=[], reason="未接入或未提供"), None
    versions, ignored, high = {}, [], 0
    for row in records:
        n = row.get("version")
        if type(n) is not int or n <= 0:
            raise ValueError("版本须为正整数")
        if row.get("unit", unit) != unit:
            raise ValueError("机组与计划不匹配")
        if n in versions:
            if row != versions[n]:
                raise ValueError("同版本记录冲突")
            ignored.append(dict(version=n, reason="重复"))
            continue
        if n < high:
            ignored.append(dict(version=n, reason="乱序"))
        high = max(n, high)
        versions[n] = row
    state = None
    active = None
    for version in sorted(versions, reverse=True):
        row = versions[version]
        _rule(row)
        period = _period(row, as_of)
        if period == "future":
            ignored.append(dict(version=version, reason="未生效"))
            continue
        if state is None:
            state = dict(state="expired" if period == "expired" else row["status"],
                         version=version, ignored=ignored)
            if period == "active" and (row["status"] != "confirmed" or not row.get("hard")):
                state["nonbinding"] = {k:deepcopy(row[k]) for k in _FIELDS if k in row}
        if row["status"] == "confirmed":
            if period == "active" and row.get("hard"):
                active = row
            break  # 不恢复已被正式新版本替换的旧版。
    state = state or dict(state="future", version=high, ignored=ignored)
    state["applied_version"] = active["version"] if active else None
    return state, active


def _combine(base, rules):
    windows = [[0, _CLOCK_END]]
    bounds = None
    maximum = None
    locked = False
    for rule in (base, *rules):
        if "allowed_windows" in rule:
            if rule is base:
                # 原有授权区间不得靠多段拼接放宽，停机仍须被其中某个完整区间包含。
                windows = [_pair(v, "allowed_windows") for v in rule["allowed_windows"]]
            else:
                permitted = _intervals(rule["allowed_windows"], "allowed_windows")
                windows = [r for span in windows for r in _intersection([span], permitted)]
        if "forbidden_windows" in rule:
            cursor, keep = 0, []
            for a, b in _intervals(rule["forbidden_windows"], "forbidden_windows"):
                if cursor < a:
                    keep.append([cursor, a])
                cursor = b
            keep.append([cursor, _CLOCK_END])
            windows = [r for span in windows for r in _intersection([span], keep)]
        if "offset_range" in rule:
            a, b = _pair(rule["offset_range"], "offset_range")
            bounds = [a,b] if bounds is None else [max(a,bounds[0]),min(b,bounds[1])]
        if "max_extend" in rule:
            n = _integer(rule["max_extend"], "max_extend")
            if n < 0:
                raise ValueError("延长上限不可为负")
            maximum = n if maximum is None else min(maximum, n)
        locked |= bool(rule.get("locked"))
    if bounds and bounds[0] > bounds[1]:
        windows, bounds = [], [0,0]
    return windows, bounds, maximum, locked


def _prepare(case):
    case = resolve_external(case)
    data = case.get("external")
    if data is None and "external" not in case:
        return case, dict(ok=True, ready=False, errors=[], plans={}, factory_status="待厂部确认")
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError("external 需包含 records 列表")
    sources = data.get("sources", list(DEFAULT_SOURCES))
    if (not isinstance(sources, list) or not sources or not all(isinstance(k, str) and k.strip()
            for k in sources) or len(set(sources)) != len(sources)):
        raise ValueError("外部来源清单缺失或重复")
    plans = case["plans"]
    ids = {p["plan"] for p in plans}
    if len(ids) != len(plans):
        raise ValueError("计划号重复")
    grouped = defaultdict(list)
    for rec in data["records"]:
        if not isinstance(rec, dict) or rec.get("source") not in sources or not isinstance(rec.get("plan"), str):
            raise ValueError("外部记录缺少计划或含未知来源")
        if rec["plan"] in ids:
            grouped[rec["plan"], rec["source"]].append(rec)
    base = case.get("_external_baseline")
    if not isinstance(base, _Anchors):
        base = _Anchors({p["plan"]: {k:deepcopy(p[k]) for k in _BASE_FIELDS if k in p} for p in plans})
        unknown = sorted({r["plan"] for r in data["records"]} - ids)
        if unknown:
            raise ValueError(f"外部记录引用未知计划 {unknown}")
    output = dict(case, plans=[], _external_baseline=base)
    report = dict(ok=True, ready=True, errors=[], plans={}, factory_status="待厂部确认")
    for plan in plans:
        pid = plan["plan"]
        ref = base[pid]
        sources_info, rules, issues = {}, [], []
        if plan["unit"] != ref["unit"]:
            issues.append("窗口对应机组改变")
        for source in sources:
            try:
                info, rule = _select(grouped[pid,source], data.get("as_of"), plan["unit"])
                if rule:
                    rules.append(rule)
            except (ValueError, TypeError, OverflowError) as exc:
                info = dict(state="invalid", reason=str(exc))
                issues.append(f"{source} 异常，需核实 {exc}")
            sources_info[source] = info
        windows, offsets, maximum, locked = _combine(ref, rules)
        tick = case.get("tick", 1)
        if offsets and (offsets[1] - offsets[0]) // max(1, tick) > 100000:
            issues.append("移窗候选范围过大，需缩小外部限制")
            offsets = [0,0]
        if maximum and maximum // max(1, tick) > 100000:
            issues.append("延长候选范围过大，需缩小外部限制")
            maximum = 0
        if issues:
            windows = []
        candidate = dict(plan, allowed_windows=windows)
        # 归并后的正式新版可以撤销旧版限制，但原计划自己的限制始终保留。
        for key in ("offset_range","max_extend","locked"):
            if key not in ref:
                candidate.pop(key,None)
            else:
                candidate[key] = deepcopy(ref[key])
        if offsets is not None:
            candidate["offset_range"] = offsets
        if maximum is not None:
            candidate["max_extend"] = maximum
        if locked:
            candidate["locked"] = True
        output["plans"].append(candidate)
        a, width = plan["begin"], plan["window"]
        offset, extension = a-ref["begin"], width-ref["window"]
        if not any(x <= a and a+width <= y for x,y in windows):
            issues.append("整个停机窗口未落入各方许可范围")
        if offsets and not offsets[0] <= offset <= offsets[1]:
            issues.append("移动超出各方允许范围")
        if maximum is not None and extension > maximum:
            issues.append("超过允许延长上限")
        if (offset or extension) and (locked or case.get("stage") == "executing" or case.get("actual_rows")
                                      or plan.get("started") or plan.get("stage") == "executing"
                                      or plan.get("actual_rows") or min(a,ref["begin"]) < case.get("now",0)):
            issues.append("锁定或已发生窗口不得改动")
        ready = not data.get("reference_only") and all(
            i["state"] == "confirmed" for i in sources_info.values())
        if not windows:
            issues.append("各方许可时段或移窗范围交集为空")
        report["plans"][pid] = dict(unit=plan["unit"], sources=sources_info, ok=not issues,
            ready=ready, errors=issues, allowed_windows=windows, offset_range=offsets,
            max_extend=maximum, locked=locked, proposed=[a,a+width], offset=offset, extension=extension)
        report["errors"].extend(f"{pid} {reason}" for reason in issues)
        report["ready"] &= ready
    report["ok"] = not report["errors"]
    return output, report


def normalize_external(case):
    """新计划字典保留原基准，外部输入与人员信息不作写回。"""
    if "external" not in case and "external_before" not in case:
        return case
    return _prepare(case)[0]


def audit_external(case):
    """只核当前窗口，未接入和未确认不等于厂部已放行。"""
    try:
        return _prepare(case)[1]
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return dict(ok=False, ready=False, plans={}, errors=[f"外部输入异常 {exc}"], factory_status="待厂部确认")


def _latest(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise ValueError("外部快照缺少 records")
    sources = payload.get("sources", list(DEFAULT_SOURCES))
    if (not isinstance(sources, list) or not sources or not all(isinstance(s,str) and s.strip() for s in sources)
            or len(set(sources)) != len(sources)):
        raise ValueError("外部快照的来源无效")
    rows = defaultdict(list)
    for row in payload["records"]:
        if (not isinstance(row, dict) or not isinstance(row.get("plan"), str) or not row["plan"].strip()
                or row.get("source") not in sources):
            raise ValueError("外部快照缺少来源或计划号")
        if "unit" in row and (not isinstance(row["unit"],str) or not row["unit"].strip()):
            raise ValueError("机组标识无效")
        _rule(row)
        _period(row, payload.get("as_of"))
        rows[row["plan"],row["source"]].append(row)
    _units(payload["records"])
    for group in rows.values():
        _select(group, payload.get("as_of"), next((r["unit"] for r in group if "unit" in r),None))
    return {key:max(group, key=lambda r:r["version"]) for key,group in rows.items()}


def _units(records):
    units = {}
    for r in records:
        if "unit" in r and units.setdefault(r["plan"], r["unit"]) != r["unit"]:
            raise ValueError(f'{r["plan"]} 同一计划不能切换机组')
    return units


class ExternalConflict(ValueError):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


def _mode(snapshot):
    if not isinstance(snapshot,dict):
        raise ValueError("需要外部快照对象")
    if "update_mode" in snapshot and "mode" in snapshot and snapshot["update_mode"]!=snapshot["mode"]:
        raise ValueError("约束更新方式相互矛盾")
    mode = snapshot.get("update_mode", snapshot.get("mode", "full"))
    if mode not in ("full", "delta", "incremental"):
        raise ValueError("约束更新方式须为 full 或 delta")
    return "delta" if mode == "incremental" else mode


def merge_external(previous, incoming):
    """归并不可变的来源版本。全量须覆盖旧键，增量必须有基线。"""
    if not isinstance(incoming, dict):
        raise ValueError("缺少外部约束对象")
    data = deepcopy(incoming)
    mode = _mode(data)
    if "as_of" in data:
        _clock(data["as_of"])
    if previous is None:
        if mode == "delta":
            raise ExternalConflict("incomplete", "增量缺少基准快照")
        _latest(data)
        return data
    if _mode(previous) != "full":
        raise ExternalConflict("incomplete", "基准须为已归并的全量快照")
    old = _latest(previous)
    sources = previous.get("sources", list(DEFAULT_SOURCES))
    data.setdefault("sources", deepcopy(sources))
    if mode == "delta":
        if previous.get("reference_only"):
            raise ExternalConflict("incomplete", "参考快照恢复时须重新接收全量")
        if ("as_of" in previous and "as_of" not in data and
                not any("valid_from" in r or "valid_until" in r for r in previous["records"])):
            data["as_of"] = previous["as_of"]
    new = _latest(data)
    if not set(sources).issubset(data["sources"]):
        raise ExternalConflict("incomplete", "新快照缺少既有业务来源")
    if "as_of" in previous:
        if "as_of" not in data:
            raise ExternalConflict("incomplete", "新快照缺少测算时刻")
        if _clock(data["as_of"]) < _clock(previous["as_of"]):
            raise ExternalConflict("stale", "测算时刻倒退")
    for key,row in old.items():
        if key not in new:
            if mode == "full":
                raise ExternalConflict("incomplete", f"{key} 新快照缺项，旧条件只供参考")
        elif new[key]["version"] < row["version"]:
            raise ExternalConflict("stale", f"{key} 版本倒退，须先核实")
    versions = {}
    for row in previous["records"] + data["records"]:
        key = row["source"], row["plan"], row["version"]
        if versions.setdefault(key, row) != row:
            raise ExternalConflict("conflict", f"{key} 同版内容不同，须先核实")
    data["records"] = deepcopy(list(versions.values()))
    if mode == "delta":
        data.pop("mode", None)
        if "update_mode" in previous:
            data["update_mode"] = "full"
        else:
            data.pop("update_mode",None)
        if "mode" in previous:
            data["mode"] = "full"
    _latest(data)
    return data


def resolve_external(case):
    """所有直接调用和命令行均在排程前物化同一份约束历史。"""
    payload = case.get("external")
    if "external_before" not in case and (not isinstance(payload,dict) or _mode(payload) == "full"):
        return case
    out = dict(case)
    out["external"] = merge_external(out.pop("external_before", None), payload)
    return out


class ExternalHistory:
    """模拟服务的内存历史，按接收序号作乐观并发检查，拒绝整批时保持原状态。"""
    def __init__(self, payload):
        self._lock = RLock()
        self._payload = deepcopy(payload)
        self._revision = 0
        self._log = []

    def snapshot(self):
        with self._lock:
            return dict(revision=self._revision, payload=deepcopy(self._payload))

    def history(self):
        with self._lock:
            return dict(revision=self._revision, events=deepcopy(self._log))

    def update(self, incoming, expected_revision):
        with self._lock:
            record = dict(sequence=len(self._log)+1, before=self._revision, accepted=False)
            try:
                if type(expected_revision) is not int or expected_revision != self._revision:
                    raise ExternalConflict("concurrent", "基准序号不一致，请重新读取快照")
                combined = merge_external(self._payload, incoming)
                record.update(mode=_mode(incoming), as_of=combined.get("as_of"),
                              versions=[{k:r.get(k) for k in ("source","unit","plan","version","status")}
                                        for r in incoming["records"]])
                if self._payload != combined:
                    self._payload = combined
                    self._revision += 1
                    record["status"] = "updated"
                else:
                    record["status"] = "duplicate"
                record["accepted"] = True
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                record.update(status=getattr(exc,"status","invalid"), reason=str(exc))
            record["revision"] = self._revision
            self._log.append(record)
            return deepcopy(record)


def fetch_external(port, *, previous=None, timeout=2.0):
    """仅向回环模拟端点读取一次，不重定向、不自动回退旧约束。"""
    if (type(port) is not int or not 0 < port < 65536 or type(timeout) not in (int,float)
            or not isfinite(timeout) or timeout <= 0):
        raise ValueError("模拟端口或超时时长无效")

    def blocked(status, reason=None):
        trial = dict(deepcopy(previous), reference_only=True) if isinstance(previous,dict) else None
        return dict(status=status, reason=reason or status, payload=None, reference=deepcopy(previous),
                    reference_only=True, reference_trial=trial,
                    note="新快照未通过接收检查。旧快照仅供参考，请重新核实后再确认。")

    connection = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/constraints")
        reply = connection.getresponse()
        if reply.status != 200:
            return blocked("http_error")
        if reply.getheader("Content-Type", "").split(";")[0].strip() != "application/json":
            return blocked("invalid")
        raw = reply.read(2_000_001)
        if len(raw) > 2_000_000:
            return blocked("invalid")
        payload = json.loads(raw)
        payload = merge_external(previous, payload)
        return dict(status="received", payload=payload, reference=None, reference_only=False)
    except ExternalConflict as exc:
        return blocked(exc.status, str(exc))
    except TimeoutError:
        return blocked("timeout")
    except (OSError, HTTPException):
        return blocked("disconnected")
    except (ValueError, TypeError, RecursionError, KeyError, OverflowError) as exc:
        return blocked("invalid",str(exc))
    finally:
        connection.close()


def _choice(result):
    label = result.get("recommendation")
    if label == "公司原窗口":
        return result["company"]
    if label == "协调日修":
        return result["adjust_daily"]
    if label:
        return next((row["result"] for row in result.get("alternatives", []) if row["label"] == label), {})
    return result.get("primary") or result


def _moved(case, choice):
    delta = choice.get("offsets", {})
    plans = []
    for p in case["plans"]:
        shift = delta.get(p["plan"], {})
        plans.append(dict(p, begin=p["begin"]+shift.get("offset", 0),
                          window=p["window"]+shift.get("extend", 0)))
    return dict(case, plans=plans)


def _certified(result):
    return (result.get("status") == "feasible" and result.get("verified") is True
            and not result.get("errors") and not result.get("defects"))


def exchange(case, result):
    """白名单导出，不导出姓名、工号、完整班表、原始备注或审批结论。"""
    choice = _choice(result)
    base = normalize_external(case)
    trial = _moved(base, choice)
    audit = audit_external(trial)
    verified = _certified(choice)
    review = choice.get("resource_review") or result.get("resource_review") or {}
    equipment = review.get("status", "off" if case.get("resource_mode","off")=="off" else "review")
    checked_equipment = equipment == "verified" and review.get("verified") is True
    output = dict(kind="maintenance_exchange", as_of=case.get("external", {}).get("as_of"),
                  personnel_verified=verified, personnel_trial_only=bool(choice.get("personnel_verified") and not verified),
                  equipment_status=equipment, equipment_verified=checked_equipment,
                  resources_verified=verified and checked_equipment, constraints_ok=audit["ok"], sources_ready=audit["ready"],
                  factory_status="待厂部确认", plans=[], periods=[], capacity=[],
                  note="仅汇总经核验的检修候选。可调整时长仅指已复核方案，未列表示未测。余量不能直接视为可调人员。")
    accepted = verified and audit["ok"]
    usable = accepted and equipment not in ("conflict", "review")
    from .constraints import tested_shortening
    reductions = tested_shortening(trial, choice) if usable else {}
    variations = defaultdict(list)
    for row in result.get("alternatives", []):
        tested = row.get("result", {})
        if (_certified(tested) and tested.get("resource_review", {}).get("status") not in ("conflict", "review")
                and audit_external(_moved(base, tested))["ok"]):
            for pid, delta in tested.get("offsets", {}).items():
                variations[pid].append(dict(offset=delta["offset"], extend=delta["extend"]))
    by_plan = {o["id"]:p["plan"] for p in trial["plans"] for o in p.get("orders", [])}
    workers, changes = defaultdict(set), defaultdict(Counter)
    if accepted:
        for row in choice.get("rows", []):
            pid = by_plan[row["order"]]
            for trade, names in row["crew"].items():
                workers[pid].update(names)
                changes[pid,trade][row["begin"]] += len(names)
                changes[pid,trade][row["finish"]] -= len(names)
        for (pid, trade), segments in sorted(changes.items()):
            total, start = 0, None
            for at, n in sorted(segments.items()):
                if total and start is not None:
                    output["periods"].append(dict(plan=pid, trade=trade, begin=start, finish=at, demand=total))
                total += n
                start = at
    for plan in trial["plans"]:
        pid = plan["plan"]
        check = audit["plans"].get(pid, {})
        sources = {name: {k:v for k,v in status.items() if k in ("state","version","applied_version")}
                   for name,status in check.get("sources", {}).items()}
        start, width = plan["begin"], plan["window"]
        resume = choice.get("resume", {}).get(pid) if accepted else None
        output["plans"].append(dict(plan=pid, unit=plan["unit"], start=start, window=width,
            offset=check.get("offset"), extension=check.get("extension"),
            source_status=sources, external_ok=check.get("ok", False),
            constraints_status="外部冲突" if not check.get("ok") else "已核条件" if check.get("ready") else "外部待核",
            tested_adjustments=variations[pid], permitted_offset=check.get("offset_range"),
            tested_shortening=reductions.get(pid),
            max_extend=check.get("max_extend"), estimated_resume=resume,
            minutes=resume-start if resume is not None else None,
            slack=start+width-resume if resume is not None else None,
            people=len(workers[pid]) if accepted else None,
            unscheduled=sum(by_plan.get(k)==pid for k in choice.get("deferred", [])) if accepted else None))
    if usable and not choice.get("offsets") and not choice.get("daily_changes"):
        for mode in ("direct", "adjusted"):
            data = (result.get("loan_capacity") or {}).get(mode) or {}
            for row in data.get("requests", []):
                output["capacity"].append(dict(mode=mode, begin=row["begin"], finish=row["finish"],
                    trade=row["trade"], available=len(row["workers"]), shortage=row["shortage"]))
    return output


_SHEETS = {"records":"外部约束", "plans":"机组测算", "periods":"分时需求", "capacity":"借调测算"}
_COLUMNS = ["source","plan","unit","version","status","hard","valid_from","valid_until", *_FIELDS]


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",",":"))


def save_external(path, payload):
    """JSON 原样保存；Excel 每条约束或结果一行，复合列用 JSON 数组或对象。"""
    path = Path(path)
    if path.suffix.lower() == ".json":
        path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
        return
    if path.suffix.lower() != ".xlsx":
        raise ValueError("仅支持 JSON 或 XLSX")
    from openpyxl import Workbook
    book = Workbook()
    def append(sheet, values):
        raw = [(_encoded(v) if isinstance(v, (dict,list)) else v) for v in values]
        if any(isinstance(v,str) and len(v)>32767 for v in raw):
            raise ValueError("字段超过 Excel 单元格限制，请使用 JSON")
        sheet.append(raw)
        for cell in sheet[sheet.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"
    meta = book.active
    meta.title = "交换信息"
    append(meta, ["字段", "值（JSON）"])
    for key, value in payload.items():
        if key not in _SHEETS:
            append(meta, [key, _encoded(value)])
    for key, title in _SHEETS.items():
        if key not in payload:
            continue
        sheet = book.create_sheet(title)
        rows = payload[key]
        cols = list(dict.fromkeys([*(_COLUMNS if key=="records" else []), *(c for r in rows for c in r)]))
        append(sheet, cols or ["空"])
        for row in rows:
            append(sheet, [row.get(k) for k in cols])
        sheet.auto_filter.ref = sheet.dimensions
    for sheet in book:
        sheet.freeze_panes = "A2"
        for first in sheet[1]:
            sheet.column_dimensions[first.column_letter].width = 24
    book.save(path)
    book.close()


def load_external(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8-sig"))
    if path.suffix.lower() != ".xlsx":
        raise ValueError("仅支持 JSON 或 XLSX")
    from openpyxl import load_workbook
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    output = {}
    try:
        def values(sheet):
            for row in sheet.iter_rows():
                if any(c.data_type == "f" for c in row):
                    raise ValueError("外部约束只接受明确值，不能使用公式")
                yield [c.value for c in row]
        if "交换信息" in book:
            meta = values(book["交换信息"])
            next(meta, None)
            for k, v in meta:
                if k:
                    output[k] = json.loads(v)
        for key, title in _SHEETS.items():
            if title not in book:
                continue
            rows = values(book[title])
            cols = next(rows, [])
            if len(cols) != len(set(cols)) or not all(isinstance(c,str) for c in cols):
                raise ValueError(f"{title} 列名缺失或重复")
            target = output[key] = []
            for values_row in rows:
                row = {}
                for k,v in zip(cols,values_row):
                    if v is None and key == "records":
                        continue
                    if isinstance(v, datetime):
                        v = v.isoformat()
                    if isinstance(v, str) and k in ("allowed_windows","forbidden_windows","offset_range",
                                                   "source_status","tested_adjustments","permitted_offset"):
                        v = json.loads(v)
                    row[k] = v
                if row:
                    target.append(row)
        if "records" not in output and "plans" not in output:
            raise ValueError("缺少外部约束或机组测算工作表")
        return output
    finally:
        book.close()
