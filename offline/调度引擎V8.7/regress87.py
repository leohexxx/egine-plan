"""Re-execute the previous suites with isolated evidence. No old files are updated."""
import sys,re,subprocess,json,hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'调度引擎V8.6'
sys.path.insert(0,str(OLD))
import regress86 as prior
OUT=HERE/'evidence/回归'
def main():
    OUT.mkdir(exist_ok=True,parents=True)
    prior.OUT=OUT
    before=prior.snapshot([OLD.name],{'outputs','__pycache__'})
    for name,args in [('V86测试',['-m','unittest','discover','-v']),('V86年修',['-c',
        'import gantt86; print(list(gantt86.collect()))'])]:
        log=subprocess.run([sys.executable,'-X','utf8','-B',*args],cwd=OLD,capture_output=True,encoding='utf-8')
        text=log.stdout+log.stderr
        (OUT/(name+'.txt')).write_text(text,encoding='utf8',newline='\n')
        print(name,text[-130:],flush=True)
        log.check_returncode()
        if name=='V86测试':
            prior.require('Ran 78 tests' in text and text.strip().endswith('OK'),'V8.6 用例')
    prior.main()
    prior.require(prior.snapshot([OLD.name],{'outputs','__pycache__'})==before,'V86改变')
    summary=OUT/'回归汇总.json'
    x=json.loads(summary.read_text(encoding='utf-8'))
    x.update(V86=dict(files=len(before),tests=78,annual=4,digest=prior.digest(before)))
    summary.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    note=OUT/'README.md'
    text=note.read_text(encoding='utf-8').replace('V8.6','V8.7').replace('regress86.py','regress87.py')
    note.write_text(text+'\n另在冻结的 V8.6 上重新运行 78 项测试及四组年修样例复验，见 V86测试.txt、V86年修.txt。\n',encoding='utf-8',newline='\n')
    print('Regression complete',len(before),flush=True)

if __name__=='__main__':main()
