"""V8.4 scale baseline: launch archived stress84.py functions, same solver and inputs."""
from pathlib import Path
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import csv
import gzip
import json
import os
import subprocess
import sys

HOME = Path(__file__).resolve().parent
OLD = HOME.parent / '调度引擎V8.4'
OUT = HOME / 'evidence/baseline'
ARCHIVE = OLD / 'evidence/regression/压力'
TASKS = ((500, 'unit', 0), (500, 'company', 2), (1000, 'unit', 4), (1000, 'company', 6))
sys.path.insert(0, str(OLD))
import stress84

stress84.OUT = OUT
stress84.TMP = OUT


def run(task):
    n, scope, cpu = task
    name = f'{n}-{scope}'
    cmd = [sys.executable, '-B', '-X', 'utf8', str(HOME / 'baseline85.py'), '--worker',
           str(n), scope, str(cpu)]
    env = dict(os.environ, PYTHONHASHSEED='0', PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
               OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1',
               TMP=str(OUT), TEMP=str(OUT), TMPDIR=str(OUT))
    with (OUT / (name + '.txt')).open('w', encoding='utf8') as f:
        subprocess.run(cmd, env=env, cwd=HOME, stdout=f, stderr=subprocess.STDOUT, check=True)
    print('Finished', name, flush=True)


def run_worker(n, scope, cpu):
    if scope == 'unit-repair':
        stress84.repair(n=n, cpu=cpu, limit=300)
    else:
        stress84.evaluate(n, scope, 300, cpu)


def launch():
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(run, TASKS))
    run((1000, 'unit-repair', 4))
    compare()


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def audit_case(root, name):
    """Recompute operational indicators from the witness, never from the solver cost."""
    from collections import Counter, defaultdict
    import views84
    meta = load(root / (name + '.json'))
    n = meta['case']
    source = stress84.DATA / f'{n}.input.json.gz'
    d = load(source)
    check(sha256(source.read_bytes()).hexdigest() == meta['sha256'] and
          views84.adaptive.fingerprint(d) == meta['input'], '输入版本不符 '+name)
    check(meta['budget'] == 300 and meta.get('seed', 113) == 113, '预算或种子不符 '+name)
    fresh = root == OUT
    if fresh:
        check(meta['cpu']=={f'{n}-{s}':c for n,s,c in (*TASKS,(1000,'unit-repair',4))}[name], '逻辑核不符')
    r = {k:meta.get(k) for k in ('case','scope','status','cpu','elapsed','budget','first',
                                   'seed','input','sha256','engine','witness_sha256')}
    r.update(name=name, source='本次重跑' if fresh else '原归档',
             procedure='独立保护试排' if name.endswith('-repair') else '主试验')
    path = root / (name + '.json.gz')
    if meta['status'] == 'unknown':
        check(not path.exists() and not meta['verified'] and 'count' not in meta, '不完整结果混入指标')
        r.update(note='未找到，不足以证明无解')
        return r
    check(meta['status']=='feasible' and meta['verified'] and
          sha256(path.read_bytes()).hexdigest()==meta['witness_sha256'], '班表校验失败 '+name)
    w = load(path)
    result = views84.check_joint(d,w,meta['scope'])
    timeline = result['timeline']['events']
    orders = {o['id']:o['company'] for p in d['plans'] for o in p['orders']}
    worker = {x['id']:x['company'] for x in d['workers']}
    locked = lambda es: Counter((v['worker'],v['order'],v['begin'],v['finish']) for v in es if v.get('locked'))
    check(locked(d['events']) == locked(timeline) and len(d['events']) == sum(locked(timeline).values()),
          '锁定日修不符 '+name)
    jobs = [e for e in timeline if e['kind']=='work' and not e.get('locked')]
    times = lambda v: (v['begin'],v['finish'])
    placements = Counter((x['order'],x['step'],t,i,*times(x)) for x in w['rows']
                         for t,crew in x['crew'].items() for i in crew)
    check(placements == Counter((e['order'],e['step'],e['trade'],e['worker'],*times(e)) for e in jobs),
          '班表与个人施工时间轴不一致 '+name)
    staff = {e['worker'] for e in jobs}
    borrow = [e for e in jobs if orders[e['order']] != worker[e['worker']]]
    loan = {e['worker'] for e in borrow}
    def peak(es):
        return max([len({e['worker'] for e in es if e['begin']<=t<e['finish']})
                    for t in {e['begin'] for e in es}] or [0])
    def minutes(es):
        return sum(e['finish']-e['begin'] for e in es)
    by_worker = defaultdict(list)
    for e in timeline:
        by_worker[e['worker']].append(times(e))
    for i,events in by_worker.items():
        events.sort()
        check(all(a[1] <= b[0] for a,b in zip(events,events[1:])), '重复占用 '+i)
    resume = result['resume']
    stop = sum(resume[p['plan']]-p['begin'] for p in d['plans'])
    travel = minutes(e for e in timeline if e['kind']=='transfer')
    ot = sum(e['overtime_minutes'] for e in timeline)
    daily = sum(e['overtime_minutes'] for e in timeline if e.get('locked') and e['kind']=='work')
    expected = sum(s['minutes'] * sum(s['crew'].values()) for p in d['plans']
                   for o in p['orders'] for s in o['steps'])
    check(len(orders) == n == meta['count'] and stop == meta['finish'] and resume == meta['resume'] and
          travel == meta['transfer'] and ot == meta['overtime'] and meta['people']==len(staff) and
          minutes(jobs)==expected and (meta['scope']=='company' or not loan), '统计量不一致 '+name)
    r.update(verified=True,people=len(staff),loans=len(loan),loanPeak=peak(borrow),peak=peak(jobs),
             work=minutes(jobs),loanMinutes=minutes(borrow),travel=travel,overtime=ot-daily,
             daily=daily,stop=stop,finish=max(resume.values()),resume=resume,locked=len(d['events']))
    return r


