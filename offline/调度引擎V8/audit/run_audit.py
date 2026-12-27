"""Rebuild only the inherited V7 evidence, from a clean temporary copy."""
import argparse
from collections import Counter
import csv
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "调度引擎V7"


def require(value, message):
    if not value:
        raise RuntimeError(message)


def configure(cpu):
    for k in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS","BLIS_NUM_THREADS"):
        os.environ[k] = "1"
    if cpu is None:
        return
    if os.name == "nt":
        handle = ctypes.c_void_p(-1)
        system = ctypes.WinDLL("kernel32", use_last_error=True)
        if not system.SetProcessAffinityMask(handle, ctypes.c_size_t(1 << cpu)):
            raise ctypes.WinError(ctypes.get_last_error())
        a,b = ctypes.c_size_t(),ctypes.c_size_t()
        require(system.GetProcessAffinityMask(handle, ctypes.byref(a), ctypes.byref(b)) and a.value == 1<<cpu,
                "CPU affinity failed")
    else:
        os.sched_setaffinity(0, {cpu})


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inventory(root):
    return {p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and not
            set(p.relative_to(root).parts).intersection({"__pycache__",".git",".pytest_cache","outputs","node_modules"})}


def run_command(cwd, *args):
    cmd = [sys.executable, "-B", "-X", "utf8", *map(str,args)]
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"))


def check_manifest(root):
    entries = (root/"results/manifest.sha256").read_text("utf8").splitlines()
    for entry in entries:
        digest,name = entry.split("  ",1)
        path = (root/name).resolve()
        require(path.is_relative_to(root.resolve()) and path.is_file(), "Bad manifest entry")
        require(sha256(path.read_bytes()).hexdigest()==digest, "Manifest mismatch " + name)
    return len(entries)


def run(cpu):
    configure(cpu)
    require(SOURCE.is_dir() and (SOURCE/"tools/full_review.py").is_file(),"需要相邻目录中的第四轮 V7")
    before=inventory(SOURCE)
    print("V7 inventory",len(before), "CPU",cpu, flush=True)
    with TemporaryDirectory(prefix="maintenance-replay-") as sandbox:
        base=Path(sandbox)/"isolated"
        start=perf_counter()
        replay=run_command(SOURCE,"-m","tools.full_review","--replay-only","--out",base)
        elapsed=round(perf_counter()-start,2)
        if replay.returncode:
            log = (base/"run.log").read_text("utf8") if (base/"run.log").exists() else ""
            raise RuntimeError("隔离验收未通过\n"+log[-3500:]+replay.stderr[-1200:])
        review=read(base/"review.json")
        copy=base/"v7"
        summary=read(copy/"results/acceptance.json")
        require(review["source_still_equal"] and summary["status"]=="passed","执行期间输入变更或验收未通过")
        print("V7 acceptance",summary["tests"],summary["coverage"],elapsed,flush=True)
        checked=check_manifest(copy)
        with (copy/"results/逐项核查.csv").open(encoding="utf-8-sig",newline="") as f:
            matrix=list(csv.DictReader(f))
        require(len(matrix)==116 and all(r["用例结果"]=="通过" for r in matrix),"116 条业务核对不完整")
        log=(copy/"results/tests.txt").read_text("utf8")
        methods=re.findall(r"^(test_\w+) \(([^)]+)\).*ok$",log,re.M)
        require(len(methods)==summary["tests"]==len(dict(methods)), "回归用例缺失、重名或未成功")
        require(all(r["代表性测试"] in dict(methods) for r in matrix),"代表用例未成功")
        require(dict(Counter(r["覆盖范围"] for r in matrix))==summary["coverage"],"覆盖统计不一致")
        extra=run_command(copy,HERE/"verify_rules.py",copy,base/"extra.json")
        if extra.returncode:
            raise RuntimeError("补充断言未通过\n"+extra.stdout[-1500:]+extra.stderr[-2500:])
        detail=read(base/"extra.json")
        require(before==inventory(SOURCE),"V7 原目录发生变化")
        stamp=sha256(json.dumps(before,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        stats=dict(scope="V7 第四轮继承复验，仅合成数据",status="passed",source_files=len(before),
                   source_sha256=stamp,source_unchanged=True,manifest_entries=checked,
                   full_review="--replay-only",acceptance_exit_code=0,wall_seconds=elapsed,cpu=cpu,
                   versions={k:summary[k] for k in ("python","scipy","numpy","openpyxl")},
                   tests=summary["tests"],coverage=summary["coverage"],representatives=len(
                       {r["代表性测试"] for r in matrix}),oracle=summary["oracle"],
                   benchmark_rows=summary["benchmark"]["verified"],demos=len(summary["demos"]),
                   explicit_long_retiming=False,generated=summary["time"])
        from publish import publish
        publish(HERE,copy,matrix,dict(methods),stats,detail)
        print("Inherited V7 only",stats["tests"],len(matrix),stats["status"],flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cpu",type=int,help="可选，只在给定逻辑 CPU 上运行")
    run(cli.parse_args().cpu)
