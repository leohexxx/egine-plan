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
TMP = HERE / 'outputs/regression'
OUT = HERE / 'evidence/regression'
ROOT = HERE.parent
V7, V8, V81, V82, V83 = '调度引擎V7', '调度引擎V8', '调度引擎V8.1', '调度引擎V8.2', 'T04-联动排程'
TREES = [V7, V8, V81, V82, V83, 'baseline', 'T04-排程可视化']
IGNORE = {'__pycache__', '.venv', '.pytest_cache', 'node_modules', 'outputs'}


def inventory():
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for tree in TREES for p in sorted((ROOT/tree).rglob('*'))
            if p.is_file() and not IGNORE.intersection(p.relative_to(ROOT).parts)}


def run(sandbox, name, cwd, *args):
    start = time.perf_counter()
    print(f'START {name}', flush=True)
    # The inherited manifest skips any ancestor named 'outputs'.
    work = OUT if name == 'V7' else TMP
    work.mkdir(parents=True,exist_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
               TMP=str(work), TEMP=str(work), TMPDIR=str(work))
    for key in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS']:
        env[key] = '1'
    with (TMP / (name+'.log')).open('w', encoding='utf8') as f:
        ret = subprocess.run([sys.executable, '-B', '-X', 'utf8', *args],
                             env=env, cwd=sandbox/cwd, stdout=f, stderr=subprocess.STDOUT)
    output = (TMP / (name+'.log')).read_text('utf8')
    print(f'{name} exit={ret.returncode} {time.perf_counter()-start:.1f}s', output[-950:], flush=True)
    ret.check_returncode()
    return output


def suites(sandbox):
    print(sandbox, flush=True)
    before = inventory()
    (sandbox/'inventory.json').write_text(json.dumps(before,sort_keys=True),encoding='utf8')
    for tree in TREES:
        shutil.copytree(ROOT/tree, sandbox/tree, ignore=shutil.ignore_patterns(*IGNORE))
    with ThreadPoolExecutor(max_workers=4) as pool:
        invocations = [
            ('V7',V8,'audit/run_audit.py','--cpu','2'),
            ('V81',V81,'-m','unittest','discover','-v'),
            ('V82',V82,'verify82.py','--record',str(sandbox/'checks82')),
            ('V83',V83,'-m','unittest','discover','-v'),
        ]
        futures = [pool.submit(run,sandbox,*cmd) for cmd in invocations]
        futures[0].result()
        run(sandbox, 'V8', V8, 'regress.py', '--cpu', '2')
        for f in futures[1:]:
            f.result()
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


def suite_names(name, expected):
    text=(TMP/(name+'.log')).read_text('utf8')
    found=re.findall(r"^test_\w+ \(([^)]+)\) .* ok\s*$",text,re.M)
    require(len(set(found))==len(found)==expected and text.strip().endswith("OK"),name)
    return sorted(found)


