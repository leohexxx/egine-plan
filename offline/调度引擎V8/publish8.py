"""Render the offline dashboard and inspectable CSV examples, without starting a new search."""
import json, csv
from pathlib import Path
from tempfile import TemporaryDirectory
from bench import ROOT,read,save
from race import OUT,file,sha,data_for
from check import require
import run,regress
from compare import DEST
from hours import verify as verify_hours

EXAMPLES=("T01H","S150","S500","J500","J1000","F500")
HTML=ROOT/'V8验收报告.html'


def examples(dest,cases=EXAMPLES):
    for c in cases:
        row=read(file('cold',c,113))
        d=data_for(c)
        child=dest/c
        child.mkdir(exist_ok=True,parents=True)
        require(row["verified"] and row["business_verified"],c)
        for key,prefix in (("primary","主方案"),("balanced","平衡方案")):
            if key=="balanced" and row["duplicate"]:continue
            choice=row[key]
            run.export_csv(child/prefix,d,choice,'company','time')
            with (child/(prefix+'委托单.csv')).open(encoding='utf-8-sig') as f:
                rows=list(csv.DictReader(f))
            require(len(rows)==sum(len(p['orders']) for p in d.get("plans",[d])),c)
            require({r['委托单'] for r in rows if r['已排入']=='True'}==set(choice['selected']),c)
            require(not any(r['可建议延期']=='True' and (r['本次必做含前置']=='True' or
                        r['已排入']=='True') for r in rows),c)
            with (child/(prefix+'工序.csv')).open(encoding='utf-8-sig') as f:
                crew={r['人员编号'] for r in csv.DictReader(f) if r['人员编号']}
            require(len(crew)==choice["people"],("roster",c))
        save(child/"说明.json",dict(样本=c,种子=113,输入指纹=row["input"],
                        平衡案与主案相同=row["duplicate"],工期容差分钟=row["tolerance"],
                        主方案排名=row['primary']['rank'],平衡方案排名=row['balanced']['rank'],
                        计时上限秒=row["budget"],正式下发=False))


def render(data,hours):
    stats=read(DEST/'regression.json')
    doc={k:data[k] for k in ('machine','groups','pairs','stats','result','historical')}
    doc.update(date=data['runs'][-1]['end'][:10],rules=regress.matrix()[1:],hours=hours,
               tests=stats['passed'],inherited=read(ROOT/'audit/evidence.json')['stats']['tests'])
    payload=json.dumps(doc,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    return (ROOT/'report_template.html').read_text(encoding="utf8").replace(
        '__DATA__',payload.replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026'))


def publish():
    data=read(DEST/'comparison.json')
    text=render(data,verify_hours())
    examples(ROOT/'班表示例')
    HTML.write_bytes(text.encode("utf8"))
    print("已从核验过的班表生成报告和示例",len(text))


def verify():
    data=read(DEST/'comparison.json')
    require(HTML.read_bytes()==render(data,verify_hours()).encode("utf8"),"report data")
    with TemporaryDirectory() as tmp:
        root=Path(tmp)/"example"
        examples(root)
        for f in root.rglob("*"):
            if f.is_file():
                orig=ROOT/"班表示例"/f.relative_to(root)
                if f.suffix==".json":require(read(f)==read(orig),orig)
                else:require(sha(f)==sha(orig),orig)
    print("PASS 报告与排班导出")


if __name__=="__main__":publish()
