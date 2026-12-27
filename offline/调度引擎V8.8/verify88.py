"""Run independent audits from archived source inputs; failures stop publication."""
import io,unittest,sys,csv
from types import SimpleNamespace
from unittest.mock import patch
from collections import Counter
from bridge88 import E,HOME,OLD,v
import verify87,test_live87,live88,priority88,upper88,lower88,gap88,test_live88

def legacy():
    with patch.object(verify87,'E',E):
        prior=verify87.original()
    assert prior['V87']['tests']==59 and prior['V87']['proof']==7 and prior['V87']['history']==18
    assert prior['V87']['files']==114 and prior['unchanged']
    assert 'Ran 59 tests' in (E/'回归/V87测试.txt').read_text(encoding='utf8')
    assert 'PASS 7 18' in (E/'回归/V87证据.txt').read_text(encoding='utf8')
    return prior

def software():
    tests=unittest.defaultTestLoader.discover(str(HOME),pattern='test_*88.py')
    log=io.StringIO()
    class Record(unittest.TextTestResult):
        def __init__(self,*args):
            super().__init__(*args)
            self.passed=[]
        def addSuccess(self,t):
            self.passed.append(t.id())
            return super().addSuccess(t)
    def execute(tests,name):
        run=unittest.TextTestRunner(stream=log,verbosity=2,resultclass=Record).run(tests)
        (E/name).write_text(log.getvalue(),encoding='utf8')
        if not run.wasSuccessful() or run.testsRun!=len(set(run.passed)) or run.skipped:
            raise RuntimeError(log.getvalue()[-1700:])
        return run.passed
    passed=execute(tests,'V88测试.txt')
    log=io.StringIO()
    substitute=SimpleNamespace(**dict(vars(test_live87.live),run=live88.run))
    with patch.object(test_live87,'live',substitute):
        old=execute(unittest.defaultTestLoader.loadTestsFromTestCase(test_live87.Live),'V87经V88动态入口.txt')
    assert len(old)==21
    rows=[]
    areas={'test_gap88':'区间与接口','test_lower88':'人数下界','test_upper88':'派工压减',
           'test_live88':'多人在施','test_priority88':'分层选单'}
    for label in passed:rows.append([areas[label.split('.')[0]],label,'通过'])
    assert {r[0] for r in rows}==set(areas.values())
    gap88.table(E/'V8.8专项验收.csv',['专题','实跑用例','结论'],rows)
    return dict(Counter(x[0] for x in rows))

def main():
    if not __debug__:raise RuntimeError('复核禁止关闭断言')
    prior=legacy()
    s=software()
    print(s,sum(s.values()),'compatibility 21',flush=True)
    assert test_live88.replay()==7
    assert priority88.verify_saved()
    print('PASS 7 dynamic and 4 priority',flush=True)
    assert lower88.verify_saved()
    print('PASS lower certificates 4',flush=True)
    assert upper88.verify_saved()==22
    print('PASS audited schedules 22',flush=True)
    for z in gap88.export():
        print(z['n'],[(b['lower'],b['upper']) for b in z['ranges']],flush=True)
    v.save(E/'本轮复验.json',dict(tests=s,total=sum(s.values()),dynamic=7,compatibility=21,levels=4,lower=4,upper=22,
           historical=prior['legacy_modules'],frozen87=prior['V87'],frozen86=prior['V86'],frozen85=len(prior['V85']['tests']),
           original=prior['legacy_evidence']))
    print('PASS V8.8')

if __name__=='__main__':main()
