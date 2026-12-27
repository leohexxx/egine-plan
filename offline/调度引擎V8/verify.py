"""Offline delivery verification. Never submit business writes or modify evidence."""
from pathlib import Path
import argparse, hashlib,sys,unittest
import bench
from bench import ROOT,read,V7
from check import require
from race import sha

INDEX=ROOT/"交付清单.sha256"


def inventory():
    for p in sorted(ROOT.rglob("*")):
        rel=p.relative_to(ROOT)
        if not p.is_file() or p==INDEX:continue
        if {"outputs",".venv","__pycache__",".pytest_cache"}&set(rel.parts) or p.suffix==".pyc":continue
        if rel.name in ("PAUSE","Thumbs.db",".DS_Store") or rel.name.startswith("~$"):continue
        yield p,rel.as_posix()


def seal():
    text="".join(f"{sha(p)}  {name}\n" for p,name in inventory())
    INDEX.write_bytes(text.encode("utf-8"))
    return len(text.splitlines())


def manifest():
    lines=INDEX.read_text(encoding="utf8").splitlines()
    paths=set()
    for line in lines:
        h,path=line.split("  ",1)
        p=(ROOT/path).resolve()
        require(p.is_relative_to(ROOT) and path not in paths and sha(p)==h,("文件摘要错误",path))
        paths.add(path)
    require({n for _,n in inventory() if n.endswith(".py")}<=paths,"发现未登记的 Python 源文件")
    print("PASS 文件摘要",len(paths),flush=True)


def evidence():
    # Defer imports of optional solver helpers until the inventory is checked.
    import regress,oracle8
    regress.matrix()
    o=oracle8.replay()
    require(o["pairs"]==39 and o["legal_schedules"]==50431,"变更小样数量")
    require(all(v["optimal_hits"]==33 and v["infeasible_public_proven"]==6
                and v["infeasible_emitted"]==0 for v in o["runs"].values()),"穷举不符")
    print("PASS 独立穷举",o["pairs"],flush=True)
    from hybrid import context,score,read_memory
    d=context(read(ROOT/"examples/两方案演示.json"))
    folder=ROOT/"班表示例/两方案演示"
    plan=read(folder/"result.json")
    hist,state=read_memory(folder/"history.json.gz",d,"company")
    require(state=="same" and plan["business_verified"],"两案记忆")
    for key,rank in [('primary',[0,0,120,2]),('balanced',[0,0,150,0])]:
        z=plan[key]
        witness=score(d,z["rows"],z["briefings"])
        require(z["rank"]==rank==witness["rank"] and
              (hist if key=="primary" else hist[key])["rows"]==z["rows"],key)
    print("PASS 两方案演示",flush=True)


def delivery():
    import hours,publish8,compare,check
    a=read(ROOT/"evidence/comparison.json")
    require(len(a["runs"])==176 and len(a["groups"])==30 and len(a["pairs"])==59,"trial census")
    for row in a["runs"]:
        require(sha(ROOT/row['file'])==row['hash'],row['file'])
    check.main()
    actual=[compare.main_group(g) for g in read(compare.E/'report.json')["groups"]]
    require(a["groups"]==actual and a["result"]==compare.tallies(actual)
              and a["historical"]==compare.tallies(actual,"old_result"),"评分不一致")
    for x in a["pairs"]:
        require(x==compare.paired(x['tag'],x['case'],x['seed'],x['budget']),"变更复验")
    for k,stats in a["stats"].items():
        require(compare.pair_stats([x for x in a['pairs'] if k in (x['tag'],x['variant'])])==stats,k)
    require(hours.verify()==read(ROOT/"evidence/hours.json"),"60/300s")
    publish8.verify()
    print("PASS 同条件对照、复用、T03 和 T04",flush=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--quick",action="store_true",help="复核摘要、测试矩阵与穷举，省略大型排程回放")
    p.add_argument("--tests",action="store_true",help="另跑 V8 单元与入口测试")
    a=p.parse_args()
    manifest()
    evidence()
    if not a.quick:delivery()
    if a.tests:
        suite=unittest.defaultTestLoader.discover(str(ROOT))
        result=unittest.TextTestRunner().run(suite)
        require(result.wasSuccessful() and result.testsRun==read(ROOT/"evidence/regression.json")["passed"]
                and not result.skipped,"回归未通过")
    print("PASS V8 离线证据。未接生产，不能据此下发。")


if __name__=="__main__":
    main()
