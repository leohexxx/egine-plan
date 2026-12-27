"""Verify delivery from a clean checkout without rerunning the long timed contest."""
from __future__ import annotations
import argparse,sys,subprocess,unittest,hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import v81base
from v81base import V8,HOME
from contest import E,read,require,sha
import audit81,analyse81,report81

INDEX=HOME/'交付清单.sha256'


def inventory():
    for p in sorted(HOME.rglob('*')):
        r=p.relative_to(HOME)
        if not p.is_file() or p==INDEX:continue
        if set(r.parts)&{'outputs','.venv','__pycache__','.pytest_cache'} or p.suffix=='.pyc':continue
        if p.name in ('PAUSE','Thumbs.db','.DS_Store') or p.name.startswith('~$'):continue
        yield p,r.as_posix()


def seal():
    INDEX.write_bytes(''.join(sha(p)+'  '+r+'\n' for p,r in inventory()).encode('utf8'))


def manifest():
    found=set()
    for line in INDEX.read_text('utf8').splitlines():
        h,rel=line.split('  ',1)
        f=(HOME/rel).resolve()
        require(f.is_relative_to(HOME) and rel not in found and sha(f)==h,('文件摘要错误',rel))
        found.add(rel)
    require({r for p,r in inventory() if p.suffix=='.py' or r.startswith('runs/')}<=found,'未登记的源文件或试验')
    print('PASS V8.1 文件校验',len(found),flush=True)


def tests():
    suite=unittest.defaultTestLoader.discover(str(HOME))
    out=unittest.TextTestRunner(verbosity=1).run(suite)
    require(out.wasSuccessful() and out.testsRun==30 and not out.skipped,'V8.1 regression')


def run():
    ap=argparse.ArgumentParser()
    ap.add_argument('--quick',action='store_true',help='校验两代文件、失分证据及对照报告，不重复回放全部班表')
    ap.add_argument('--tests',action='store_true',help='复跑 V8.1 新增测试')
    a=ap.parse_args()
    manifest()
    cmd=[sys.executable,'-B','-X','utf8']
    subprocess.run([*cmd,'verify.py','--quick'],cwd=V8,check=True)
    subprocess.run([*cmd,'diagnose_losses.py'],cwd=HOME,check=True)
    raw=read(E/'metrics.json')
    require(report81.PAGE.read_bytes()==report81.page(raw).encode('utf8'),'report')
    if not a.quick:
        require(audit81.main()==read(E/'audit.json'),'business checks')
        require(analyse81.summarize()==raw,'metrics')
        report81.check(raw)
        with TemporaryDirectory() as td:
            analyse81.E=Path(td)
            analyse81.export(raw)
            for p in Path(td).glob('*.csv'):
                require(p.read_bytes()==(E/p.name).read_bytes(),p.name)
    if a.tests:tests()
    print('PASS V8.1 离线验收。未连接生产环境。')


if __name__=='__main__':run()
