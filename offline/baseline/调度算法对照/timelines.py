"""Export one human-readable CSV per accepted final solution. Retain full JSON evidence."""
import baseline
from collections import Counter
from pathlib import Path
import csv
from bench import ROOT,OUT,dataset,read,CASES,digest
from planner.multistart import _score
from planner.memory_ga import clean
from planner.scoring import metrics,rank


EVENTS={"work":"施工","transfer":"转场","briefing":"集中交底","busy":"其他占用","wait":"人员等待"}
def clock(t):
    return f"第{t//1440+1}日 {t//60%24:02d}:{t%60:02d}"


def export(r,case):
    path=ROOT/r['file']
    rec=read(path)
    sol=rec["best"]
    assert rec['input']==digest(case) and rec['trace'][-1]['sha']==digest(sol)
    joint='plans' in case
    plans=case.get("plans",[case])
    by_order={o["id"]:(p,o) for p in plans for o in p["orders"]}
    people={w['id']:w for w in case['workers']}
    selected=set(x["order"] for x in sol["rows"])
    assert len(selected)==r['count']
    lines=[]
    briefs={f"交底-{b['plan']}-{b['team']}":b['plan'] for b in sol['briefings']}
    def record(code,item,wid,trade,kind,full=False):
        owner,o=by_order.get(code,({},{}))
        w=people.get(wid,{})
        a,b=item.get("begin"),item.get("finish")
        hh=lambda k:clock(k) if joint and k is not None else ""
        lines.append([r["case"],r["seed"],r["method"],wid,kind,
             owner.get("plan",briefs.get(code)),item.get("plant",owner.get("plant")),
             item.get("unit",owner.get("unit")),item.get("equipment",o.get("equipment")),
             code,o.get("standard"),o.get("priority"),item.get("step"),trade,w.get("main"),w.get("company"),
             a,b,hh(a),hh(b),b-a if a is not None else "",item.get("normal_minutes") if full else "",
             item.get("overtime_minutes") if full else "",item.get("night_minutes") if full else "",
             item.get("from_order"),item.get("category")])
    if joint:
        q=_score(case,'time','company',sol['rows'],sol['briefings'])
        assert q["rank"]==r['rank'] and q['people']==r['people']
        events=q["timeline"]["events"]
        assert sum(e['minutes'] for e in events if e["kind"]=="transfer")==r["transfer"]
        assert sum(e.get("overtime_minutes",0) for e in events)==r["overtime"]
        for e in sorted(events,key=lambda e:(e["worker"],e["begin"],e["finish"],e.get("order",""))):
            record(e.get("order",""),e,e['worker'],e.get('trade'),EVENTS.get(e['kind'],e['kind']),True)
    else:
        q=metrics(clean(case),sol['rows'])
        assert list(rank(q))==r['rank'] and q["people"]==r['people']
        tasks=[(wid,row["begin"],row["order"],trade,row) for row in sol['rows'] for trade,crew in row['crew'].items() for wid in crew]
        for wid,start,code,trade,row in sorted(tasks,key=lambda x:x[:4]):
            record(code,row,wid,trade,'施工')
    for row in sol['rows']:
        if not any(row['crew'].values()):record(row['order'],row,'','','无人参与的工序')
    for code in sorted(by_order.keys()-selected):
        record(code,{},'','','未入选')
    out=ROOT/'排班明细'/r["case"]/(str(r['seed'])+'-'+r['method']+'.csv')
    out.parent.mkdir(exist_ok=True,parents=True)
    with out.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["样例","种子","方法","人员编号","动作","计划","厂部","机组","设备","单号或交底编号",
                    "标准","优先级","工序","岗位","主工种","所属单位","开始分钟","结束分钟","开始时间","结束时间",
                    "持续分钟","正常分钟","加班分钟","夜间分钟","转场来源","原任务类别"])
        w.writerows(lines)
    return len(lines)


def main():
    data={k:dataset(k) for k in CASES}
    report=read(OUT/"report.json")
    totals=Counter()
    for r in report["evidence"]:
        if r["ok"]:
            totals['班表']+=1
            totals['明细行数']+=export(r,data[r["case"]])
    assert totals['班表']==report['verified']
    print(dict(totals))


if __name__=="__main__":main()
