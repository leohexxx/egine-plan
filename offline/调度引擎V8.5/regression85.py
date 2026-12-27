"""Run actual inherited checks in an isolated tree; derive the matrices from fresh evidence."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import csv
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import re
import gzip

HERE = Path(__file__).resolve().parent
TMP = HERE / 'evidence/regression'
OUT = HERE / 'evidence/regression'
ROOT = HERE.parent
V7, V8, V81, V82, V83 = '调度引擎V7', '调度引擎V8', '调度引擎V8.1', '调度引擎V8.2', 'T04-联动排程'
V84 = '调度引擎V8.4'
TREES = [V7, V8, V81, V82, V83, V84, 'baseline', 'T04-排程可视化']
IGNORE = {'__pycache__', '.venv', '.pytest_cache', 'node_modules', 'outputs'}


def inventory():
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for tree in TREES for p in sorted((ROOT/tree).rglob('*'))
            if p.is_file() and not IGNORE.intersection(p.relative_to(ROOT).parts)}


def run(sandbox, name, cwd, *args):
    start = time.perf_counter()
    print(f'START {name}', flush=True)
    # The inherited manifest skips any ancestor named 'outputs'.
    work = sandbox
    work.mkdir(parents=True,exist_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
               TMP=str(work), TEMP=str(work), TMPDIR=str(work))
    for key in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS']:
        env[key] = '1'
    with (sandbox / (name+'.log')).open('w', encoding='utf8') as f:
        ret = subprocess.run([sys.executable, '-B', '-X', 'utf8', *args],
                             env=env, cwd=sandbox/cwd, stdout=f, stderr=subprocess.STDOUT)
    output = (sandbox / (name+'.log')).read_text('utf8')
    print(f'{name} exit={ret.returncode} {time.perf_counter()-start:.1f}s', output[-950:], flush=True)
    ret.check_returncode()
    return output


def suites(sandbox):
    print(sandbox, flush=True)
    before = inventory()
    (sandbox/'inventory.json').write_text(json.dumps(before,sort_keys=True),encoding='utf8')
    for tree in TREES:
        shutil.copytree(ROOT/tree, sandbox/tree, ignore=shutil.ignore_patterns(*IGNORE))
    def legacy():
        run(sandbox,'V7',V8,'audit/run_audit.py','--cpu','12')
        run(sandbox,'V8',V8,'regress.py','--cpu','12')

    with ThreadPoolExecutor(max_workers=1) as pool:
        prior=pool.submit(legacy)
        for name,tree in [('V84',V84),('V83',V83),('V81',V81)]:
            run(sandbox,name,tree,'-m','unittest','discover','-v')
        run(sandbox,'V82',V82,'verify82.py','--record',str(sandbox/'checks82'))
        prior.result()
    return sandbox


def require(ok,message):
    if not ok:
        raise RuntimeError(message)


def csvrows(p):
    with p.open(encoding="utf-8-sig", newline='') as f:
        return list(csv.reader(f))


def write_csv(name,rows):
    with (OUT / name).open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f).writerows(rows)


def read(p):
    return json.loads(p.read_bytes())


def suite_names(sandbox, name, expected):
    text=(sandbox/(name+'.log')).read_text('utf8')
    found=re.findall(r"^test_\w+ \(([^)]+)\) .* ok\s*$",text,re.M)
    require(len(set(found))==len(found)==expected and text.strip().endswith("OK"),name)
    return sorted(found)


def scope(q):
    # Classify scope for a reader. No inherited test grants sign-off to the new UI.
    special={
        '2b':'按机组、计划号和委托单分别对账。与自动选单的第 2a 条分开核查',
        '30':'本轮按多指标比较可行候选。未证明任一资源指标的全局最优',
        '50':'施工人数在全部机组按工号去重。比较候选人数与证明全局最少需分开',
        '59':'本轮在给定人员池内测算借调。模拟外部增员与延长停机属于旧模块',
        '64':'跨单位借调只改变已有人员分配。模拟增援人数与人时属于旧模块',
        '81':'本轮仅调现有人员，不调整停机日期或删单',
        '96':'重点比较同一清单与窗口下各单位自排、跨单位调度的差异',
        '97':'按工号核算跨单位实际施工人数。原版即时试借与全局重配分开验收',
        '98':'500 和 1000 单为规模化合成试算，非多日年修现场验收',
        '99':'复用原版功能单测不等于新引擎提速证明。以本次计时与求解路线为准',
        '101':'复机需包含交付和试车。累计停机台时与最晚复机分别核算',
        '112':'比较多套可行候选，验证旧版容差规则未替代新方案的独立复核',
        '113':'原版交付与版本保护由继承模块检验。V8.5 单独存放',
    }
    if q in special:
        return special[q]
    number=int(q.rstrip('ab'))
    if number in {2,22,23,59,60,61,62,63,64,65,69,70,81,82,91,92,105,110,112}:
        return '固定清单与停机窗口，不在本轮自动选单、移窗、增员或延期'
    if number in {16,17,18,19,20,21,24,25,26,27,28,29,31,32,37,38,39,40,41,42,50,51,66,93,95,96,97,98,99,101,107,108,109}:
        return '涉及联排人员、计时或结果口径。新方案另看联合专项，不能由本列推断全部边界'
    if number in {1,3,4,5,6,7,8,9,10,11,12,13,35,36,43,44,45,46,52,53,54,55,56,57,58,104,106}:
        return '涉及工序与施工条件。新方案仅以样例实际出现并经联合专项复核的条件为准'
    return '本轮仅复核继承模块，未据此认定多机组界面提供该功能'


def publish(sandbox):
    before=read(sandbox/'inventory.json')
    require(before==inventory(),'冻结版本文件发生变化')
    old=sandbox/V8
    v7=read(old/'audit/evidence.json')
    v8=read(old/'evidence/regression.json')
    rows=csvrows(old/'evidence/业务约束逐条验收.csv')
    require(rows==csvrows(ROOT/V8/'evidence/业务约束逐条验收.csv'),'业务口径或测试映射变化')
    expected=[str(i)+j for i in range(1,114) for j in ('ab' if i in (2,15,23) else [''])]
    require(len(expected)==116 and [r[0] for r in rows[1:]]==expected,'原题号不全')
    require(v7['stats']['tests']==len(v7['tests'])==565 and v7['stats']['source_unchanged']
            and v7['stats']['acceptance_exit_code']==0 and v7['stats']['probe_pairs']==11,'V7 证据')
    require(v8['passed']==len(v8['tests'])==69,'V8 证据')
    require('Inherited V7 only 565 116 passed' in (sandbox/'V7.log').read_text('utf8'),'V7 未完成')
    require('V7 R4 / V8 / 业务项 / 含 V8 关联用例 565 69 116' in (sandbox/'V8.log').read_text('utf8'),'V8 未完成')
    tests81=suite_names(sandbox,'V81',30)
    tests83=suite_names(sandbox,'V83',40)
    tests84=suite_names(sandbox,'V84',34)
    verify82=sandbox/'checks82'
    v82=read(verify82/'新版本回归.json')
    require(v82['passed']==len(set(v82['tests']))==63,'V8.2 证据')
    s18=csvrows(verify82/'18项专项验收.csv')
    require(s18==csvrows(ROOT/V82/'evidence/18项专项验收.csv'),'专项验收口径变动')
    witness=(verify82/'专项见证.json.gz').read_bytes()
    cases=json.loads(gzip.decompress(witness))
    require(len(cases)==18 and [r[0] for r in s18[1:]]==[str(i)+j for i in range(1,7) for j in 'ABC'],'专项编号')
    for row in s18[1:]:
        require(row[0] in cases and row[2]=='通过' and v82['representatives'][row[0]]==row[4]
                and row[4] in v82['tests'], row[0])
    require(len(v7['rules'])==116,'V7 映射条数')
    computed=[rows[0]+['本次独立重跑','V8.5 试算边界','证据索引']]
    for r,x in zip(rows[1:],v7['rules']):
        name=x['primary']
        require(x['id']==r[0] and x['title']==r[1] and r[3]=='通过' and r[5]==name
                and x['status']=='passed' and v7['tests'][name]['rerun'],r[0])
        for method in [name,*x['other']]:
            require(v7['tests'][method]['regression']=='passed' and v7['tests'][method]['rerun'],
                    '缺代表或补充测试 '+method)
        computed.append(r+['原模块合成用例通过',scope(r[0]),'继承回归明细.json / V7 / tests / '+name])
    OUT.mkdir(parents=True,exist_ok=True)
    write_csv('原116项逐条复验.csv',computed)
    write_csv('原18项专项复验.csv',[s18[0]+['本次独立重跑','证据索引']]+[
        r+['V8.2 原引擎重跑通过，非新界面签收','专项见证.json.gz / '+r[0]] for r in s18[1:]])
    (OUT/'专项见证.json.gz').write_bytes(witness)
    report=dict(timestamp=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                scope='旧模块隔离复验，未作现场签收。多机组新功能见独立联合专项。',
                counts={'V7':565,'V8':69,'V8.1':30,'V8.2':63,'V8.3':40,'V8.4':34},
                unchanged=True,files=len(before),
                input_sha256=hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest(),
                V7=v7,V8=v8,V81=tests81,V82=v82,V83=tests83,V84=tests84)
    (OUT/'继承回归明细.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    for name in ['V7','V8','V81','V82','V83','V84']:
        text=(sandbox/(name+'.log')).read_text('utf8')
        (OUT/(name+'.txt')).write_text(text.replace(str(sandbox),'[临时隔离目录]'),encoding='utf8')
    notes=f"""# V8.5 继承业务规则复验

