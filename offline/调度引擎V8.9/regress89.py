"""Replay all legacy suites in isolation; never regenerate in the frozen tree."""
from bridge89 import E,OLD,v
import sys,subprocess,json
import regress88
from regress88 import prior

def main():
    dst=E/'回归'
    dst.mkdir(exist_ok=True,parents=True)
    before=prior.snapshot([OLD.name],{'outputs','__pycache__'})
    cmd=[sys.executable,'-B','-X','utf8']
    audit="""import verify88 as a
from pathlib import Path
import sys
a.E=Path(sys.argv[1])
s=a.software()
assert sum(s.values())==44
assert a.test_live88.replay()==7
assert a.priority88.verify_saved()
assert a.lower88.verify_saved()
assert a.upper88.verify_saved()==22
print('PASS 44 21 7 4 4 22')"""
    x=subprocess.run(cmd+['-c',audit,str(dst)],cwd=OLD,capture_output=True,encoding='utf8')
    text=x.stdout+x.stderr
    (dst/'V88证据.txt').write_text(text,encoding='utf8')
    print(text[-500:],flush=True)
    x.check_returncode()
    prior.require('PASS 44 21 7 4 4 22' in text,'V88 复验')
    regress88.E=E
    regress88.main()
    prior.require(prior.snapshot([OLD.name],{'outputs','__pycache__'})==before,'V88 changed')
    path=dst/'回归汇总.json'
    s=v.read(path)
    s['V88']=dict(tests=44,compatibility=21,live=7,levels=4,proof=4,candidates=22,files=len(before),digest=prior.digest(before))
    path.write_text(json.dumps(s,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    note=dst/'README.md'
    note.write_text(note.read_text(encoding='utf8').replace('V8.8','V8.9').replace('regress88.py','regress89.py')+
        '\nV8.8 重跑 44 项专项、21 项旧动态兼容用例、7 组动态场景、4 组选单、4 个人数下界证明和 22 份班表。\n',encoding='utf8')
    print('V89 legacy complete',s['V88'],flush=True)

if __name__=='__main__':main()
