"""Standalone, read-only comparison of short-window trial schedules."""
from html import escape


def _h(value):
    return escape(str(value)) if value is not None else "—"


def _ids(values):
    return "、".join(_h(x) for x in values or []) or "无"


def _table(headings, rows):
    head = "".join(f"<th scope=col>{title}</th>" for title in headings)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row)
                   + "</tr>" for row in rows)
    return f"<div class=scroll><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _issues(report):
    content = []
    for key, label in [("missing_required", "必做范围受阻，整次按期尚不能确认"),
                       ("blocked", "依赖受阻"), ("required", "本次必须实施，含必要前置")]:
        if report.get(key):
            content.append(f"<p><strong>{label}</strong>　{_ids(report[key])}</p>")
    errors = report.get("errors") or []
    if errors:
        content.append(_table(("委托单", "标准项目", "工序", "字段", "需核实的问题"),
                              ([_h(err.get(k)) for k in ("order", "standard", "step", "field", "message")]
                               for err in errors)))
    if report.get("patches"):
        content.append("<h3>当次补值 · 未修改维标</h3>")
        content.append(_table(("委托单", "工序", "字段", "原值", "临时值"),
                              ([_h(p.get(k)) for k in ("order", "step", "field", "original", "value")]
                               for p in report["patches"])))
    if not content:
        return ""
    level = "warning" if errors or report.get("missing_required") or report.get("blocked") else ""
    return f'<aside class="{level}">' + "".join(content) + "</aside>"


def _card(i, solution):
    values = (("预计复机", "resume", "分钟"), ("施工人数", "people", "人"),
              ("同时施工峰值", "peak", "人"), ("匹配罚分", "cost", "分"))
    stats = "".join(f"<div><dt>{label}</dt><dd>{_h(solution.get(key))}<small>{unit}</small></dd></div>"
                    for label, key, unit in values)
    verified = "样例约束核验通过" if solution.get("verified") is True else "未确认通过核验"
    if solution.get("model_verified") and not solution.get("business_verified"):
        verified = "仅短班模型核验通过，业务条件未核全"
    briefing = ""
    if solution.get("briefings"):
        briefing = (f'<p>交底 {len(solution["briefings"])} 场，合计 {_h(solution["briefing_minutes"])} 人分。'
                    f'施工、交底及转场合计 {_h(solution["occupied_minutes"])} 人分。</p>')
    return (
        f'<article><a href="#s{i}">{_h(solution.get("title"))} ↓</a>'
        f'<p>{_h(solution.get("status"))} · {verified}</p><dl>{stats}</dl>'
        f'{briefing}<p>所排委托单　{_ids(solution.get("selected"))}</p>'
        f'<p>优先项目未排，须协调　{_ids(solution.get("to_confirm"))}</p>'
        f'<p>允许延期项目建议暂缓　{_ids(solution.get("suggest_defer"))}</p></article>'
    )


def _crew_curve(rows, window):
    """Count distinct assigned workers on half-open spans, excluding unattended steps."""
    times = sorted({0, window} | {r[k] for r in rows for k in ("begin", "finish")})
    intervals = []
    for a, b in zip(times, times[1:]):
        names = {name for r in rows if r["begin"] <= a < r["finish"]
                 for people in (r.get("crew") or {}).values() for name in people}
        if intervals and intervals[-1][2] == len(names):
            intervals[-1][1] = b
        else:
            intervals.append([a, b, len(names)])
    return intervals


def _chart(rows, window):
    if window <= 0:
        return ""

    def position(a, b):
        return f"left:{100*a/window:.5f}%;width:{100*(b-a)/window:.5f}%"

    axis = "".join(f'<span>+{round(window*k/6)}</span>' for k in range(7))
    lanes = [f'<div class=lane><b>停机后 · 分钟</b><div class=axis>{axis}</div></div>']
    for r in rows:
        a, b = r["begin"], r["finish"]
        title = _h(r.get("label") or r.get("step"))
        level = {"P1": "p1", "P2": "p2"}.get(r.get("priority"), "")
        if not r.get("crew"):
            level = "wait"
        lanes.append(
            f'<div class=lane><span>{_h(r.get("order"))} · {title}</span><div class=track>'
            f'<i class="{level}" style="{position(a,b)}" title="+{a} 至 +{b} 分钟"></i></div></div>'
        )
    curve = _crew_curve(rows, window)
    peak = max(1, max(n for _, _, n in curve))
    bars = ""
    for a, b, n in curve:
        if n:
            bars += (f'<i style="{position(a,b)};height:{100*n/peak:.3f}%" '
                     f'title="+{a} 至 +{b} 分钟，{n} 人">{n if (b-a)*50 >= window else ""}</i>')
    label="实际施工人数（含交底）" if any(r.get("priority")=="集中交底" for r in rows) else "实际施工人数"
    lanes.append(f'<div class=lane><b>{label}</b><div class="track curve">{bars}</div></div>')
    return '<div class=scroll><div class=plot>' + "".join(lanes) + "</div></div>"