本次在独立副本运行旧版模块。运行前后核对 {len(before)} 份源码、数据与验收资料，原件一致。本次全为合成样例，没有现场数据签收。

| 来源 | 复跑情况 | 逐项证据 |
|---|---|---|
| V7 第四轮 | 565 项软件用例通过。{v7['stats']['representatives']} 个不同代表用例，{v7['stats']['other_related']} 个补充用例另行复核，11 组边界探针 | [原 116 条](原116项逐条复验.csv) |
| V8 | 69 项引擎测试通过，逐条核对旧版代表用例和相关入口 | [复跑记录](V8.txt) |
| V8.1 | 30 项自适应调度测试通过 | [复跑记录](V81.txt) |
| V8.2 | 63 项测试通过，含 18 个原人效专项，重新生成见证 | [原 18 专项](原18项专项复验.csv) |
| V8.3 | 40 项 T04 接口、工时、搭接与日期测试通过 | [复跑记录](V83.txt) |
| V8.4 | 34 项原有多机组排程、锁定、支援和接口测试通过 | [复跑记录](V84.txt) |

以上 {sum(report['counts'].values())} 项是继承模块的软件测试。116 条来自 113 个题号，第 2、15、23 题各分两问。业务条目可能共用测试。116 条映射、补充核查与人效专项均不追加到软件用例总数。V7 沿用原审计器的回放模式，未重复两项 300 秒单机长测。

