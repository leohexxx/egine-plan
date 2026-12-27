"""Run only against the temporary V7 copy created by run_audit.py."""
import ast
from collections import defaultdict
from copy import deepcopy
from datetime import date, timedelta
import io
import json
from pathlib import Path
import re
import sys
import unittest


HERE=Path(__file__).resolve().parent


def check(value, label):
    if not value:
        raise AssertionError(label)


def reject(callback, label):
    try:
        callback()
    except ValueError:
        return
    raise AssertionError("应拒绝却被接受 "+label)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def verify_evidence(root):
    from tools.acceptance import question_index
    from tools.coverage_map import EVIDENCE
    from tools.scope_delta import DELTA
    ids=list(question_index())
    wanted=[f"{i}{suffix}" for i in range(1,114)
            for suffix in (("a","b") if i in (2,15,23) else ("",))]
    check(ids==wanted==list(EVIDENCE),"原问题与覆盖映射的顺序或数量有误")
    mapped=read(HERE/"supplement.json")
    check(list(mapped)==wanted,"补充映射的题号有误")
    methods={}
    fourth=[]
    explicit=defaultdict(list)
    for path in sorted((root/"tests").glob("test_*.py")):
        for cls in ast.parse(path.read_text("utf-8-sig")).body:
            if not isinstance(cls,ast.ClassDef):
                continue
            for node in cls.body:
                if not isinstance(node,ast.FunctionDef) or not node.name.startswith("test_"):
                    continue
                name=node.name
                check(name not in methods,"同名测试无法区分 "+name)
                methods[name]=dict(module=path.stem,cls=cls.name,line=node.lineno)
                if path.stem.startswith("test_four_"):
                    fourth.append(name)
                for tag in re.findall(r"(?:^|_)q0*(\d+[ab]?)(?=_|$)",name):
                    if tag in mapped:
                        explicit[tag].append(name)
    selected=set(fourth)
    for q in wanted:
        primary=EVIDENCE[q][1]
        mapped[q]=list(dict.fromkeys([*mapped[q],*explicit[q]]))
        mapped[q]=[n for n in mapped[q] if n!=primary]
        check(mapped[q] and primary in methods,"该条无独立补充证据 "+q)
        selected.update(mapped[q])
        selected.add(primary)
    check(selected.issubset(methods),"补充映射指向了不存在的测试 "+str(selected-set(methods)))
    names=[".".join([methods[t]["module"],methods[t]["cls"],t]) for t in sorted(selected)]
    suite=unittest.defaultTestLoader.loadTestsFromNames(names)
    stream=io.StringIO()
    results=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    check(results.wasSuccessful() and not results.skipped and not results.expectedFailures
          and results.testsRun==len(names),stream.getvalue()[-2500:])
    check(all(n in selected for n in fourth),"第四轮专项缺失")
    return dict(related=mapped,by_method=methods,rerun=sorted(selected),fourth=sorted(fourth),
                expanded=list(DELTA))


