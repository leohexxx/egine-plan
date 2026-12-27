"""Reproduce fixed-window J100K cold, full replay and changed-link trials.

Serial runs, one CP-SAT worker, seed 113, 12 s per run, same Python process.
The elapsed and first valid plan times are solve-only, inclusive of the
solver's own audit. The second, external verification is not charged.
A positive time saving is meaningful only for comparable plan quality.
"""
import csv
from copy import deepcopy
from pathlib import Path

import joint84 as joint
import views84 as views

MODES = {'unit':'单位自平衡', 'local':'公司少借调', 'company':'公司统筹'}
EDGE = {'from':'精轧-03', 'end':'拆卸', 'to':'酸轧-12', 'start':'试验'}
HERE = Path(__file__).resolve().parent/'evidence'
BUDGET, SEED = 12, 113


def verify(data, result, mode, edges):
    """Verify original hard constraints, all extra arcs and loan restrictions."""
    views.require(result.get('status')=='feasible', f'{mode} 没有完整方案')
    views.require(result.get('scope')==mode, '作用范围不一致')
    views.require(result['signature']==joint.adaptive.fingerprint([data,mode,edges]),'输入签名不一致')
    checked = joint.audit(joint.Schedule(data,mode,edges), result['rows'], result['briefings'])
    z = views.check_joint(data,result,'unit' if mode=='unit' else 'company',edges)
    views.require(checked['people']==z['people'] and len(z['selected'])==100,'四机组统计不一致')
    valid = views.convert(data,deepcopy(result),mode,edges)
    viewed = views.compute(views.fixture(data),valid,mode)['metrics']
    views.require(viewed['work']==23640 and viewed['stop']==checked['finish'],'停机或工作量不一致')
    views.require(viewed['loans']==len(checked['loan_ids']),'借调人数不一致')
    return viewed


def exact(sol):
    return {(r['order'],r['step']):(r['begin'],r['finish'],tuple(sorted(
        (t,tuple(sorted(ids))) for t,ids in r['crew'].items()))) for r in sol['rows']}


def run(mode):
    data = joint.sample()
    original = views.read(HERE/(mode+'.json.gz'))
    views.require(original['source']==views.stamp(data),'历史输入来源错误')
    views.require(original['budget']==BUDGET and original['seed']==SEED,'基准预算或种子错误')
    verify(data,original,mode,[])
    old = exact(original)
    views.require(old['精轧-03','拆卸'][1] > old['酸轧-12','试验'][0],'该新搭接未触发原排程冲突')
    digest = views.stamp(original)
    out = []
    for edges in ([],[EDGE]):
        scene = '原清单与原搭接' if not edges else '新增精轧-03/拆卸→酸轧-12/试验'
        for warm in (False,True):
            views.require(original['signature']==joint.adaptive.fingerprint([data,mode,[]])
                          and views.stamp(original)==digest, '历史原件已变化')
            solution = joint.solve(data,scope=mode,seconds=BUDGET,seed=SEED,
                                   history=original if warm else None,edges=edges)
            m = verify(data,solution,mode,edges)
            views.require(views.stamp(original)==digest, '求解器改写了历史快照')
            wanted = ('rejected' if edges else 'replayed') if warm else 'cold'
            views.require(solution['memory']==wanted,'历史复用状态错误')
            if warm and not edges:
                views.require(original['rows']==solution['rows'] and
                              original['briefings']==solution['briefings'],'整表回放时原班表发生变化')
            timing = solution['elapsed']
            first = solution['trace'][0]['at']
            quality = (m['stop'],m['travel']+m['overtime'],m['people'])
            if not warm:
                base, early, base_quality = timing, first, quality
            change = 0 if not warm else round((1-timing/base)*100,2)
            faster = 0 if not warm else round((1-first/early)*100,2)
            label = ('整表复验回放' if not edges else '拒绝原案后参考旧分工重算') if warm else '冷启动'
            score = '同档' if quality==base_quality else '更优' if quality<base_quality else '更差'
            preserved = sum(old[k]==v for k,v in exact(solution).items())
            entry = {'模式':MODES[mode], '试验':scene, '方法':label, '历史状态':wanted,
                     '求解线程':1,'时间上限秒':BUDGET,'种子':SEED,'首个合格秒':first,'求解总秒':timing,
                     '首解用时节省百分比':faster,'总用时节省百分比':change,'相对本组冷启目标':score,
                     '复验结果':'通过','完成单数':m['count'],'原时刻原人员保留工序数':preserved,
                     '施工人数':m['people'],'跨单位人数':m['loans'],'累计停机台分':m['stop'],
                     '定修加班人分':m['overtime'],'转场人分':m['travel'],'交底人分':m['brief'],
                     '历史输入签名':original['signature'],'试验输入签名':solution['signature'],
                     '班表摘要':views.stamp([solution['rows'],solution['briefings']])}
            out.append(entry)
            print(MODES[mode],scene,label,first,timing,change,quality,score,preserved,flush=True)
    return out


if __name__ == '__main__':
    results = [entry for k in MODES for entry in run(k)]
    with (HERE/'历史复用.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer = csv.DictWriter(file,fieldnames=list(results[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(results)
