"""I4 only. Replay both proofs on the identical V8.9 operation timeline."""
import csv
import sys
from bridge89 import E, e, v, lower88
import improve89
import tighter89

DIR = E / '锁时'
COLUMNS = ['委托单数', '锁定工序方案', 'V8.8方法下界', 'V8.9方法下界', '有效下界',
           '可行人数', '最多还能减少人数', '借调上限', '实际借调']


def audit_case(n, saved=None):
    case, ref, start = improve89.source_for(n)
    proposal = v.read(improve89.FOLDER / f'{n}.json.gz')
    origin = e.audit(case, ref['rows'], ref['briefings'], fixed=True)[0]
    v.require(proposal['source'] == v.stamp(case)
              and proposal['anchor'] == v.stamp([ref['rows'], ref['briefings']])
              and proposal['initial'] == v.stamp([start['rows'], start['briefings']])
              and proposal['deadlines'] == origin['resume'] and proposal['cap'] == origin['loans'],
              '输入、压减起点、复机上限或借调条件发生变化')
    i4, = [s for s in proposal['options'] if s['id'] == 'I4']
    improve89.validate(case, ref, origin, i4)
    limits = origin['resume']
    old = lower88.frozen(lower88.profile(case, limits), i4)
    witness = None if saved is None else saved['proof']['witness']
    proof = tighter89.fixed(case, i4, limits, seconds=15, witness=witness)
    lower = max(proof['lower'], old['lower'])
    upper = i4['m']['people']
    v.require(0 < lower <= upper == proof['upper'], '固定时刻人数界限异常')
    result = dict(n=n, option='I4', lower=lower, upper=upper, gap=upper-lower,
                  cap=origin['loans'], loans=i4['m']['loans'], deadlines=limits,
                  old=old, proof=proof, anchor=proposal['anchor'])
    if saved is not None:
        v.require(result == saved, f'{n} 单 I4 锁时证据重放不一致')
    return result


def review(*, write=False):
    rows = [COLUMNS]
    if write:
        DIR.mkdir(parents=True, exist_ok=True)
    for n in (500, 1000):
        path = DIR / f'{n}-I4.json'
        if write:
            v.save(path, audit_case(n))
        z = audit_case(n, v.read(path))
        row = [n, 'I4', z['old']['lower'], z['proof']['lower'], z['lower'],
               z['upper'], z['gap'], z['cap'], z['loans']]
        if write:
            print(row, flush=True)
        rows.append(list(map(str, row)))
    table = DIR / 'I4锁定工序时刻.csv'
    if write:
        with table.open('w', encoding='utf-8-sig', newline='') as f:
            csv.writer(f, lineterminator='\n').writerows(rows)
    with table.open(encoding='utf-8-sig', newline='') as f:
        v.require(list(csv.reader(f)) == rows, '锁时下界汇总与证书不一致')
    return len(rows)-1


def verify_saved():
    return review()


if __name__ == '__main__':
    print('I4 锁时证据重放通过', review(write='--verify' not in sys.argv))
