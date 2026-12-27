"""Build a self-contained, network-free comparison workspace from verified witnesses."""
import csv
import json
import sys
from pathlib import Path
from views84 import (HOME, ROOT, compute, load, history, isolated, convert, fixture,
                     stamp, read, save, finish_case, check_joint, require)
import tri84

E = HOME/'evidence'
DOC = HOME/'V8.4多机组联合排程.html'
NAMES = dict(isolated='各机组独排',unit='单位自平衡',direct='公司直接支援',
             local='公司少借调',company='公司统筹',fixed='只换人不调时',
             v81='V8.1 历史',v82='V8.2 历史')


def lock_witness(name, path, seconds=12):
    d = load()
    w = read(path)
    check_joint(d,w,'unit' if name=='unit' else 'company')
    selected = {k:w[k] for k in ('rows','briefings','elapsed','message','seed','scope','status','method','signature','trace','loan_ids','attempts','approved','optimality_proven') if k in w}
    selected.update(source=stamp(d),budget=seconds)
    save(E/(name+'.json.gz'),selected)


def fixed(data, result, seconds):
    sys.path.insert(0,str(ROOT/'调度引擎V8.2'))
    import joint_release82
    z=joint_release82.analyze(data, result, seconds=seconds, seed=113, scope='company')
    q=z['fixed']['result']
    q.update(elapsed=round(z['seconds'],3), message='锁定原自排工序时刻，在满足资格和原交底的前提下合并派工。')
    return q


def three(plus=False, real=False):
    case=tri84.sample(plus)
    if real:
        case['rules']['transfer']=[15,30,60]
        case.update(id='triTravel', title='三机组 · 含转场',
                    description='沿用 6 人名册和 8 张单。乙支援甲后返回，回程占用需单独检查。')
    case['variants']={k:tri84.solve(case,k) for k in ('isolated','unit','direct','company')}
    return finish_case(case)


def four():
    d=load()
    case=fixture(d)
    for name in ('isolated','unit','fixed','local','company'):
        raw=read(E/(name+'.json.gz'))
        require(raw.get('source')==stamp(d) or name=='isolated','四机组样例输入发生变化，请重新计算')
        case['variants'][name]=convert(d,raw,name)
    for k,v in history().items():
        case['variants'][k]=convert(d,v,k)
    return finish_case(case)


def payload():
    return dict(cases=[four(),three(),three(True),three(True,True)], labels=NAMES)


def render(data, live=False):
    source=(HOME/'screen.tpl').read_text(encoding='utf8')
    for tag,value in [('STYLE',(HOME/'theme.css').read_text(encoding='utf8')),
                      ('DATA',json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')),
                      ('LIVE',json.dumps(live)),('APP',(HOME/'ui.js').read_text(encoding='utf8'))]:
        source=source.replace('@@'+tag+'@@',value)
    return source


def tables(data):
    folder=E/'底表'
    folder.mkdir(parents=True,exist_ok=True)
    def write(title,head,rows):
        with (folder/(title+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            dst=csv.writer(f)
            dst.writerow(head.split())
            dst.writerows(rows)
    def variants():
        for c in data['cases']:
            for k,x in c['variants'].items():
                yield [c['title'],NAMES[k]],c,x
    write('公司对比','样本 方案 可执行 完整单量要求 施工去重 施工峰值 参与多机组 跨单位支援 去重冲突人数 未满岗位 施工人分 转场人分 交底人分 定修加班人分 累计停机台分 最晚复机分钟 联合跨度分钟',
          [a+['是' if x['executable'] else '否',m['count'],m['people'],m['peak'] if x['executable'] else None,m['cross'],
              m['loans'],len({e['worker'] for e in x['conflicts']}),m['holes'],m['work']]+
           ([m['travel'],m['brief'],m['overtime'],m['stop'],m['finish'],m['span']] if x['executable'] else [None]*6)
           for a,c,x in variants() for m in [x['metrics']]])
    write('机组对比','样本 方案 整体可执行 机组 计划号 停机分钟 截止分钟 预计复机分钟 停机时长 施工去重 施工人分 转场人分 加班人分 缺岗',
          [a+[x['executable'],p['unit'],p['plan'],p['begin'],p['begin']+p['window'],
              m['finish'] if x['executable'] else None,m['finish']-p['begin'] if x['executable'] else None,
              m['people'],m['work'],m['travel'] if x['executable'] else None,m['overtime'] if x['executable'] else None,m['holes']]
           for a,c,x in variants() for p in c['plans'] for m in [x['byPlan'][p['plan']]]])
    write('工序班表','样本 方案 整体可执行 计划号 委托单 工序 开始分钟 结束分钟 工种及工号',
          [a+[x['executable'],r['plan'],r['order'],r['step'],r['begin'],r['finish'],json.dumps(r['crew'],ensure_ascii=False)]
           for a,c,x in variants() for r in x['rows']])
    write('人员时间轴','样本 方案 整体可执行 工号 所属单位 计划号 任务 工序 类别 开始分钟 结束分钟 加班人分 跨单位 锁定日修',
          [a+[x['executable'],e['worker'],w[e['worker']],e.get('plan'),e['order'],e['step'],e['kind'],
              e['begin'],e['finish'],e['overtime'],e['borrow'],e.get('locked',False)]
           for a,c,x in variants() for w in [{i['id']:i['company'] for i in c['workers']}] for e in x['events']])
    write('冲突与缺口','样本 方案 工号 开始分钟 结束分钟 任务甲 任务乙 原因',
          [a+[e.get('worker'),e['begin'],e['finish'],e.get('a',e.get('order')),e.get('b'),
              e.get('reason') or '缺'+e['trade']+str(e['count'])+'人']
           for a,c,x in variants() for e in x['conflicts']+x['gaps']])


if __name__=='__main__':
    data=payload()
    tables(data)
    DOC.write_text(render(data),encoding='utf8',newline='\n')
    print('已生成', DOC, DOC.stat().st_size)
