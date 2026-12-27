"""单个分时岗位需求的只读试借。保留原班次、已核验工序/交底/日修和待命。

query(data, sol, request) 使用当天零点起算的整数分钟。source 为空时检查
接收方以外的各单位，否则只评估指定调出单位。该查询不创建正式派工或占用。
"""
from collections import defaultdict
from time import perf_counter

import views84  # Initializes the frozen V7–V8.1 paths shared by V8.4.
from planner.calendar_policy import apply_calendars
from planner.loans import _fixed_calendars
from planner.qualification import qualified
from planner.timeline import _travel, audit_timeline

TRIAL = "V84-直接支援试算"
LABEL = dict(transfer="转场", work="施工", briefing="交底", wait="待命", busy="外部占用")


def _check(data, req):
    if not isinstance(req, dict):
        raise ValueError("需按字段填写支援需求")
    plans = [p for p in data["plans"] if p["plan"] == req.get("plan")]
    if len(plans) != 1:
        raise ValueError("请选择接收机组")
    plan = plans[0]
    companies = {w.get("company") for w in data["workers"] if w.get("company")}
    source, dest = req.get("source", ""), req.get("company")
    if not isinstance(dest, str) or dest not in companies:
        raise ValueError("请选择接收检修单位")
    if not isinstance(source, str) or source and (source not in companies or source == dest):
        raise ValueError("调出单位须与接收方不同，留空可查其他全部单位")
    trade = req.get("trade")
    if not isinstance(trade, str) or not any(trade in w["trades"] for w in data["workers"]):
        raise ValueError("请选择在册工种")
    a, b = req.get("begin"), req.get("finish")
    if type(a) is not int or type(b) is not int or not (
        max(plan["begin"] + plan["delivery"], data.get("now", a)) <= a < b
        <= plan["begin"] + plan["window"] - plan["restart"]
    ):
        raise ValueError("支援时段须在机组交付后、试车前，且不得早于当前时刻")
    if type(req.get("grade")) is not int or req["grade"] < 0:
        raise ValueError("最低等级须为非负整数")
    if type(req.get("count")) is not int or req["count"] <= 0:
        raise ValueError("需求人数须为正整数")
    return plan


def _clock(t):
    days, t = divmod(t, 1440)
    return (f"{days:+d}天 " if days else "") + f"{t // 60:02d}:{t % 60:02d}"


def _task(row):
    if not row:
        return ""
    return (f"{_clock(row['begin'])}–{_clock(row['finish'])} {LABEL[row['kind']]} "
            f"{row.get('order', '')}").rstrip()


def _error_report(job, prev, nxt, rules, errors):
    if any("OVERLAP" in e for e in errors):
        for a, b, direction in ((prev, job, "去程"), (job, nxt, "后续")):
            if a and b:
                needed, _ = _travel(a, b, rules)
                gap = b["begin"] - a["finish"]
                if needed > gap:
                    return f"{direction}转场需 {needed} 分，仅余 {gap} 分，少 {needed-gap} 分"
    codes = {"SHIFT": "超出班次或允许加班范围", "MAX_WORK": "连续工时超限",
             "ROLLING_24": "滚动 24 小时工时超限", "NIGHT": "该时段不允许夜间施工",
             "UNAVAILABLE": "涉及请假、外借或不可用时段", "LOCATION": "缺少可靠的转场位置"}
    for e in errors:
        for code, msg in codes.items():
            if code in e:
                return msg
    return errors[0] if errors else "时间轴无法确认"