def probes(root):
    from planner.forecast import _Calendar, _opening, forecast
    from planner.source import prepare_source
    from planner.coordination import compare_units
    from planner.rescue import recommend_rescue
    from planner.memory_ga import solve
    from planner.external import audit_external, normalize_external
    from planner.timeline import audit_timeline
    from planner.service import trial
    from planner.verify import check_schedule
    from test_four_daily import chain
    from test_four_external import external
    from test_joint_policy import emergency, scenario, event
    from test_memory_hours_regressions import night_plan

    def sample(key):
        return read(root/"examples"/(key+".json"))

    items=[]
    def pair(questions, title, positive, negative):
        items.append(dict(questions=questions.split(),title=title,positive=positive,negative=negative))
    # Permission snapshots are separate from the individual decision.
    data=sample("change_log")
    before=deepcopy(data)
    check(not prepare_source(data)["binding"]["D3"]["current_links"],"授权解除未生效")
    check(data==before,"解除操作修改了输入")
    unauthorized=deepcopy(data)
    unauthorized["link_roles"]["releasers"]=[]
    unauthorized["decisions"][0]["authorized"]=True
    reject(lambda:prepare_source(unauthorized),"仅在决定中声明授权")
    wrong=deepcopy(data)
    wrong["decisions"][0]["version"]="v99"
    reject(lambda:prepare_source(wrong),"原版本不符")
    check(prepare_source(dict(data,decisions=[]))["binding"]["D3"]["current_links"],
          "本次解除泄漏至后续副本")
    pair("11 13","本次解除权限","有权人员解除后，去掉决定再算仍有原依赖","空授权名单加自报授权、错版本均拒绝")

    # Remove the one-minute slack around a daily chain with protected successors.
    for end in (660,659):
        case=chain()
        case["events"][1]["latest_finish"]=end
        frozen=deepcopy(case)
        report=compare_units(case)
        branch=report["adjust_daily"]
        check(case==frozen,"日修试排改变原单")
        if end==660:
            after=[r["after"] for r in branch["daily_changes"]]
            check(branch["daily_network_verified"] and after[0]["finish"]<=after[1]["begin"]
                  and after[1]["finish"]==660,"日修顺序或截止时刻")
        else:
            check(branch is None,"日修在截止时间之后仍获建议")
    pair("67 81","日修后继期限","允许至第 660 分钟时整链衔接","后继期限缩至第 659 分钟时不建议移动")

    for limit in (30,29):
        data=emergency()
        data["impact_case"]["external"]=external(max_extend=limit)
        before=deepcopy(data)
        out=recommend_rescue(data)
        impact=out["impact"]
        option=impact["options"][-1]
        check(before==data and not out["selected"] and not impact["write_back"]
              and impact["management_required"],"抢修自动修改或抽调保护项目")
        check(impact["delay_measured"]==(limit==30),"停机延长许可未核实")
        check(option["extension_minutes"]==({"U":30} if limit==30 else None),"延长量伪报")
    pair("68 82 103","抢修延时审批边界","准许延长 30 分钟时给出评估并等待确认","只允许 29 分钟时不报告为可行延时")

    for end in (600,599):
        data=sample("rescue_trial")
        data["workers"]=[data["workers"][1],data["workers"][3]]
        data["workers"][1]["certificates"]["焊接证"][0][1]=end
        before=deepcopy(data)
        result=recommend_rescue(data)
        check(data==before and ("D" in {p["worker"] for p in result["selected"]})==(end==600),
              "证书未覆盖整段或推荐改写输入")
        check(result["shortage"]==({} if end==600 else {"焊工":1}),"人员缺口边界失真")
    pair("17 20 74 75 76 77 108","证书有效期","高履历人员证书覆盖至第 600 分钟时合格",
         "证书早失效 1 分钟时拒绝该人员，报告缺 1 名焊工")

    # A later unconfirmed external event must not erase restrictions still in force.
    prior=external(max_extend=0,valid_until=720)
    newer=external(2,max_extend=30,status="pending")
    case=normalize_external(scenario(external_before=prior,external=newer))
    case["plans"][0]["window"]+=30
    result=audit_external(case)
    check(not result["ready"] and not result["ok"]
          and result["plans"]["U"]["sources"]["生产"]["applied_version"]==1,"待核版本放宽旧约束")
    approved=normalize_external(scenario(external_before=prior,external=external(2,max_extend=30)))
    approved["plans"][0]["window"]+=30
    result=audit_external(approved)
    check(result["ready"] and result["ok"],"同一版本批准后不生效")
    pair("82 83","外部限制版本","新版本确认后允许延长 30 分钟","待核版本不能解除原有零延长限制")

    data=sample("source")
    data["scans"].extend(deepcopy(data["scans"]))
    w=next(w for w in data["plan"]["workers"] if w["id"]=="W2")
    w["team_periods"]=[{"team":"T1","from":"2026-05-01","until":"2026-05-10"},
                       {"team":"T2","from":"2026-05-10","until":"2026-06-01"}]
    history=prepare_source(data)["experience"]
    check(history["people"]["W2"]["S1"]==dict(visits=1,days=2)
          and history["teams"]["T1"]["S1"]==dict(visits=1,days=1)
          and history["teams"]["T2"]["S1"]==dict(visits=0,days=1),"跨班组参与数重复")
    w["team_periods"][1]["from"]="2026-05-11"
    reject(lambda:prepare_source(data),"班组历史漏日期")
    pair("18 19 71 72 78 79 80","实际扫码归属","两天重复扫码，个人 1 人次 2 人天，转组前后各 1 人天",
         "第二个扫码日无归属记录时拒绝归集")

    # The oracle enumerates workdays inclusively, independent of V7's backwards walk.
    start=date(2023,12,1)
    days=[start+timedelta(days=i) for i in range(500)]
    holidays={date(2024,2,29),date(2024,10,1),date(2024,12,31)}
    makeup={date(2024,2,24),date(2024,9,29),date(2025,1,4)}
    work=_Calendar(dict(holidays=sorted(map(str,holidays)),makeup=sorted(map(str,makeup))))
    valid=[d for d in days if d in makeup or (d.weekday()<5 and d not in holidays)]
    for stop in days[30:]:
        check(_opening(stop,"定修",work)==[x for x in valid if x<stop][-8],"工作日切换")
        prev_monday=stop-timedelta(days=stop.weekday()+7)
        check(_opening(stop,"日修",work)==prev_monday+timedelta(days=3),"日修周四")
    check(_opening(date(2024,4,30),"年修",work)==date(2024,2,29),"年修跨闰月")
    reject(lambda:_Calendar(dict(holidays=["2024-02-29"],makeup=["2024-02-29"])),"休假与调休冲突")
    pair("84 85 90","开单日期独立枚举","470 个停机日逐一核对前 8 个工作日和上周四，另核年修跨闰月",
         "同日既休假又调休上班时拒绝")

    raw=sample("forecast_routes")
    base=forecast(raw)["plans"]["A16"]["replacement"]
    check(base["confirmed"] and base["full_coverage"],"完整覆盖且有承接时未确认")
    raw["plans"][0]["orders"][0]["locked"]=True
    changed=forecast(raw)["plans"]
    check(not changed["A16"]["replacement"]["confirmed"] and not changed["A20"]["dispatch_ready"],
          "锁定单被自动承接")
    pair("87 91 92","长短修重合","完整覆盖且逐单确认可承接","锁定单不能被转入并直接派工")

    data=night_plan()
    good=solve(data,evaluations=1)
    snapshot=deepcopy(good["record"])
    same=solve(data,evaluations=1,record=snapshot,replay_only=True)
    check(same["memory"]["exact_reuse"] and same["business_verified"],"有效历史未复核")
    for change in (dict(allow_night=False),dict(rules=dict(data["rules"],max_work=89)),
                   dict(rules=dict(data["rules"],rolling=89))):
        out=solve(dict(data,**change),evaluations=1,record=snapshot,replay_only=True)
        check(not out["memory"]["exact_reuse"] and not out["business_verified"] and "rows" not in out,
              "记忆绕过新规则")
    check(snapshot==good["record"],"复验修改历史记录")
    pair("25 28 31 99 100","旧解受新约束复核","原夜班 90 分钟完整复验后可复用",
         "禁夜，或连续上限、滚动上限任一改为 89 分钟时均不能返回历史班表")

    for gap in (480,479):
        case=scenario()
        case["rules"].update(max_work=60,rest=480,rolling=120)
        case["workers"][0]["normal"]=[[480,1200]]
        case["events"]=[event(begin=480,finish=540),event(begin=540+gap,finish=600+gap)]
        checked=audit_timeline(case)
        check(checked["ok"]==(gap==480),"有效休息重置界线")
    pair("25 26 27 66","连续休息边界","两段各 60 分钟，中间休满 480 分钟可以重新计时",
         "只休息 479 分钟不得清零")

    plan=prepare_source(sample("source_confirmed"))["plan"]
    original=trial(plan)["solutions"][0]["rows"]
    check(not check_schedule(plan,original),"施工基线异常")
    changed=deepcopy(original)
    row=next(r for r in changed if r["order"]=="O2")
    row["begin"]-=plan["tick"]
    row["finish"]-=plan["tick"]
    check(any("前置" in e or "搭接" in e or "先后" in e for e in check_schedule(plan,changed)),
          "前置刚结束前即开工未被识别")
    pair("4 7 8 10 104","前置完成节点","原计划的复装在焊接结束后开工","复装提前一个时间步长会被前置检查拦截")
    return items


if __name__=="__main__":
    root=Path(sys.argv[1]).resolve()
    output=Path(sys.argv[2])
    if root==HERE.parents[1]/"调度引擎V7":
        raise SystemExit("只能对临时副本复验")
    sys.path[:0]=[str(root),str(root/"tests")]
    result={"probes":probes(root)}
    if "--probes-only" not in sys.argv:
        result.update(verify_evidence(root))
    output.write_text(json.dumps(result,ensure_ascii=False),encoding="utf8")
    print(len(result["probes"]), "组独立正反例通过")
