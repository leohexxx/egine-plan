"""Legacy regression to a new output tree. Revalidate archived witnesses read-only."""
from bridge88 import E,OLD,HOME,v
import sys,subprocess,json
import regress87
from regress87 import prior

def main():
    dst=E/'回归'
    dst.mkdir(exist_ok=True,parents=True)
    before=prior.snapshot([OLD.name],{'outputs','__pycache__'})
    cmd=[sys.executable,'-B','-X','utf8','-c',
         'import verify87 as a; a.original(); assert a.exact87.verify_saved(); assert len(a.replay87.replay())==18; print("PASS 7 18")']
    for name,args in [('V87测试',[*cmd[:4],'-m','unittest','discover','-v']),('V87证据',cmd)]:
        x=subprocess.run(args,cwd=OLD,capture_output=True,encoding='utf8')
        log=x.stdout+x.stderr
        (dst/(name+'.txt')).write_text(log,encoding='utf8',newline='\n')
        print(name,log[-240:],flush=True)
        x.check_returncode()
        prior.require(('Ran 59 tests' in log and log.strip().endswith('OK')) if name=='V87测试' else 'PASS 7 18' in log,name)
    regress87.OUT=dst
    regress87.main()
    prior.require(prior.snapshot([OLD.name],{'outputs','__pycache__'})==before,'V87 changed')
    path=dst/'回归汇总.json'
    s=v.read(path)
    s['V87']=dict(tests=59,proof=7,history=18,files=len(before),digest=prior.digest(before))
    path.write_text(json.dumps(s,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    p=dst/'README.md'
    p.write_text(p.read_text(encoding='utf8').replace('V8.7','V8.8').replace('regress87.py','regress88.py')+'\nV8.7 实跑 59 项，重验 7 份证明及 18 份记忆班表。\n',encoding='utf8')
    print('V8.8 frozen regression complete',s['V87'],flush=True)

if __name__=='__main__': main()
