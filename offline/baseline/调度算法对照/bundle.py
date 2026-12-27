"""Build an isolated, independently replayable copy including an unmodified V7 snapshot."""
from verify import check_sources,ROOT,V7,OUT,read,must
from zipfile import ZipFile,ZIP_DEFLATED
from pathlib import Path
from hashlib import sha256
import tempfile,sys,subprocess
from report import digest_results
NAME="V7算法对照-验收包"


def generate(target):
    vfiles=list(check_sources(read(OUT/"protocol.json")))+["results/manifest.sha256"]
    labfiles=sorted(p for p in ROOT.iterdir() if p.is_file() and p.name!="展示模板预览.html"
                    and p.suffix in {".txt",".md",".json",".py",".cmd",".html",".csv"})
    labfiles+=sorted(p for p in OUT.rglob("*") if p.is_file() and p.suffix in (".gz",".json"))
    tables=sorted((ROOT/"排班明细").glob("*/*.csv"))
    must(len(tables)==read(OUT/"report.json")["verified"],"排班明细与验证数不符")
    labfiles+=tables+sorted((ROOT/'comparison'/V7.name/'planner').glob("*.py"))
    must(len(list(OUT.glob("*/[0-9]*-*.json.gz")))==306,"正式证据不齐")
    must(len(list(OUT.glob("oracle/*")))==11,"复验资料不齐")
    manifest=[]
    with ZipFile(target,'x',compression=ZIP_DEFLATED,compresslevel=6) as archive:
        for p in [V7/q for q in vfiles]+labfiles:
            entry=V7.name+"/"+p.relative_to(V7).as_posix() if p.is_relative_to(V7) else p.relative_to(ROOT.parent).as_posix()
            blob=p.read_bytes()
            archive.writestr(NAME+'/'+entry,blob)
            manifest.append(sha256(blob).hexdigest()+'  '+entry)
        archive.writestr(NAME+'/交付清单.sha256','\n'.join(manifest)+'\n')
    print('新增压缩包',target.name,len(manifest),target.stat().st_size,flush=True)


def check(target):
    with tempfile.TemporaryDirectory(prefix="V7-audit-") as folder:
        top=Path(folder)/NAME
        with ZipFile(target) as a:
            must(a.testzip() is None,"zip error")
            must(len(set(a.namelist()))==len(a.namelist()),"重复文件")
            for item in a.namelist():
                must((Path(folder)/item).resolve().is_relative_to(top.resolve()),"路径越界")
            a.extractall(folder)
        for line in (top/"交付清单.sha256").read_text(encoding="utf-8").splitlines():
            sig,name=line.split("  ",1)
            must(sha256((top/name).read_bytes()).hexdigest()==sig,"校验值错误 "+name)
        print("ZIP 逐文件核验通过",flush=True)
        path=top/ROOT.name
        before={k:sha256((path/k).read_bytes()).hexdigest() for k in ("算法对照报告.html","算法选型结论.md",
               "逐次实测.csv","方法汇总.csv","evidence/report.json")}
        before.update({p.relative_to(path).as_posix():sha256(p.read_bytes()).hexdigest() for p in (path/"排班明细").glob("*/*.csv")})
        for name in ("版本复核.csv","对照版本指纹.json"):
            before[name]=sha256((path/name).read_bytes()).hexdigest()
        for mod in ("qa.py","verify.py","timelines.py","report.py","compare_revision.py"):
            res=subprocess.run([sys.executable,"-B","-X","utf8",mod],cwd=path,
                capture_output=True,encoding="utf-8",errors="replace")
            if res.returncode:
                print(res.stdout[-1500:],res.stderr[-2500:])
                raise RuntimeError(mod)
            print(mod,"复验通过",flush=True)
        for k,v in before.items():
            must(sha256((path/k).read_bytes()).hexdigest()==v,"回放差异 "+k)
        print("回放、报告及两张表与交付文件逐字节一致",flush=True)
    print(sha256(target.read_bytes()).hexdigest(),target)


if __name__=="__main__":
    target=ROOT.parent/(NAME+".zip")
    if "--check" not in sys.argv:generate(target)
    check(target)
