"""Run all V8.7 tests, recompute saved witnesses and reconcile old row-level results."""
import sys,subprocess,unittest,io,re
from collections import Counter
from build87 import *
import exact87,replay87

def read(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))


def suite():
    log=io.StringIO()
    tests=unittest.defaultTestLoader.discover(str(HOME),pattern='test_*87.py')
    def flatten(group):
        for t in group:
            if isinstance(t,unittest.TestSuite):yield from flatten(t)
            else:yield t
    labels=[x.id() for x in flatten(tests)]
    result=unittest.TextTestRunner(stream=log,verbosity=2).run(tests)
    (E/'专项实跑.txt').write_text(log.getvalue(),encoding='utf8')
    if not result.wasSuccessful() or result.skipped or not labels or result.testsRun!=len(set(labels)):
        raise AssertionError(log.getvalue()[-2300:])
    scopes={'live87':'施工中调度','memory87':'历史记忆','exact87':'选单与人数界','pipeline87':'跨阶段联测','Windows':'停机调整','Links':'搭接分层','Curves':'用工曲线'}
    rows=[[next(title for key,title in scopes.items() if key in name),name,'通过'] for name in labels]
    write(E/'V8.7专项验收.csv',['模块','测试名','结果'],rows)
    return dict(Counter(r[0] for r in rows))


def original():
    report=v.read(E/'回归/回归汇总.json')
    assert report['unchanged'] and report['V86']['tests']==78 and report['V86']['annual']==4
    assert len(report['V85']['tests'])==30 and report['V85']['records']==154
    folder=E/'回归/regression'
    log=v.read(folder/'继承回归明细.json')
    assert report['legacy_modules']==log['counts'] and sum(log['counts'].values())==801
    ix=log['V7']['tests']
    assert len(ix)==565 and all(t['regression']=='passed' for t in ix.values())
    checks=read(folder/'原116项逐条复验.csv')
    assert len(checks)==len(set(x['题号'] for x in checks))==116
    for x in checks:
        assert x['用例结果']=='通过'
        t=ix[x['代表测试']]
        assert t['file']==x['代表测试文件'] and t['rerun']
        assert all(ix[k]['rerun'] for k in x['补充断言所在测试'].split(' / ') if k)
    for n,count,field in [('原18项专项复验',18,'结论'),('原39项联合专项复验',39,'结果'),('原借调专题128条复核',128,None)]:
        rows=read(folder/(n+'.csv'))
        assert len(rows)==count and (not field or all(r[field]=='通过' for r in rows))
    return report


def main():
    if not __debug__:raise RuntimeError('验收必须启用断言')
    prior=original()
    summary=suite()
    print(summary,sum(summary.values()),flush=True)
    assert exact87.verify_saved()
    history=replay87.replay()
    assert len(history)==18
    for path in sorted((E/'动态').glob('*.json')):
        import live87
        z=v.read(path)
        trial=live87.run(z['case'],z['request'])
        for k in ['status','extension','finish_delta','assignment','release','daily_changes','rows']:
            assert trial.get(k)==z['result'].get(k),(path.name,k)
    rule_story()
    export()
    v.save(E/'本轮复验.json',dict(legacy=prior['legacy_modules'],tests=summary,total=sum(summary.values()),
           proof=7,history=len(history),original=116,dynamic=len(list((E/'动态').glob('*.json'))),
           V86=prior['V86'],V85=len(prior['V85']['tests']),original_pass=True))
    print('PASS')
if __name__=='__main__':main()
