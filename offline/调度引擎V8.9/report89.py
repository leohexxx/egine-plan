"""依题号、口径、代表测试、补充断言与本轮运行记录联查，生成离线验收资料。"""
from collections import Counter
import csv
from html import escape as esc
from bridge89 import E, OLD, HOME, v

R = E/'回归'
REG = R/'regression'
BASE = '原模块复验'
SAMPLE = 'V8.8 专项样例'
PART = '仍部分覆盖'
FIELD = '待外部联调'
PAST = '历史交付复核'
SPECIAL = {'23b': '分层选单', '67': '多人在施'}
SECTIONS = {
    'test_plan89': '计价驱动的排程入口',
    'test_bands89': '定员分档与加班转场',
    'test_improve89': '施工去重人数压减',
    'test_prices89': '成本、费率与候选复核',
    'test_tighter89': '人数下界及适用范围',
    'test_locked89': '锁定工序时刻',
    'test_local89': '费用引导的排程调整',
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def table(name, header, data):
    with (E/name).open('w', encoding='utf-8-sig', newline='') as f:
        csv.writer(f, lineterminator='\n').writerows([header, *data])


def verified_tests(summary):
    log = (E/'V89测试.txt').read_text(encoding='utf8')
    tests = summary['tests']
    check(tests and len(set(tests)) == len(tests) and f'Ran {len(tests)} tests ' in log
          and log.rstrip().endswith('OK'), 'V8.9 测试日志不完整')
    out = []
    for test in tests:
        check(f'({test}) ... ok' in log, '专项缺少通过记录 '+test)
        module = test.split('.')[0]
        out.append([SECTIONS.get(module, module), test, '通过', 'V89测试.txt'])
    return out


def index(summary, legacy):
    entries = []

    def record(area, size, path, scope):
        check(size > 0 and (E/path).is_file(), '缺少证据 '+path)
        entries.append([area, size, scope, path])

    record('V8.9 软件测试', len(summary['tests']), 'V89测试.txt', '逐项通过，见 V8.9专项验收.csv')
    for key, expected, title, scope in [
        ('bands', 36, '分档', '两组定员方案，分别重验派工与交底'),
        ('refine', 16, '细分', '较低人数附近增设的班表'),
        ('improve', 8, '压减', '逐台复机不推迟，借调不增'),
        ('bounds', 6, '下界', '各两份逐台截止、冻结 S27 时刻、冻结 U5 时刻的证明'),
        ('locked', 2, '锁时', '额外固定 I4 工序时刻，结论只适用于该时刻表'),
    ]:
        check(summary[key] == expected, '核验数量不一致 '+key)
        if key == 'bounds':
            record(title, expected, '下界/逐台截止.csv', scope+'。另见下界/固定工序时刻.csv')
        elif key == 'locked':
            record(title, expected, '锁时/I4锁定工序时刻.csv', scope)
        else:
            size = 0
            for n in (500, 1000):
                path = f'{title}/{n}.json.gz'
                count = len(v.read(E/path)['options'])
                record(f'{title} · {n} 单', count, path, scope)
                size += count
            check(size == expected, '档数与验收记录不符 '+title)
    intervals = []
    bounds = {int(r['单量']): r for r in read(E/'下界/逐台截止.csv')}
    for n in (500, 1000):
        path = f'经济/{n}-核验.json'
        data = v.read(E/path)
        limit = data['limits']
        low, high = limit['lower'], limit['upper']
        count = data['checked']
        check(data['n'] == n and summary['catalog'][str(n)] == count
              and len(data['rows']) + len(data['aliases']) == count, '候选核验数量不符')
        check(low == int(bounds[n]['V8.9下界']) and low <= high and
              high == min(x['m']['people'] for x in data['rows'] if x['m']['loans'] <= limit['cap']),
              '人数区间不符')
        intervals.append(f'{n} 单由 {limit["oldLower"]}–{limit["oldUpper"]} 人缩至 {low}–{high} 人')
        record(f'候选核验 · {n} 单', count, path, f'含原方案和前述班表，去重后 {len(data["rows"])} 份')
        record(f'费率端点 · {n} 单', summary['endpoints'][str(n)], '本轮复验.json',
               '固定其他费率，核对分段两端的优选班表，按核对次数统计')
    for name, key, passed in [
        ('原116项逐条复验', '用例结果', '通过'), ('原18项专项复验', '结论', '通过'),
        ('原39项联合专项复验', '结果', '通过'), ('原借调专题128条复核', '本次独立复核', '归档班表复验通过')
    ]:
        source = REG/(name+'.csv')
        rows = read(source)
        check(len(rows) == legacy['legacy_evidence'][name] and all(passed == r[key] for r in rows), name)
        record(name, len(rows), source.relative_to(E).as_posix(), '旧模块回归，具体边界以原表为准')
    record('V7 至 V8.4', sum(legacy['legacy_modules'].values()), '回归/regression/继承回归明细.json', '各版本软件用例')
    record('V8.5', len(legacy['V85']['tests']), '回归/V85软件测试.txt', '引擎和接口')
    record('V8.5 候选', legacy['V85']['records'], '回归/复核/候选逐条复核.csv', '逐段独立复核')
    record('V8.5 反例', legacy['V85']['counterexamples'], '回归/复核/篡改拦截.csv', '恶意改动被拦截')
    for key in ('V86', 'V87', 'V88'):
        record(key[:2]+'.'+key[-1], legacy[key]['tests'], f'回归/{key}测试.txt', '在冻结版本上复验')
    for version, key, label, file in [
        ('V86', 'annual', '年修', 'V86年修'), ('V87', 'proof', '证明', 'V87证据'),
        ('V87', 'history', '记忆班表', 'V87证据'), ('V88', 'live', '动态场景', 'V88证据'),
        ('V88', 'levels', '分层选单', 'V88证据'), ('V88', 'proof', '下界证明', 'V88证据'),
        ('V88', 'candidates', '班表', 'V88证据'), ('V88', 'compatibility', '动态兼容', 'V87经V88动态入口')
    ]:
        record(version[:2]+'.'+version[-1]+' '+label, legacy[version][key], f'回归/{file}.txt', '原版专项证据')
    return entries, '，'.join(intervals)


def business(legacy, intervals):
    prev = read(OLD/'evidence/116条合并复核.csv')
    original = read(REG/'原116项逐条复验.csv')
    evidence = v.read(REG/'继承回归明细.json')
    tests = evidence['V7']['tests']
    oldtests = read(R/'V8.8专项验收.csv')
    original_by_id = {r['题号']: r for r in original}
    check(len(original) == len(original_by_id) == len(prev) == len({x['题号'] for x in prev}) == 116
          and evidence['counts'] == legacy['legacy_modules'] and evidence['unchanged'], '原表数量或回归信息有误')
    check(len(oldtests) == legacy['V88']['tests'] and all(t['结论'] == '通过' for t in oldtests), 'V8.8 专项不全')
    used, rows, html = [], [], []
    for previous in prev:
        n, name = previous['题号'], previous['业务口径']
        rule = original_by_id[n]
        old, rep = previous['V8.8核查'], rule['代表测试']
        more = [s for s in rule['补充断言所在测试'].split(' / ') if s]
        check(rule['业务口径'] == name and rep == previous['代表测试'] and rule['用例结果'] == '通过'
              and len(more) == int(rule['补充数']) and rule['代表测试文件'] == tests[rep]['file'], n+' 口径不一致')
        for t in [rep, *more]:
            check(tests[t]['regression'] == 'passed' and tests[t]['rerun'], n+' 缺少原模块复跑 '+t)
            used.append(t)
        state = {'既有样例复验': BASE, '本轮样例验证': SAMPLE,
                 PART: PART, FIELD: FIELD, PAST: PAST}[old]
        work = previous['核查内容']
        limit = previous['适用范围与待办']
        examples = ''
        link = '回归/regression/原116项逐条复验.csv'
        if state == SAMPLE:
            examples = ' / '.join(t['实跑用例'] for t in oldtests if t['专题'] == SPECIAL[n])
            check(examples, n+' 旧版专项证据缺失')
            link = '回归/V8.8专项验收.csv'
        elif n == '50':
            work = '沿用同批委托单，各机组复机不晚于 S27，跨单位借调人数不增加。'+intervals+'。'
            limit = '区间仍未闭合。下端为人数下界，上端有可行班表。锁定工序时刻会额外限制排程，相关下界不能直接套用。'
            link = '下界/逐台截止.csv'
            examples = '压减、分档、细分、人数下界与可行班表，详见专项证据索引'
        elif n == '113':
            work = '复核原版本交付记录及历史见证。V8.9 单独开发，旧版文件按摘要复核。'
            link = '回归/回归汇总.json'
        check((E/link).is_file(), link)
        rows.append([n, name, old, state, rep, rule['用例结果'], previous['原缺口'], work, limit, link,
                     examples or ' / '.join(more) or rep, rule['代表测试文件'], len(more), ' / '.join(more)])
        style = 'pending' if state in (PART, FIELD) else 'seen' if state == SAMPLE else ''
        more_info = f'<p>补充用例 {len(more)} 项</p><small>{esc(" / ".join(more))}</small>' if more else ''
        added = f'<p>专项证据</p><small>{esc(examples)}</small>' if examples else ''
        warning = f'<aside>{esc(limit)}</aside>' if limit and work != limit else ''
        html.append(f"""<details data-id="{n}" data-status="{state}" data-focus="{int(state != BASE)}">
<summary><b>{n}</b><span>{esc(name)}</span><i class="{style}">{state}</i></summary>
<section><p>{esc(work)}</p>{warning}<p>V8.8　{esc(old)}　·　原模块代表用例通过</p>
<small>{esc(rule['代表测试文件'])}　{esc(rep)}</small>{more_info}{added}
<p><a href="evidence/{esc(link)}">查看本轮证据 ↗</a></p></section></details>""")
    return rows, html, len(used), len(set(used))


def report():
    summary = v.read(E/'本轮复验.json')
    legacy = v.read(R/'回归汇总.json')
    check(legacy['unchanged'] and all(summary['legacy'][k] == legacy[k] for k in
          ('legacy_modules', 'legacy_evidence', 'V86', 'V87', 'V88')), '回归汇总不一致')
    tests = verified_tests(summary)
    entries, intervals = index(summary, legacy)
    rows, html, total, unique = business(legacy, intervals)
    counts = Counter(r[3] for r in rows)
    check(counts == {BASE: 110, SAMPLE: 2, PART: 1, FIELD: 2, PAST: 1}, '原条目归类发生变化，请复核')
    options = ''.join(f'<option value="{k}">{k}　{n}</option>' for k,n in counts.items())
    page = (HOME/'report89.tpl').read_text(encoding='utf8')
    for token, value in [('ROWS', '\n'.join(html)), ('COUNT', len(tests)), ('OPTIONS', options),
                         ('TOTAL', total), ('UNIQUE', unique), ('INTERVALS', intervals)]:
        page = page.replace('@@'+token+'@@', str(value))
    check('@@' not in page, '模板存在未替换标记')
    table('116条合并复核.csv', ['题号','业务口径','V8.8核查','V8.9核查','代表测试','复跑结果','原缺口',
          '核查内容','适用范围与待办','本轮证据','关联用例','代表测试文件','补充数','补充断言所在测试'], rows)
    table('V8.9专项验收.csv', ['专题','实跑用例','结论','日志'], tests)
    table('专项证据索引.csv', ['专题','数量','核验范围','证据路径（相对于 evidence）'], entries)
    (HOME/'V8.9业务验收.html').write_text(page, encoding='utf8')
    print(counts, '专项', len(tests), '证据', len(entries), '原用例关联', total, '去重', unique)


if __name__ == '__main__':
    report()