[继承回归明细](继承回归明细.json) 保存实际测试名、来源及关联规则。V8.5 重点评估在固定清单和停机窗口内跨单位调配人员的可行方案。原 116 项逐条复验表的“V8.5 试算边界”列标明该项与本次试算的关系。原模块单项通过只说明该版本合成用例通过，不能据此确认全部旧功能已接入新入口。500 单、1000 单对比、自动借调人数与新方案复核另见 V8.5 主报告。

在完整工作区进入调度引擎V8.5 后运行 python -B -X utf8 regression85.py。复验需要相邻旧版树及原测试数据。测试在隔离副本执行，本机 V7 和 V8 使用逻辑核 12，V8.1 至 V8.4 依次运行并继承逻辑核 14 的亲和设置。
"""
    (OUT/'验收说明.md').write_text(notes,encoding='utf8')
    print('PASS',report['counts'],'116 original rules + 18 special cases',flush=True)


def supplemental():
    """Recheck the V8.4 archived schedules. Browser and pressure records remain historical."""
    direct=read(OUT/'继承回归明细.json')
    require(len(direct['V84'])==34,'V8.4 软件测试未完成')
    before=inventory()
    require(hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest()==direct['input_sha256'],
            '两次复核间冻结版本文件变化')
    with tempfile.TemporaryDirectory(prefix='j-',dir=TMP) as folder:
        sandbox=Path(folder)
        for tree in [V7,V8,V81,V82,V84]:
            shutil.copytree(ROOT/tree,sandbox/tree,ignore=shutil.ignore_patterns(*IGNORE))
        working=sandbox/V84/'evidence'
        shutil.copyfile(OUT/'V84.txt',working/'联合软件测试.txt')
        log=run(sandbox,'V84checks',V84,'verify84.py')
        entries=csvrows(working/'联合调度专项验收.csv')
        require(entries==csvrows(ROOT/V84/'evidence/联合调度专项验收.csv'),'原 V8.4 专项与复核结果差异')
        require(len(entries)==40 and all(r[0]==f'J{n:02}' and r[2]=='通过'
                for n,r in enumerate(entries[1:],1)),'V8.4 专项条目缺失')
        require(inventory()==before,'专项复验期间原件变化')
    def category(r):
        if '软件测试记录' in r[1]:
            return '本轮 V8.4 独立测试 34 项，证据见 V84.txt'
        if '历史试验记录' in r[1]:
            return '复核原历史记忆试验数据，未重新计时'
        if '旧模块复跑记录' in r[1]:
            return '重核 V7–V8.3 旧验收记录。本轮 V7–V8.4 另行独立运行'
        if '原116' in r[1] or '原18' in r[1]:
            return '核旧验收映射。本轮逐条重跑另见本目录相应验收表'
        if '扩量记录' in r[1]:
            return '核原压力数据记录，V8.5 扩量结果另见主报告'
        if '浏览器测试记录' in r[1]:
            return '重核原浏览器验收记录，未重开 V8.4 浏览器'
        return '按 V8.4 原程序重新核对班表、规则反例及导出'
    write_csv('原39项联合专项复验.csv',[entries[0]+['本次复验口径']]+[r+[category(r)] for r in entries[1:]])
    (OUT/'V84checks.txt').write_text(log,encoding='utf8')
    notes=OUT/'验收说明.md'
    h='## 原 V8.4 联合调度专项'
    text=notes.read_text(encoding='utf8').split(h)[0].rstrip()
    notes.write_text(text+'\n\n'+h+'\n\n'
        '[39 项逐条明细](原39项联合专项复验.csv) 由 V8.4 原验收器在新副本生成，逐条与原结论及编号对照。'
        'J01–J32 重新核对班表、反向拦截和导出。后续各条中，软件测试使用本次重跑的 34 项结果。'
        '历史记忆、旧模块、原扩量与浏览器记录均按历史凭证复核。旧模块本轮另行独立重跑。'
        '原 39 项与上述软件测试交叉，不累计计数。\n',encoding='utf8')
    print('PASS inherited V8.4 joint checks',len(entries)-1,flush=True)


def historical_loans():
    """Recheck V8.4 study schedules against the input they came from, without optimizing."""
    topic='V84-借调测算'
    row_file='全部候选及复核索引.csv'
    def snapshot():
        return {p.relative_to(ROOT/topic).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (ROOT/topic).rglob('*') if p.is_file() and not IGNORE.intersection(p.relative_to(ROOT/topic).parts)}
    start=snapshot()
    with tempfile.TemporaryDirectory(prefix='l-',dir=TMP) as folder:
        sandbox=Path(folder)
        for tree in [V7,V8,V81,V82,V84,topic]:
            shutil.copytree(ROOT/tree,sandbox/tree,ignore=shutil.ignore_patterns(*IGNORE))
        log=run(sandbox,'V84loans',topic,'audit.py')
        entries=csvrows(sandbox/topic/'结果'/row_file)
        require(entries==csvrows(ROOT/topic/'结果'/row_file),'借调专题原记录与复验结果有差异')
        require('verified 128 tiers 19' in log and len(entries)==129 and len(set(r[0] for r in entries[1:]))==128,
                '原借调专题记录数或试验范围有变')
        require(start==snapshot(),'原借调专题发生变化')
    write_csv('原借调专题128条复核.csv',[entries[0]+['本次独立复核']]+[
        r+['归档班表复验通过'] for r in entries[1:]])
    (OUT/'V84loans.txt').write_text(log,encoding='utf8')
    notes=OUT/'验收说明.md'
    h='## 原借调测算专题'
    text=notes.read_text(encoding='utf8').split(h)[0].rstrip()
    notes.write_text(text+'\n\n'+h+'\n\n'
        '[128 条候选复核](原借调专题128条复核.csv) 由 V8.4 借调专题原审计程序在独立副本重建并逐条与原结果核对。'
        '表中原始文件路径相对 V84-借调测算 目录。涉及 19 档借调上限，含 57 条独立试算记录、归档、重配和补测。'
        '此次逐份校验既有解及指标，未重新生成原试验候选。19 档和原样例优选人数仅作为历史对照，V8.5 应按任务和资源重新评估。'
        '记录之间可能出现同一班表，且不加入软件测试总数。\n',encoding='utf8')
    print('PASS historical loan records',len(entries)-1,flush=True)


def bind():
    TMP.mkdir(parents=True,exist_ok=True)
    if os.name=='nt':
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        if not kernel.SetProcessAffinityMask(ctypes.c_void_p(-1),ctypes.c_size_t(1<<14)):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.sched_setaffinity(0,{14})


if __name__ == '__main__':
    bind()
    with tempfile.TemporaryDirectory(prefix='r-',dir=TMP) as folder:
        publish(suites(Path(folder)))
    supplemental()
    historical_loans()