def describe(fresh):
    lines = [
        '# V8.4 归档压力试验重跑说明',
        '',
        '本表沿用 V8.4 当时的大样例入口。归档工作台 serve84.run 从 views84.load 读取 J100K 的 100 张委托单，接口只接受调度范围、秒数、复用、补充搭接和不可用时段，预算范围为 1 至 60 秒。页面不能直接载入 500 或 1,000 单。本表由原压力脚本 stress84.evaluate 调用继承的 V8.1 adaptive.solve 生成。单独直接调用 joint84.solve 的试验请与本表区分。',
        '',
        '本次新启四个独立进程，使用原始的 V7 共享机组输入，固定计划窗口与全部委托单。每个主试验固定一个逻辑核，预算 300 秒，固定随机种子 113，锁定时间优先目标，关闭历史复用。各个范围均有独立预算，不能把两次求解的耗时相加后视作一次公司排程的耗时。首解及总时间沿用原引擎计时，复核、启动解释器及导出文件的耗时未计入。不同轮次的候选可能因运行时间和搜索进度而不同。',
        '',
        '| 样例 | 核 | 耗时秒 | 实借人数 | 投入人数 | 累计台时 | 最晚复机 | 转场人时 | 定修加班人时 |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for r in fresh:
        prefix = f"| {r['name']} | {r['cpu']} | {r['elapsed']} |"
        if not r.get('verified'):
            lines.append(prefix+' 未找到 | — | — | — | — | — |')
            continue
        lines.append(prefix+f" {r['loans']} | {r['people']} | {r['stop']/60:g} | "
                     f"{r['finish']//60:02d}:{r['finish']%60:02d} | {r['travel']/60:g} | {r['overtime']/60:g} |")
    lines.extend([
        '',
        'unit 表示只能使用承接方本单位人员，company 表示开放跨单位调配。unknown 表示该轮未找到完整的合格班表，不证明问题无解。千单单位范围的 repair 是独立补试。它调用旧版 stress84.repair，在比较中单列时间和结果。该方法比较保护与不保护稀缺工种的两次构造，按当次样例确定人员，不是随机算法，没有单独的随机种子。',
        '',
        '施工去重只计定修实际施工。实借采用跨单位工号全程并集，借调峰值按同一时刻同时为外单位施工的工号并集计算。转场按全部派工时间轴计入。定修加班从总加班中扣除锁定日修施工加班，锁定日修仍全程参与时间轴和工时校验。累计台时分别加总各机组停机至复机的时长，最晚复机按四台中的最晚时刻记录。',
        '',
        '核对 [归档与本次重跑](V84原档与重跑逐项对照.csv)、[各单位与公司逐人复验](班表逐人复核.csv) 及 [完整元数据](audit.json)。每个 .json.gz 班表包含 rows 和 briefings。每个同名 .json 保留原脚本的字段，其中 finish 为累计台分、overtime 为含日修的总加班人分。audit.json 统一使用 stop 记录累计台分、finish 记录最晚复机分钟、overtime 记录扣除日修施工后的加班人分。所有数据仅供合成样例对照。',
        '',
        '运行复验需要相邻 V7、V8、V8.1 和 V8.4 的引擎、相应样例及 V8.4 压力归档。建议使用独立副本并在 V8.5 目录执行。第一条命令只复验已有班表和台账，第二条重新计算并刷新本次试验结果。',
        '',
        '~~~powershell',
        'python -B -X utf8 baseline85.py --verify',
        'python -B -X utf8 baseline85.py',
        '~~~',
    ])
    (OUT/'对照说明.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


def archive_check():
    """Recompute both the V8.4 archive and the fresh runs with one scoring convention."""
    cases = ['500-unit','500-company','1000-unit','1000-company','1000-unit-repair']
    original = [audit_case(ARCHIVE,c) for c in cases]
    fresh = [audit_case(OUT,c) for c in cases]
    for a,b in zip(original,fresh,strict=True):
        check(a['input']==b['input'] and a['sha256']==b['sha256'],'新旧版本输入不同')
    (OUT/'audit.json').write_text(json.dumps(dict(original=original,fresh=fresh),ensure_ascii=False,
                                              indent=2),encoding='utf8')
    with (OUT/'V84原档与重跑逐项对照.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w = csv.writer(f)
        w.writerow('轮次 样例 流程 逻辑核 预算秒 耗时秒 首解秒 状态 施工去重 施工峰值 借调人数 借调峰值 施工人时 借调施工人时 转场人时 定修加班人时 日修施工加班人时 停机台时 最晚复机 原输入SHA256 班表SHA256'.split())
        for a,b in zip(original,fresh,strict=True):
            for r in (a,b):
                start = [r.get(k) for k in ('source','name','procedure','cpu','budget','elapsed','first',
                                             'status','people','peak','loans','loanPeak')]
                hr = [r[k]/60 if k in r else '' for k in ('work','loanMinutes','travel','overtime','daily','stop')]
                end = f"{r['finish']//60:02d}:{r['finish']%60:02d}" if 'finish' in r else ''
                w.writerow(start+hr+[end,r['sha256'],r.get('witness_sha256')])
    describe(fresh)
    print('归档及新班表复验完成',flush=True)


def compare():
    stress84.verify_results()
    archive_check()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', nargs=3)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    if args.worker:
        run_worker(int(args.worker[0]), args.worker[1], int(args.worker[2]))
    elif args.verify:
        compare()
    else:
        launch()