def scope(q):
    # Classify scope for a reader. No inherited test grants sign-off to the new UI.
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
    require('Inherited V7 only 565 116 passed' in (TMP/'V7.log').read_text('utf8'),'V7 未完成')
    require('V7 R4 / V8 / 业务项 / 含 V8 关联用例 565 69 116' in (TMP/'V8.log').read_text('utf8'),'V8 未完成')
    tests81=suite_names('V81',30)
    tests83=suite_names('V83',40)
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
    computed=[rows[0]+['本次独立重跑','V8.4 试算边界','证据索引']]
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
                counts={'V7':565,'V8':69,'V8.1':30,'V8.2':63,'V8.3':40},
                unchanged=True,files=len(before),
                input_sha256=hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest(),
                V7=v7,V8=v8,V81=tests81,V82=v82,V83=tests83)
    (OUT/'继承回归明细.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    for name in ['V7','V8','V81','V82','V83']:
        text=(TMP/(name+'.log')).read_text('utf8')
        (OUT/(name+'.txt')).write_text(text.replace(str(sandbox),'[临时隔离目录]'),encoding='utf8')
    notes=f"""# V8.4 继承业务规则复验

本次在独立副本运行旧版模块。运行前后核对 {len(before)} 份源码、数据与验收资料，原件一致。本次全为合成样例，没有现场数据签收。

| 来源 | 复跑情况 | 逐项证据 |
|---|---|---|
| V7 第四轮 | 565 项软件用例通过。{v7['stats']['representatives']} 个不同代表用例，{v7['stats']['other_related']} 个补充用例另行复核，11 组边界探针 | [原 116 条](原116项逐条复验.csv) |
| V8 | 69 项引擎测试通过，逐条核对旧版代表用例和相关入口 | [复跑记录](V8.txt) |
| V8.1 | 30 项自适应调度测试通过 | [复跑记录](V81.txt) |
| V8.2 | 63 项测试通过，含 18 个原人效专项，重新生成见证 | [原 18 专项](原18项专项复验.csv) |
| V8.3 | 40 项 T04 接口、工时、搭接与日期测试通过 | [复跑记录](V83.txt) |

116 条来自 113 个题号，第 2、15、23 题各分两问。题目存在共用测试，映射数、代表用例、补充核查与人效专项均不追加到软件用例总数。V7 使用原审计器的回放模式，不重复两项 300 秒单机长测。

[继承回归明细](继承回归明细.json) 保存实际测试名、来源及关联规则。V8.4 固定清单与窗口的三机、四机试算请另看 [联合调度专项验收](../联合调度专项验收.csv)。原模块单项通过不代表新界面已接通预测、审批、抢修或生产接口。若新版未覆盖某种旧条件，以专项验收边界为准。

[多机组压力明细](压力/固定清单联合压力复验.csv) 为继承的 V8.1 联合入口固定清单冷启。使用现成的四机组、500 和 1000 单输入。同组两个范围使用相同的 300 秒预算及种子 113，独立单核并行测量。记录实际耗时，算法可提前停止。结果为 unknown 时不认定无解，指标留空。只有返回完整见证并以原输入通过全表复核才计为可行。不能直接当作新界面的端到端响应时间。

在具备完整相邻旧版目录与依赖的环境运行 regression84.py 可复验旧版规则，运行 stress84.py 可独立执行扩容试算。临时沙盒位于当前版本，原模块不被覆盖。
"""
    notes += """
### 压力数据怎样读

[班表逐人复核](压力/班表逐人复核.csv) 将去重人数与统一时轴的施工峰值分列。计时单位为分钟。转场和加班保留完整历时。定修相关加班从总量扣除相同的日修施工时间，500 单扣 15,540 人分，1,000 单扣 31,380 人分。按原输入重新核对施工、资质、交底、转场、工时、复机以及每个岗位的人员归属。

- 本次 500 单的两套方案均可行。单位自平衡停机台分钟更少，公司方案的人数、转场和加班更低。公司统筹只是开放借调范围，管理选择时应同时保留已验证的单位方案，尤其要注意公司候选的峰值可能反而升高。
- 本次 1,000 单单位自平衡冷启动提前停止，未取得合格方案。只改变前置和稀缺工种排序的 [五次补充试排](压力/1000-unit-extra.json) 同样未找到方案。不能据此宣告无解。
- [保留稀缺工种的对照](压力/1000-unit-repair.json) 针对前两台停机机组，找出两边均需交底且合格人选最少的工种等级与单位，暂不把在第二台停机时才进入正常班的这批人派给第一台。对照组与试验组其余构造次序相同。对照组先派 W064、W514、W517 到酸轧，之后仅 W514 出现在镀锌集中交底名单中，镀锌-120 装配到 19:00 才能开工。试验组三人均进入下一机组交底，同一批 1,000 单可由各单位自平衡完成，未发生跨单位借人。稀缺人员保护只作候选生成策略，未改变原始资格和工时。两组都采用原始数据，前者未获完整班表，后者已通过完整复验。
- 上述单位修复方案和公司方案可对照相同工作量下的资源指标。它们采用不同搜索路线，不能由此评判算法快慢、全局最优或具体减员承诺。报告按本次实测结果记录。重跑若因预算出现不同结果，以新生成的 CSV 和 JSON 为准。

如需复现，可依次在完整开发目录执行下列命令。要求相邻 V7 数据和各旧版引擎俱全。当前机器压力冷启动绑定逻辑核 4、6、8、10，四个任务各用一个逻辑核。上次记录的 300 秒为每个任务的上限，完成首解和总耗时均单列。

~~~powershell
python -B -X utf8 stress84.py
python -B -X utf8 stress84.py --supplement
python -B -X utf8 stress84.py --repair
python -B -X utf8 stress84.py --verify
~~~
"""
    (OUT/'验收说明.md').write_text(notes,encoding='utf8')
    print('PASS',report['counts'],'116 original rules + 18 special cases',flush=True)


if __name__ == '__main__':
    TMP.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='case84-',dir=TMP) as folder:
        publish(suites(Path(folder)))
