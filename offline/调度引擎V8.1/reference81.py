"""Re-run all (including tied) winners of the original experiment on the same R4 engine."""
import v81base
from v81base import HOME,V8
import sys,hashlib
from pathlib import Path
LAB=V8.parent/'baseline/调度算法对照'
sys.path.insert(0,str(LAB))
import bench
bench.ROOT=LAB
if Path(bench.__file__).resolve()!=LAB/"bench.py":raise RuntimeError("请在独立进程执行")
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    env=bench.prepare()
    before=bench.read(V8/'trials/reference/protocol.json')
    if before["environment"]!=env:raise RuntimeError("机器环境变化")
    if any(sha(bench.V7/'planner'/k)!=v for k,v in before['source'].items()):
        raise RuntimeError("业务模块变化")
    expected=bench.read(V8/'trials/protocol.json')['inputs']
    if any(bench.digest(bench.dataset(c))!=expected[c] for c in bench.CASES):
        raise RuntimeError("数据变化")
    spec=dict(before,runner=sha(Path(__file__)))
    folder=HOME/'runs/reference'
    p=folder/'protocol.json'
    if p.exists() and bench.read(p)!=spec:raise RuntimeError("参照试验不一致")
    bench.save(p,spec)
    for c,m,s,t in spec['tasks']:
        if (HOME/'PAUSE').exists():raise SystemExit("暂停")
        bench.run_one(c,m,s,t,base=folder)
    print("REFERENCE COMPLETED",len(spec['tasks']))


if __name__=='__main__':main()
