"""Re-run every historical winner with the unchanged solver sources on the R4 business engine."""
from pathlib import Path
import sys,json,hashlib
import boot
HOME=boot.ROOT
LAB=HOME.parent/"baseline"/"调度算法对照"
sys.path.insert(0,str(LAB))
import bench as b
b.ROOT=LAB
assert Path(b.__file__).resolve()==LAB/"bench.py"

def main():
    target=HOME/"trials"/"reference"
    old=b.read(LAB/"evidence/report.json")
    env=b.prepare()
    if env!=old["environment"]:raise RuntimeError("不同环境，请先核对原对照计算环境")
    items=[(g['case'],m,g['seed'],g['budget']) for g in old["groups"] for m in g["winners"]]
    base={x['case']:x['input'] for x in old["evidence"]}
    for c,h in base.items():
        if b.digest(b.dataset(c))!=h:raise ValueError("输入变化 "+c)
    plan=dict(tasks=[list(t) for t in items],environment=env,source={f.name:hashlib.sha256(f.read_bytes()).hexdigest()
          for f in sorted((boot.V7/"planner").glob("*.py"))},runner=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          ref_sha=hashlib.sha256((LAB/"evidence/report.json").read_bytes()).hexdigest())
    path=target/"protocol.json"
    if path.exists() and b.read(path)!=plan:raise ValueError("版本不一致")
    b.save(path,plan)
    for c,m,s,sec in items:
        if (HOME/"PAUSE").exists():raise SystemExit("暂停")
        b.run_one(c,m,s,sec,base=target)
    print("DONE",len(items))

if __name__=="__main__":main()