def _detail(i, solution, window):
    sessions = [dict(order=b.get("team"),step="交底",label="安全交底",priority="集中交底",
                     crew={"参加人员":b["workers"]},begin=b["begin"],finish=b["finish"])
                for b in solution.get("briefings",[])]
    rows = sorted([*sessions,*(solution.get("rows") or [])],
                  key=lambda r: (r["begin"], r["finish"], str(r.get("order"))))
    heading = f'<h2 id="s{i}">{_h(solution.get("title"))} · 施工明细</h2>'
    if not rows:
        return heading + "<p>本方案暂无可展示工序。</p>"
    table = []
    for row in rows:
        team = "　".join(f"{_h(job)} · {_ids(names)}" for job, names in (row.get("crew") or {}).items())
        table.append((_h(row.get("order")), _h(row.get("priority")), _h(row.get("step")),
                      _h(row.get("label")), f'+{_h(row["begin"])} ～ +{_h(row["finish"])}', team or "无人值守"))
    return (
        heading + '<p class=legend><b>必须实施 P0</b><b>优先实施 P1</b><b>允许延期 P2</b>'
        '<b>无人等待</b>　颜色按原等级，必做前置见上方清单</p>'
        + _chart(rows, window) + "<h3>岗位及人员时段</h3>"
        + _table(("单号", "原等级", "工序", "工作内容", "停机后分钟", "工种与人员"), table)
    )


_CSS = """
*{box-sizing:border-box}body{margin:0;background:#f2f5f2;color:#18392f;
font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1100px;padding:28px;margin:auto}header{background:#073f35;color:white;
padding:24px 30px;border-radius:16px}header small{color:#f5c18e;font-size:14px;letter-spacing:1px}
h1,h2,h3,p,dd{margin:0}h1{font-size:28px;margin:8px 0}h2{font-size:21px;margin:30px 0 10px}
h3{font-size:16px;margin:16px 0 8px}p{margin:6px 0}aside,article,.plot,table{background:white}
aside,article{border:1px solid #d3dfd9;padding:16px 20px;margin:16px 0;border-radius:12px;
overflow-wrap:anywhere;min-width:0}.warning{border-left:5px solid #ad4a0c;background:#fff6e9}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));gap:16px}
article{margin:0;border-top:4px solid #126e5c}article+article{border-top-color:#bd5512}
a{color:#06483a;font-weight:700;text-decoration:none;font-size:19px}a:hover{text-decoration:underline}
dl{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}dt,.legend,footer{font-size:13px;color:#456159}
dd{font-size:25px;font-weight:700}dd small{font-size:12px;margin-left:3px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px;min-width:580px}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid #d8e4dc;overflow-wrap:anywhere}
th{background:#dcebe3}tr:nth-child(even){background:#f8faf9}main>div td:nth-child(5){white-space:nowrap}
.plot{padding:12px 20px;min-width:660px;font-size:13px}.lane{display:grid;
grid-template-columns:25% 1fr;align-items:center;border-bottom:1px solid #e4ebe7;min-height:32px}
.lane>span{padding-right:8px;overflow-wrap:anywhere}.axis{display:flex;justify-content:space-between}
.track{height:100%;position:relative;background:linear-gradient(to right,#d9e3dc 1px,transparent 1px) 0 0/16.66667% 100%}
i,.legend b:before{background:#126e5c}i{position:absolute;top:21%;height:58%;border-radius:3px}
.legend b{margin-right:14px}.legend b:before{content:"";display:inline-block;width:13px;height:10px;margin-right:4px}
.p1,.legend b:nth-child(2):before{background:#c15b15}.p2,.legend b:nth-child(3):before{background:#477394}
.wait,.legend b:nth-child(4):before{background:repeating-linear-gradient(135deg,#849690 0 3px,#e5eee9 3px 6px)}
.curve{height:94px;margin-top:18px}.curve i{top:auto;bottom:0;background:#9acdb8;
color:#073f35;text-align:center;font-style:normal;font-weight:bold;border-top:2px solid #126e5c;border-radius:0}
footer{border-top:1px solid #c7d6cc;padding-top:14px;margin-top:24px}
@media(max-width:600px){main{padding:12px}header,article,aside{padding:16px}dl{grid-template-columns:1fr 1fr}h1{font-size:22px}}
@media print{body{background:white;font-size:11px;print-color-adjust:exact}main{padding:0}
.grid{grid-template-columns:1fr 1fr}.plot,table{min-width:0;font-size:10px}
.scroll{overflow:visible}th,td{padding:4px}article{padding:10px}h2,h3{break-after:avoid}
tr,article,.plot{break-inside:avoid}dd{font-size:17px}dt,.legend{font-size:10px}}
"""


def render_html(result: dict) -> str:
    """Render a complete UTF-8 report without networks, external fonts or scripts."""
    plan = _h(result.get("plan"))
    solutions = result.get("solutions") or []
    cards = "".join(_card(i, s) for i, s in enumerate(solutions))
    detail = "".join(_detail(i, s, result.get("window", 0)) for i, s in enumerate(solutions))
    summary = "方案对比" if solutions else "暂无可展示方案"
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><link rel="icon" href="data:,"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{plan} · 定年修试算</title><style>{_CSS}</style><body><main>
<header><small>调度引擎 V7　/　{plan}　/　单机组试算</small><h1>{_h(result.get('status'))}</h1>
<p>停机窗口 {_h(result.get('window'))} 分钟　交付预留 {_h(result.get('delivery'))} 分钟　试车预留 {_h(result.get('restart'))} 分钟</p></header>
<p>{_h(result.get('scope',''))}</p>{_issues(result)}
<h2>{summary}</h2><div class="grid">{cards}</div>
<p>复机时间从停机起算。主目标为{_h(result.get('objective','尽早复机'))}，综合方案容差 {_h(result.get('tolerance'))} {_h(result.get('tolerance_unit','分钟'))}。人员匹配罚分越低越好。</p>
{detail}
<footer>仅作样例测算，不能作为正式派工依据。曲线按同一时刻实际施工人员去重，不计无人值守的等待。</footer>
</main></body></html>"""
