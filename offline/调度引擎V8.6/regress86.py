"""Isolated replay of the released V7–V8.5 checks; never write to the frozen source trees."""
from pathlib import Path
from hashlib import sha256
import csv
import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OLD = ROOT / '调度引擎V8.5'
OUT = HERE / 'evidence/回归'


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def snapshot(trees, ignore):
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
            for tree in trees for p in sorted((ROOT / tree).rglob('*'))
            if p.is_file() and not ignore.intersection(p.relative_to(ROOT).parts)}


def records(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def legacy(mod):
    # regression85.suites, supplemental and historical_loans already create private copies.
    # Redirect their published evidence and scratch path before invoking those entry points.
    mod.bind()
    with tempfile.TemporaryDirectory(prefix='r-', dir=OUT) as folder:
        mod.publish(mod.suites(Path(folder)))
    mod.supplemental()
    mod.historical_loans()


def check85(trees, ignore):
    with tempfile.TemporaryDirectory(prefix='v-', dir=OUT) as folder:
        box=Path(folder)
        for tree in trees:
            if tree==OLD.name:
                continue
            shutil.copytree(ROOT/tree,box/tree,ignore=shutil.ignore_patterns(*ignore))
        # Exclude all previous test outputs. Only copy source files, UI, input and saved schedules.
        work=box/OLD.name
        work.mkdir()
        for p in OLD.iterdir():
            if p.is_file():
                shutil.copy2(p,work/p.name)
        for label in ['V85','baseline']:
            shutil.copytree(OLD/'evidence'/label, work/'evidence'/label)
        review=work/'evidence/复核'
        review.mkdir()
        env=dict(os.environ,TMP=folder,TEMP=folder,TMPDIR=folder,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
        for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS','BLIS_NUM_THREADS'):
            env[k]='1'
        def run(name,*args):
            start=time.perf_counter()
            proc=subprocess.run([sys.executable,'-B','-X','utf8',*args],cwd=work,stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT,env=env,encoding='utf8')
            data=proc.stdout.replace(folder,'[临时目录]')
            (OUT/name).write_text(data,encoding='utf8',newline='\n')
            print(name,proc.returncode,round(time.perf_counter()-start,1),data[-210:],flush=True)
            proc.check_returncode()
            return data
        software=run('V85软件测试.txt','-m','unittest','discover','-v')
        passed=re.findall(r'^test_\w+ \(([^)]+)\)(?:\n[^\n]+?)? \.\.\. ok$',software,re.M)
        require(software.strip().endswith('OK') and len(set(passed))==len(passed)==30,'V8.5 软件测试未完成')
        run('V85班表复验.txt','replay85.py')
        run('V85独立验证.txt','verify_witness85.py','--cpu','14')
        a=records(review/'候选逐条复核.csv')
        b=records(review/'当前引擎复验.csv')
        good=records(review/'篡改拦截.csv')
        require(len(good)==5 and all(r['结果']=='通过' for r in good),'V8.5 反向测试')
        require(len(a)==len(b)==154 and all(r['结果']=='通过' for r in a) and
                all(r['当前引擎复验']=='通过' for r in b),'V8.5 班表检查')
        require(len({(r['样本'],r['候选']) for r in a})==len(a),'候选记录重复')
        require({(r['样本'],r['候选'],r['实借去重'],r['施工去重'],r['停机台分'],r['施工人分']) for r in a}
                == {(r['样例'],r['方案'],r['实借'],r['施工人数'],r['累计台分'],r['施工人分']) for r in b},
                'V8.5 两路核验结果不一致')
        for p in review.glob('*.csv'):
            require(records(p)==records(OLD/'evidence/复核'/p.name),'V8.5 与原复核表不一致 '+p.name)
        shutil.copytree(review,OUT/'复核',dirs_exist_ok=True)
        return dict(tests=passed, records=len(a), counterexamples=len(good), samples=records(review/'原始样例复核.csv'))


def report(before, new):
    old=json.loads((OUT/'regression/继承回归明细.json').read_bytes())
    counts=old['counts']
    require(sum(counts.values())==801,'原软件用例数量变化')
    checks={}
    for name,number,col in [('原116项逐条复验',116,'用例结果'),('原18项专项复验',18,'结论'),
                            ('原39项联合专项复验',39,'结果'),('原借调专题128条复核',128,'本次独立复核')]:
        rows=records(OUT/f'regression/{name}.csv')
        require(len(rows)==number and all(r[col].endswith('通过') for r in rows),name)
        checks[name]=len(rows)
    result=dict(when=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),frozen_files=len(before),
                sha256=digest(before),unchanged=True,legacy_modules=counts,legacy_evidence=checks,V85=new)
    (OUT/'回归汇总.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    text=f"""# V8.6 的旧版回归

在冻结目录外重跑，运行前后对照 {len(before)} 个源文件、样例和验收材料的 SHA-256，内容未变。排除了缓存、虚拟环境和输出临时目录。实验沿用旧版脚本指定的逻辑核 12 和 14。详见[回归汇总](回归汇总.json)。

| 内容 | 复验结果 | 范围 |
|---|---:|---|
| [V7 至 V8.4 模块](regression/验收说明.md) | {sum(counts.values())} 项通过 | 合成用例，含人效、多机组调配、工时和接口 |
| [V8.5 软件](V85软件测试.txt) | {len(new['tests'])} 项通过 | 重新运行引擎及接口测试 |
| [原 116 项](regression/原116项逐条复验.csv) | 116 项通过 | 原版代表用例、补充用例和边界复验，V8.5 试算边界列保留原含义 |
| [原 18 项人效](regression/原18项专项复验.csv) | 18 项通过 | 原人效样例重新生成见证 |
| [原 39 项联合调度](regression/原39项联合专项复验.csv) | 39 项复核通过 | J01–J32 重新验表与反例，后续各项按表中口径复验 |
| [原借调专题](regression/原借调专题128条复核.csv) | 128 条通过 | 对原班表做完整性、指标与结果对照 |
| [V8.5 候选班表](复核/候选逐条复核.csv) | {new['records']} 条通过 | 5 组单日样例按原始输入逐段独立复核，并与[引擎复验](复核/当前引擎复验.csv)比较 |
| [V8.5 反向测试](复核/篡改拦截.csv) | {new['counterexamples']} 项通过 | 删除工序、错误人数、遗漏交底人员、越额和资质不符均被拦截 |

原版软件测试和业务条目有交叉，不能直接累加。V7 沿用原审计器的回放模式，未重新运行两项 300 秒单机长测。原浏览器结果和历史大规模求解耗时使用归档证据。此处复验历史班表，未重跑优化计时，未执行旧版浏览器测试。V8.6 的新增功能和现场签收均不包含在此表。

在完整源码树的调度引擎V8.6 目录，使用原项目 Python 运行 `python -B -X utf8 regress86.py`。运行需保留全部原模块和证据目录，机器需提供逻辑核 12 和 14。
"""
    if (OUT/'初次并发V84.txt').is_file():
        text+="\n## 首轮情况\n\n[初次同核并发日志](初次并发V84.txt)保留了公司范围求解在原 6 秒预算下返回 unknown 的记录。该结果触发 1 项失败，另有 2 项依赖班表的检查因无 rows 字段而报错。此轮没有形成合格的全套回归结果。随后将 V8.5 与 V8.4 的测试串行运行，原有代码、数据和 6 秒预算均未修改。[同预算复测](regression/V84.txt)的 34 项均通过。不能从这两轮推断任意机器均能在 6 秒内获得班表。\n"
    (OUT/'README.md').write_text(text,encoding='utf8',newline='\n')
    print('PASS',sum(counts.values()),checks,len(new['tests']),new['records'],len(before),flush=True)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    spec=importlib.util.spec_from_file_location('regression85',OLD/'regression85.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.TMP=OUT
    mod.OUT=OUT/'regression'
    mod.bind()
    trees=mod.TREES+['V84-借调测算',OLD.name]
    before=snapshot(trees,mod.IGNORE)
    print('Checking frozen tree',len(before),flush=True)
    try:
        # Do not run V8.5 checks on the core used by V8.4's six-second tests.
        new=check85([mod.V7,mod.V8,mod.V81,mod.V82,mod.V84,'V84-借调测算',OLD.name],mod.IGNORE)
        legacy(mod)
    finally:
        require(snapshot(trees,mod.IGNORE)==before,'原件发生变化')
    report(before,new)


if __name__=='__main__':
    main()