def _insert(w, req, plan, rows, original, rules, now, standards):
    """Return candidate/decision and temporary activity. No existing event is mutated."""
    wid, trade = w["id"], req["trade"]
    a, b = req["begin"], req["finish"]
    if w.get("reserve") or w.get("simulated"):
        return "保驾或模拟人员不参与常规支援", None
    if w["trades"].get(trade, -1) < req["grade"]:
        return "工种不符或等级不足", None
    if not qualified(w, trade, a, b):
        return "证件未覆盖支援全程", None
    # Checked before rebuilding the new itinerary: direct loans must never use
    # an apparent gap that is actually a transfer, wait, briefing or daily job.
    for e in rows:
        if a < e["finish"] and e["begin"] < b:
            return "已占用 · " + _task(e), None
    # Busy blocks have already been materialized in the verified timeline.
    fixed = {k: v for k, v in w.items() if k not in ("busy", "busy_locations")}
    jobs = [e for e in rows if e["kind"] != "transfer"]
    prev = next((e for e in reversed(jobs) if e["finish"] <= a), None)
    nxt = next((e for e in jobs if e["begin"] >= b), None)
    job = dict(worker=wid, order=TRIAL, step="支援", kind="work", trade=trade,
               begin=a, finish=b, plant=plan["plant"], unit=plan["unit"],
               equipment=TRIAL, allow_night=plan.get("allow_night", False))
    if "overtime" in plan:
        job["overtime"] = plan["overtime"]
    trial = audit_timeline(dict(rules=rules, workers=[fixed], events=jobs+[job]))
    if not trial["ok"] or trial["warnings"]:
        return _error_report(job, prev, nxt, rules, trial["errors"] + trial["warnings"]), None
    totals = trial["totals"]
    if totals["wait"] < original["wait"]:
        return "往返转场会占用原待命时段", None
    moves = [e for e in trial["events"] if e["kind"] == "transfer"]
    outbound = next((e for e in moves if e.get("order") == TRIAL), None)
    onward = next((e for e in moves if e.get("from_order") == TRIAL), None)
    if outbound and now is not None and outbound["begin"] < now:
        return "已错过去程出发时刻", None
    profile = dict(worker=wid, company=w["company"], main=w.get("main") == trade,
                   grade=w["trades"][trade], history=len(standards.intersection(w.get("history", []))),
                   previous=_task(prev), following=_task(nxt),
                   approach=outbound["minutes"] if outbound else 0,
                   onward=onward["minutes"] if onward else 0,
                   leave=outbound["begin"] if outbound else a,
                   ready=onward["finish"] if onward else b,
                   travel=totals["transfer"] - original["transfer"],
                   overtime=totals["overtime"] - original["overtime"])
    return profile, job


def query(data, sol, request):
    """Only a verified, fully staffed four-unit dispatch may serve as baseline.

    Ranking is primary trade, prior standard projects on the target unit, then
    lower added overtime and travel. Added minutes are net of displaced travel.
    """
    start = perf_counter()
    case = apply_calendars(data)
    plan = _check(case, request)
    if not isinstance(sol, dict) or not all(isinstance(sol.get(k), list) for k in ("rows", "briefings")):
        raise ValueError("请先选择一套完整合规的原排程")
    verified = views84.check_joint(data, sol, "company")
    baseline = verified["timeline"]
    frozen = _fixed_calendars(case, verified)
    by_worker = defaultdict(list)
    for e in baseline["events"]:
        by_worker[e["worker"]].append(e)
    eligible, rejected, jobs = [], [], {}
    standards = {o["standard"] for o in plan["orders"]}
    for w in frozen:
        company, wid = w.get("company"), w["id"]
        if not company or company == request["company"] or request.get("source") not in ("", None, company):
            continue
        person, job = _insert(w, request, plan, by_worker[wid], baseline["workers"][wid]["totals"],
                              case["rules"], case.get("now"), standards)
        if job is None:
            rejected.append(dict(worker=wid, company=company, reason=person))
        else:
            eligible.append(person)
            jobs[wid] = job
    eligible.sort(key=lambda p: (not p["main"], -p["history"], p["overtime"],
                                 p["travel"], -p["grade"], p["worker"]))
    recommended = [e["worker"] for e in eligible[:request["count"]]]
    if recommended:
        check = dict(case, workers=frozen, events=case.get("events", []) + [jobs[w] for w in recommended])
        # All recommended people are tested concurrently, with the original
        # daily work, briefings, named crews and shift templates still in place.
        after = views84.check_joint(check, sol, "company")["timeline"]
        for key in ("transfer", "overtime"):
            change = after["totals"][key] - baseline["totals"][key]
            if change != sum(p["travel" if key == "transfer" else key] for p in eligible[:len(recommended)]):
                raise ValueError("组合复验与单人新增工时不符，请核对原班表")
    return dict(eligible=eligible, rejected=rejected, recommended=recommended,
                shortage=request["count"] - len(recommended),
                elapsed=round(perf_counter()-start, 4),
                message="试借只核对时间与资格，不改原班表。按目标机组不同设备估算转场。")
