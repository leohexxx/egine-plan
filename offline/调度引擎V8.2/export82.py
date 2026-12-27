"""Spreadsheet-safe exports and an offline roster report. Source files remain untouched."""
from html import escape
import json,csv
from pathlib import Path
from collections import Counter
import base82,adaptive
from run import export_csv
from bench import save
from efficiency82 import TITLES

MODES={'fixed':'固定工序时刻','retimed':'窗口内调时'}
USE={'work':'直接施工','briefing':'交底','prepare':'准备','transfer':'转场','wait':'明确待命','unassigned':'未分配'}
GROUP={'company':'公司','team':'班组','unit':'机组','plant':'厂部','trade':'工种','worker':'人员','shift':'班次'}


def safe(v):
    if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False)
    if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):return "'"+v
    return v


def table(path,header,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        tab=csv.writer(f)
        tab.writerow(header.split())
        for row in rows:tab.writerow(map(safe,row))


def grade_mix(data,choice):
    ws={w['id']:w for w in data['workers']}
    mins=Counter()
    for r in choice['rows']:
        for tr,crew in r['crew'].items():
            for w in crew:
                mins[w,'all']+=r['finish']-r['begin']
                if tr!=ws[w].get('main'):mins[w,'secondary']+=r['finish']-r['begin']
    return mins


SIM_HEADER='组别 种子 变更 本轮状态 名册 去重 峰值 实测停机 有效停机 跨度 加班人分 节约分钟 每增一人节时 目标 备注'


def trials(sim):
    for key,label in [('baseline','基准'),('resources','资源'),('staff','增员')]:
        for r in sim.get(key,[]):
            m=r.get('measured') or {}
            a=r.get('effective') or m
            yield [label,r.get('seed'),r.get('label','原配置'),r.get('status'),
                   a.get('available'),a.get('used'),a.get('peak'),m.get('finish'),a.get('finish'),
                   a.get('span'),a.get('overtime'),r.get('saved_minutes'),r.get('marginal_minutes_per_person'),
                   r.get('target_status'),r.get('reason') or r.get('selection')]


def export(folder,data,report):
    folder=Path(folder)
    folder.mkdir(exist_ok=False,parents=True)
    save(folder/'诊断.json.gz',report)
    for k,item in report['choices'].items():
        if 'utilization' not in item or 'duplicate_of' in item:continue
        code=folder/TITLES[k]
        code.mkdir()
        u=item['utilization']
        b=item['bounds']
        table(code/'工期与预警.csv','范围 单量 已排 理论单量上限 工作量人分 完成时间分钟 人力下界 综合下界 人力倍数 人力预警 综合倍数 综合预警 遗漏委托单',
            ([title,x.get('count'),x.get('scheduled'),x.get('max_orders'),x.get('work'),x.get('actual') if x.get('complete') else '未完成',
              x.get('labor'),x.get('combined'),*[x['alerts'][a].get(key) for a in ('labor','combined') for key in ('ratio','level')],x.get('missing')]
             for s,title in [('full','全部'),('required','必做及前置'),('selected','已排')] for x in [b[s]]))
        table(code/'时间去向.csv','人员 起始绝对分钟 结束绝对分钟 事件 依据 委托 工序 工种 班次 日历 夜间 净施工窗 原因',
              ([x.get('worker'),x.get('begin'),x.get('finish'),USE.get(x.get('kind'),x.get('kind')),
                *[x.get(key) for key in ('basis','order','step','trade','shift','calendar','night','net','reason')]] for x in u['segments']))
        table(code/'分层人效.csv','层级 名称 名册人数 施工去重 峰值 正常直接人分 净正常人分 整班百分比 净窗直接人分 净窗分母 净窗百分比 加班人分 夜间人分 分钟差',
             ([GROUP.get(s,s),name,*[g.get(x) for x in ('workers','used','peak','direct','gross','whole_pct','net_direct','net','net_pct','overtime','night','difference')]]
              for s,arr in u.get('groups',{}).items() for name,g in arr.items()))
        table(code/'时段汇总.csv','粒度 时段 名册 施工去重 峰值 正常施工人分 正常分母 整班百分比 净窗人分 净窗分母 净窗百分比 加班人分 夜间人分 分钟差',
             ([period,name,*[g.get(x) for x in ('workers','used','peak','direct','gross','whole_pct','net_direct','net','net_pct','overtime','night','difference')]]
              for period,arr in u.get('periods',{}).items() for name,g in arr.items()))
        sim=item.get('simulation')
        if sim:
            save(code/'场景试算.json',sim)
            table(code/'约束对照与人员曲线.csv',SIM_HEADER,trials(sim))
        rel=item.get('release') or {}
        for key,mode in MODES.items():
            if key not in rel:continue
            x=rel[key]
            export_csv(code/mode,adaptive.planned_reserves(data),x['result'],report['scope'],'time')
            who=release_list(data,x)
            table(code/(mode+'人员去留.csv'),'人员 主工种 已登记工种及等级 本次安排 原安排 新施工人分 兼工种人分',who)
    (folder/'人效诊断.html').write_bytes(render(data,report).encode('utf8'))


def release_list(data,x):
    mins=grade_mix(data,x['result'])
    keep=set(x['retained_ids'])
    free=set(x['release_ids'])
    inactive=set(x['original_unused_ids'])
    for w in sorted(data['workers'],key=lambda w:w['id']):
        wid=w['id']
        if wid not in keep|free:continue
        yield [wid,w.get('main','未维护'),json.dumps(w['trades'],ensure_ascii=False),
            '保留' if wid in keep else '可释放','原未派工' if wid in inactive else '原已派工',mins[wid,'all'],mins[wid,'secondary']]


STYLE="""
*{box-sizing:border-box}body{margin:0;color:#172c40;background:#eff3f7;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{width:min(1220px,94%);margin:30px auto}header{background:#112f40;padding:28px;color:white;border-radius:16px}
header p{margin-bottom:0;color:#e0f6f4}header span{letter-spacing:2px;color:#80dbc9;font-weight:600}
h1,h2,h3{margin:4px 0;line-height:1.4}p{margin:8px 0 16px}small{font-size:14px;color:#4e6577}
section{padding:22px;background:white;margin:16px 0;border:1px solid #d6e2e9;border-radius:14px}
.boxes{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:14px 0}
article{background:#f0f7f8;border-radius:10px;padding:14px}strong{display:block;font-size:27px;color:#00695d;margin-top:4px}
.scroll{overflow:auto;max-height:420px;margin:12px 0 16px}table{width:100%;border-spacing:0;white-space:nowrap;text-align:left}
td,th{border-bottom:1px solid #dce6ed;padding:9px 12px}th{background:#e5eff4;position:sticky;top:0;color:#213e50;font-size:14px}
tr:hover{background:#f1f8fa}details{padding:12px 2px;border-top:1px solid #dce6ed}summary{cursor:pointer;color:#0a615a;font-size:16px;font-weight:650}
input,select{padding:7px 10px;border-radius:6px;border:1px solid #accaD3;background:white;margin:6px;font:inherit;max-width:95%}
aside{background:#fff5e0;color:#784318;padding:12px;margin:12px 0;border-left:4px solid #ce8623}
.bar{height:12px;border-radius:5px;display:flex;overflow:hidden;margin:10px 0;background:#d4dee8}.bar span{display:block;background:#09796c}
a{color:#096960} @media(max-width:740px){.boxes{grid-template-columns:repeat(2,1fr)}section,header{padding:13px}strong{font-size:23px}}
"""
SCRIPT="""
for(let d of document.querySelectorAll('details.names')){
 const f=d.querySelector('input'),s=d.querySelector('select'),n=d.querySelector('b');
 function update(){let visible=0;for(let tr of d.querySelectorAll('tbody tr')){
 const c=tr.children,show=tr.textContent.toLowerCase().includes(f.value.trim().toLowerCase())&&
 (!s.value||c[3].textContent===s.value||c[3].textContent==='可释放'&&c[4].textContent===s.value);
 tr.hidden=!show;if(show)visible++} n.textContent=visible+' 人'}
 f.oninput=update;s.onchange=update;update();
}
"""


def show(v):
    return escape(str(v)) if v is not None else '待核'


def grid(head,rows):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+escape(s)+'</th>' for s in head.split())+'</tr></thead><tbody>'+''.join(
      '<tr>'+''.join('<td>'+show(v)+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def render(data,report):
    buf=['<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,"><title>检修人效诊断 · V8.2</title><style>'+STYLE+'</style><body><main>']
    label=' / '.join(str(p.get('plan','未命名')) for p in data.get('plans',[data]))
    kind={'synthetic':'合成试算','actual':'有现场证据的统计'}.get(report['source'],'计划班表')
    buf.append(f'<header><span>定年修排程　V8.2　·　{kind}</span><h1>{show(label)}　人效诊断</h1><p>按同一批委托单和原复机上限复核。仅供协调，无业务写入。</p></header>')
    for n in report['notices']+([report['reason']] if 'reason' in report else []):buf.append('<aside>'+show(n)+'</aside>')
    for k,item in report['choices'].items():
        title=TITLES[k]
        buf.append(f'<section><h2>{title}</h2>')
        if item.get('duplicate_of'):
            buf.append('<p>与主方案的工序、人员及交底完全相同，沿用主方案的分析结果。</p></section>')
            continue
        if item.get('reason'):buf.append('<aside>'+show(item['reason'])+'</aside>')
        if not item.get('utilization'):
            buf.append('</section>')
            continue
        b=item['bounds']
        u=item['utilization']
        sel=b['selected']
        full=b['full']
        buf.append('<div class="boxes">')
        for name,value in [('已排 / 全清单',f'{sel.get("count")} / {full.get("count")}'),('施工去重 / 名册',f'{show(u["used"])} / {show(u["workers"])}'),
                ('整班直接施工利用率',str(u['whole_pct'])+'%' if u['whole_pct'] is not None else '待核'),
                ('净施工窗利用率',str(u['net_pct'])+'%' if u['net_pct'] is not None else '待核')]:
            buf.append(f'<article><small>{name}</small><strong>{value}</strong></article>')
        buf.append('</div>')
        if not full['complete']:
            buf.append(f'<aside>全清单未完成。以下时间与减员仅适用于已排项目。按互斥关系计算的单量上限为 {show(full.get("max_orders"))}。</aside>')
        buf.append('<h3>工期与下界</h3><small>单位为分钟。联合计划按机组停机时长求和，另列整体跨度。倍数仅供复核，差距不能直接当成可节约时间。</small>')
        buf.append(grid('范围 单数 标准施工人分 完成时间 总跨度 人力下界 综合下界 人力倍数 综合倍数',(
            [name,s.get('count'),s.get('work'),s.get('actual') if s['complete'] else '未完成',s.get('span') if s['complete'] else '未完成',s.get('labor'),s.get('combined'),
             *[(f"{a['ratio']:.2f} × "+a['level'] if a.get('ratio') is not None else a['level']) for a in [s['alerts']['labor'],s['alerts']['combined']]]]
                for name,s in [('全部',full),('必做及前置',b['required']),('已排入',sel)])))
        buf.append('<h3>时间对账</h3><small>下表单位为人分钟。未分配不代表现场待命。夜间与加班可重叠，均不重复累加。</small>')
        buf.append(grid(' '.join(USE.values())+' 时间差 加班 夜间',[[*[u['totals'].get(n) for n in USE],u['difference'],u['overtime'],u['night']]]))
        buf.append(f'<p>施工峰值 {show(u["peak"])} 人。整班 {show(u["direct"])} / {show(u["gross"])}，净窗 {show(u["net_direct"])} / {show(u["net"])}。</p>')
        buf.append(grid('投入人时 平均并发 授权加班人分 原整班分母 调整后分母 调整前百分比 调整后百分比',[[u.get(s) for s in ('invested_hours','average_concurrent','authorized_overtime','gross_original','gross','original_pct','whole_pct')]]))
        for w in [*b.get('notes',[]),*u.get('warnings',[]),*u.get('errors',[])]:
            buf.append('<small>'+show(w)+'</small><br>')
        if item.get('trial_warning'):buf.append('<aside>'+show(item['trial_warning'])+'</aside>')
        rel=item.get('release') or {}
        if rel.get('reason'):buf.append('<aside>'+show(rel['reason'])+'</aside>')
        if 'fixed' in rel:
            buf.append('<h3>保持同一批单，能释放多少人？</h3>')
            buf.append(f'<p>试算口径为 {rel["roster"]} 人，其中原已参与 {rel["baseline_used"]} 人。原未派工与新增净释放分开列示。</p>')
            buf.append(grid('方式 需保留 原未派工 新增净释放 共可释放 可释放上限 证明 停机分钟 加班人分',(
                [name,x['retained'],x['original_unused'],x['net_new'],x['release'],x['release_ceiling'],
                '达到上限' if x['proven'] else '可行见证',x['result']['finish'],x['result']['overtime']]
                for key,name in MODES.items() if key in rel for x in [rel[key]])))
            if rel.get('outside_ids'):
                buf.append('<aside>另有 '+str(len(rel['outside_ids']))+' 人未列入可释放测算。部分时段不可用也可能被排除。编号 '+show('、'.join(rel['outside_ids']))+'</aside>')
            buf.append('<p>'+show(rel['note'])+'</p>')
            for key,mode in MODES.items():
                if key not in rel:continue
                x=rel[key]
                roster=list(release_list(data,x))
                buf.append(f'<details class="names"><summary>{mode} · 核查去留名单及派工</summary>')
                buf.append(f'<p>主工种以外的施工共 {sum(r[-1] for r in roster)} 人分钟。<a href="{title}/{mode}工序.csv">查看工序清单</a>　<a href="{title}/{mode}人员去留.csv">下载去留名单</a></p>')
                buf.append('<input type="search" aria-label="按编号或工种查找" placeholder="输入人员编号或工种"><select aria-label="去留筛选"><option value="">全部</option><option>可释放</option><option>保留</option><option value="原已派工">调整后退出</option><option value="原未派工">原来未派工且可释放</option></select><b></b>')
                buf.append(grid('编号 主工种 工种与等级 建议 调整前 施工人分 兼工种人分',roster)+'</details>')
        if item.get('simulation'):
            sim=item['simulation']
            buf.append('<h3>约束对照与增员曲线</h3>')
            buf.append(f'<p>试算状态 {show(sim.get("status"))}。<a href="{title}/场景试算.json">明细及班表</a>　<a href="{title}/约束对照与人员曲线.csv">分档对照表</a></p>')
            if sim.get('reason'):buf.append('<aside>'+show(sim['reason'])+'</aside>')
            if sim.get('baseline'):buf.append(grid(SIM_HEADER,trials(sim)))
        buf.append(f'<p><a href="{title}/工期与预警.csv">预警明细</a>　<a href="{title}/时间去向.csv">时间去向</a>　<a href="{title}/分层人效.csv">人员及各级统计</a>　<a href="{title}/时段汇总.csv">时段汇总</a></p></section>')
    return ''.join(buf)+'<script>'+SCRIPT+'</script></main></body></html>\n'
