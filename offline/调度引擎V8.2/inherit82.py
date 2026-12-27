"""Re-execute the frozen contracts in disposable copies. Never edit old evidence."""
from pathlib import Path
import csv,io,json,os,sys,shutil,tempfile,subprocess,hashlib,time
import base82
from base82 import HOME,V81,V8,V7
from collections import Counter


def run_all(out,core=2):
    out.mkdir(parents=True,exist_ok=True)
    def originals():
        return {str(p.relative_to(HOME.parent)):hashlib.sha256(p.read_bytes()).hexdigest()
                for d in [V7,V8,V81,HOME.parent/'baseline'] for p in sorted(d.rglob('*'))
                if p.is_file() and not set(p.parts)&{'.venv','__pycache__','outputs','.pytest_cache'}}
    orig=originals()
    start=time.monotonic()
    def execute(cwd,*args):
        r=subprocess.run([sys.executable,'-B','-X','utf8',*map(str,args)],cwd=cwd,
           stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf8',errors='replace',
           env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1'))
        print(r.stdout[-2000:],flush=True)
        r.check_returncode()
    with tempfile.TemporaryDirectory(prefix='eff82-') as tmp:
        root=Path(tmp)
        for d in [V7,V8,V81,HOME.parent/'baseline']:
            shutil.copytree(d,root/d.name,ignore=shutil.ignore_patterns('outputs','__pycache__','.venv','.pytest_cache'))
        x=root/V8.name
        for obj,argv in [(x,['verify.py']),(root/V81.name,['verify81.py','--tests']),
                         (x,['audit/run_audit.py','--cpu',core]),(x,['regress.py','--cpu',core])]:
            print(obj.name,argv,flush=True)
            execute(obj,*argv)
        e=json.loads((x/'audit/evidence.json').read_bytes())
        v=json.loads((x/'evidence/regression.json').read_bytes())
        table=list(csv.reader((x/'evidence/业务约束逐条验收.csv').read_text('utf-8-sig').splitlines()))
        sealed=list(csv.reader((V8/'evidence/业务约束逐条验收.csv').read_text('utf-8-sig').splitlines()))
        if len(table)!=117 or table!=sealed or orig!=originals():raise ValueError("matrix or source drift")
        if len(e['rules'])!=116 or e['stats']['tests']!=565 or v['passed']!=69:raise ValueError("missing tests")
        for row,rule in zip(table[1:],e['rules']):
            if not (rule['primary'] in e['tests'] and rule['status']=='passed' and row[0]==rule['id'] and row[3]=='通过'):
                raise ValueError(row[:3])
        with (out/'原116项复验.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f)
            w.writerow(table[0]+['V8.2 复验结论','验收边界'])
            for row in table[1:]:
                w.writerow(row+['继承测试通过','保留原覆盖范围，仅合成验收，未接现场'])
        report=dict(v7=e['stats'],v8=v['passed'],v81=30,originals_unchanged=True,coverage=dict(Counter(row[2] for row in table[1:])),
           source_files=len(orig),source_sha=hashlib.sha256(json.dumps(orig,sort_keys=True).encode()).hexdigest(),
           seconds=round(time.monotonic()-start,2),rules=[dict(id=r['id'],primary=r['primary'],result=r['status']) for r in e['rules']],
           v8_tests=sorted(v['tests']),v7_tests=sorted(e['tests']))
        (out/'原回归明细.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        print('PASS 116',report['coverage'],round(report['seconds']))
    return report


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--core',type=int,default=2)
    a=p.parse_args()
    if a.out.exists() or any(a.out.resolve().is_relative_to(d) for d in (V7,V8,V81)):p.error("请用新的结果目录")
    run_all(a.out,a.core)
