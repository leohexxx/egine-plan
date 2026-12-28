"""Run auditable per-case verification. A failed check prevents a successful report."""
import io,unittest,sys
from unittest.mock import patch
from fractions import Fraction
from bridge89 import E,HOME,v
import verify88,improve89,tighter89,bands89,refinebands89,compare89
from prices89 import FIELDS,PROFILES,compare,rank,eligible,SCOPES,rates


def original():
    with patch.object(verify88,'E',E):
        prior=verify88.legacy()
    assert prior['V88']['tests']==44 and prior['V88']['candidates']==22
    assert 'PASS 44 21 7 4 4 22' in (E/'回归/V88证据.txt').read_text(encoding='utf8')
    assert 'Ran 44 tests' in (E/'回归/V88测试.txt').read_text(encoding='utf8')
    return {k:prior[k] for k in ['legacy_modules','legacy_evidence','V86','V87','V88']}


def tests():
    log=io.StringIO()
    suite=unittest.defaultTestLoader.discover(str(HOME),pattern='test_*89.py')
    labels=[]
    class Record(unittest.TextTestResult):
        def addSuccess(self,t):
            labels.append(t.id())
            return super().addSuccess(t)
    result=unittest.TextTestRunner(stream=log,verbosity=2,resultclass=Record).run(suite)
    (E/'V89测试.txt').write_text(log.getvalue(),encoding='utf8')
    assert labels and result.wasSuccessful() and not result.skipped and result.testsRun==len(set(labels)),log.getvalue()[-2000:]
    return labels


def finance(rows):
    count=0
    for scope in SCOPES:
        assert compare(rows,None,scope)['status']=='unpriced'
        base=rows[0]['m']
        pool=[x for x in rows if eligible(x['m'],base,scope)]
        for profile in PROFILES.values():
            p=rates(profile)
            c=compare(rows,profile,scope)
            assert len(c['results'])==len(pool)
            for r,q in zip(sorted(pool,key=lambda x:rank(x,p)),c['results']):
                m=r['m']
                # Independent rational arithmetic in yuan from raw hours.
                target=(m['people']*profile['person']+m['loans']*profile['loan']+
                        Fraction(m['overtime'],60)*profile['overtime']+Fraction(m['travel'],60)*profile['travel']+
                        Fraction(m['loanWork'],60)*profile['loan_hour'])
                assert q['id']==r['id'] and q['cost']==target*6000 and sum(q['fees'].values())==q['cost']
                assert q['delta']==c['reference_cost']-q['cost']
            for field in FIELDS:
                for a in c['breaks'][field]:
                    for amount in (a['min_fen'],a['max_fen']):
                        prices={**p,field:amount}
                        best=min(pool,key=lambda x:rank(x,prices))
                        assert best['id']==a['id']
                        count+=1
    return count


def stages():
    out={'legacy':original(),'tests':tests()}
    print('software',len(out['tests']),flush=True)
    for name,mod,n in [('bounds',tighter89,6),('improve',improve89,8),('bands',bands89,36),('refine',refinebands89,16)]:
        out[name]=mod.verify_saved()
        print(name,out[name],flush=True)
        assert out[name]==n
    return out


def main():
    if not __debug__:raise RuntimeError('复核必须开启断言')
    out=stages()
    import locked89
    out['locked']=locked89.verify_saved()
    assert out['locked']==2
    out.update(catalog={},endpoints={})
    for n in (500,1000):
        a=compare89.build(n)
        out['catalog'][str(n)]=a['checked']
        out['endpoints'][str(n)]=finance(a['rows'])
        if '--build' in sys.argv:v.save(compare89.path(n),a)
        assert v.stamp(v.read(compare89.path(n)))==v.stamp(a)
        compare89.show(a)
    v.save(E/'本轮复验.json',out)
    print('V89 PASS',out['catalog'],out['endpoints'])


if __name__=='__main__':main()
