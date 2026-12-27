"""Generate an offline, filterable paired-results report and sample rosters from verified runs."""
from pathlib import Path
from html import escape
import json
from tempfile import TemporaryDirectory
from analyse81 import NAMES,ACTIONS,LABELS,E,RUNS,HOME,read,fmt,text_methods,get,mid,tallies,require,material

ROOT=HOME
SAMPLES=ROOT/'班表示例'
PAGE=ROOT/'V8.1对照报告.html'
NARRATIVE={
    'pack':'先按工种与等级分配可用时段，再落实到个人并复核。保留遗传搜索、邻域修复和整数模型精修。',
    'compact':'比较单位自排和公司派工，成组移动互相干涉或同时卡住复机的工序。',
    'focus':'把未排的优先项目与必要前置一起试排，保留独立派工机会。',
    'wide':'先用遗传与自适应邻域搜索争取排全，再用 CP-SAT、MILP 和末端调时压工期。',
    'joint':'保留 V8 的联合计划混合搜索。',
    'short':'保留 V8 的短班混合搜索。'}
CAUSE={
    ('S150',113):'3 对互斥单选法不同，原版少 1 张允许延期单。单独插单会碰到人员或前置约束。',
    ('J30',113):'两台机组各晚复机 30 分钟，前移受互斥与转场限制。',
    ('J30',227):'停机相同。少加班的收益未抵消转场、换人、借调和负荷差异等成本，合计多 130 分。',
    ('J30',409):'三张并列末单被互斥和人员重叠卡住，单独移动一张无效。',
    ('J100K',113):'缺连续 60 分钟的三级焊工，原版补进低一级的项目，漏掉优先单镀锌-18。',
    ('J100K',227):'镀锌-10 看似能插入，但两人转场与原任务冲突，原交底也不覆盖。',
    ('J100K',409):'两份班表各 99 单。原版分配三级焊工的顺序导致漏掉镀锌-18。',
    ('J500',113):'镀锌-92 卡住一台机组复机。保留人员并移动三道工序即可缩短 30 分钟。'}


def tables(d):
    from run import export_csv
    for g in d['groups']:
        if g['published']!='负' and not (g['seed']==113 and g['case'] in ('S500','S1000','J1000')):continue
        if not g['hours']:continue
        c,s=g['case'],g['seed']
        r=get('v81','cold',c,s)
        yield c,s,r


def roster(folder,d):
    from run import export_csv
    for c,s,r in tables(d):
        dest=folder/(c+'-'+str(s))
        dest.mkdir(parents=True,exist_ok=True)
        data=material(c)
        for k,title in [('primary','主方案'),('balanced','平衡方案')]:
            if k=='balanced' and r['duplicate']:continue
            export_csv(dest/title,data,r[k],r['scope'],r['objective'])


STYLE="""
*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:#17293b;font:15px/1.65 system-ui,'Microsoft YaHei',sans-serif;font-variant-numeric:tabular-nums}main,header>div{width:min(1320px,94%);margin:auto}
header{padding:34px 0 30px;background:#102940;color:white}header p{color:#bdd2dd;margin:6px 0}
header small{font-weight:700;letter-spacing:2px;color:#8adeca}h1{font-size:clamp(25px,4vw,39px);margin:6px 0;line-height:1.35}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:20px 0}
article,section{background:white;border:1px solid #dde3ea;border-radius:10px;padding:20px;margin-bottom:18px}
article{margin:0;padding:14px 18px}article strong{font-size:clamp(20px,2vw,30px);display:block;margin:5px 0;color:#0f634f}
article span,small,section p{color:#516477}h2{font-size:21px;margin:0}h3{font-size:17px;margin:14px 0 4px}
a{color:#0d6368;text-underline-offset:3px}p{margin:6px 0 14px}nav{display:flex;flex-wrap:wrap;gap:13px;margin-bottom:17px}
button,select{border:1px solid #c9d3de;border-radius:6px;background:#fff;color:#142c43;font:inherit;cursor:pointer;padding:6px 12px}
button:hover,button[aria-pressed=true]{color:white;background:#135a61;border-color:#135a61}
.scroll{overflow:auto;max-height:67vh;border:1px solid #e3eaf0;border-radius:8px}
table{border-collapse:separate;border-spacing:0;white-space:nowrap;width:100%;text-align:left;font-size:14px}
td,th{padding:9px 12px;border-bottom:1px solid #e8edf3}th{position:sticky;top:0;background:#e9eff4;font-size:13px;font-weight:600}
td:first-child{font-weight:600}tbody tr:nth-child(even){background:#f8fafc}tbody tr:hover{background:#eaf3f9}
b{font-weight:600}i{font-style:normal;background:#e7edf2;border-radius:5px;padding:3px 9px}
.w{color:#045441;background:#d6f4e7}.l{color:#9b301d;background:#ffe5dc}
details summary{cursor:pointer;color:#18576a;font-weight:600}details div{width:min(420px,70vw);white-space:normal;margin:8px 0}
.tools{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:14px 0}
@media(max-width:760px){.cards{grid-template-columns:repeat(2,1fr)}article,section{padding:12px}button{padding:5px 8px}}
@media print{.scroll{max-height:none;overflow:visible}table{font-size:9pt;white-space:normal}button,.tools{display:none}td,th{padding:3px}header{background:white;color:#11263c}}
"""
SCRIPT="""
const box=document.querySelector('#main'), rows=[...box.querySelectorAll('tbody tr')];
let field='result', mode='all';
function redraw(){
 const tally={'胜':0,'平':0,'负':0,'无对照':0};
 for (const r of rows){
   const v=r.dataset[field], active=mode==='all'||(mode==='lost'&&r.dataset.loss==='1')||
      (mode==='large'&&r.dataset.large==='1')||(mode==='hours'&&r.dataset.hours==='1')||
      (mode==='regress'&&v==='负');
   r.hidden=!active;
   if(active)tally[v]++;
   const cell=r.querySelector('i');
   cell.innerText=v;cell.className=v==='胜'?'w':v==='负'?'l':'';
   r.querySelector('.baseline').textContent=r.dataset['base'+field];
 }
 document.querySelector('#score').textContent=Object.entries(tally).map(([k,v])=>v+' '+k).join('  ·  ');
}
for(const el of document.querySelectorAll('[data-filter]')){
 el.onclick=()=>{mode=el.dataset.filter; for(const btn of document.querySelectorAll('[data-filter]'))btn.setAttribute('aria-pressed',btn===el); redraw()};
}
document.querySelector('#which').onchange=e=>{field=e.target.value;redraw()};
redraw();
"""


def tag(z):
    return '<i class="'+{'胜':'w','负':'l'}.get(z,'')+'">'+escape(z)+'</i>'


def row(xs,attrs=''):
    return '<tr '+attrs+'>'+''.join('<td>'+str(x)+'</td>' for x in xs)+'</tr>'


def table(head,lines,label=''):
    return '<div class="scroll"><table id="'+label+'"><thead><tr>'+''.join('<th>'+a+'</th>' for a in head.split())+'</tr></thead><tbody>'+''.join(lines)+'</tbody></table></div>'


def score(vs):
    return f'{vs[0]} 胜 {vs[1]} 平 {vs[2]} 负'+(f' {vs[3]} 无对照' if vs[3] else '')


def num(n):
    return '—' if n is None else f'{n:.3f}'


def diff(x):
    return f'{x:+}' if x else ('—' if x is None else '0')


def primary(g):
    c,s=g['case'],g['seed']
    a,b=g['v8'],g['v81']
    cause=CAUSE.get((c,s),'')
    require(bool(cause)==(g['published']=='负'),(c,s))
    attrs=f'data-loss="{int(bool(cause))}" data-hours="{int(g["hours"])}" data-large="{int(g["orders"]>=500)}"'
    for key,z in [('result',a['rank']),('vs_fixed',g['ref']),('vs_original',g['original']['rank']),('vs_fresh',g['fresh'])]:
        attrs+=f' data-{key}="{g[key]}" data-base{key}="{fmt(z)}"'
    route=g['decision']['route']
    note=NARRATIVE.get(route,'')
    link=f'<a href="班表示例/{c}-{s}/主方案委托单.csv">查班表</a>' if (cause or c in ('S500','J1000','S1000') and s==113) and g['hours'] else ''
    details=f'<details><summary>{g["route"]}</summary><div>{cause} {note}<br>上一轮参照 {text_methods(g["old_winners"])}<br>本轮参照 {text_methods(g["winners"])}<br>{link}</div></details>'
    return row([f'{c} · {s}',g['budget'],tag(g['result']),'<span class="baseline">'+fmt(a['rank'])+'</span>',
                 fmt(b['rank']),diff(g['delta']),details,'已核' if g['hours'] else '缺参数',
                 num(a['total']),num(b['total'])],attrs)


def page(d):
    gs=d['groups']
    def card(title,value,tip):
        return f'<article>{title}<strong>{value}</strong><span>{tip}</span></article>'
    ps=d['memory']['v81']
    rep=d['repeat_stats']['v81']['repeat']
    changes=[x for x in ps if x['tag']=='change']
    probes=[x for x in changes if x['action']=='probe']
    html=['<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,"><title>定年修排程 · V8.1 对照试验</title><style>'+STYLE+'</style><body>']
    html.append('<header><div><small>钢铁检修 · 离线对照试验</small><h1>换一种排法，哪些机组受益？</h1><p>V8.1 自适应选路与原版 V8 同机复跑。模拟人员和工单，结果供试算。</p></div></header><main>')
    html+=['<div class="cards">',card('主赛 30 组',score(d['totals']['result']),'与同轮 V8 比较'),
       card('原先失分的 8 组',score(d['losses']['vs_fixed']),'与当时胜出的分数比较'),
       card('500 单及以上',score(d['scale']),'与同轮 V8 比较'),
       card('同一输入再次排程',num(rep['warm_total'])+' 秒','30 组复核返回耗时中位数'),'</div>']
    html.append('<nav><a href="#compare">主赛明细</a><a href="#memory">历史排程</a><a href="#extra">补充验证</a><a href="八组失分复盘.md">八组失分复盘</a><a href="evidence/30组主赛.csv">下载主表</a><a href="evidence/历史复用.csv">下载记忆表</a></nav>')
    html.append('<section id="compare"><h2>同一份输入，比较最终排班</h2><p>成绩从左至右依次为优先实施单数、允许延期单数、停机分钟、软代价。按顺序比，前两项越多越好，后两项越少越好。必做单和必要前置须先排齐。多机组按各机组停机时长求和。</p>')
    html.append('<div class="tools"><label>对照对象 <select id="which"><option value="result">本轮 V8</option><option value="vs_fixed">原失分参照</option><option value="vs_original">上一轮 V8</option><option value="vs_fresh">本轮重跑优胜算法</option></select></label>')
    for k,t in [('all','全部'),('lost','原来输的 8 组'),('large','500 单及以上'),('hours','已核工时'),('regress','仍落后')]:
        html.append(f'<button data-filter="{k}" aria-pressed="{"true" if k=="all" else "false"}">{t}</button>')
    html.append('<b id="score"></b></div>')
    html.append(table('样本·种子 限时秒 结果 对照成绩 V8.1成绩 增单 选路与原因 工时 V8返回秒 新返回秒',(primary(g) for g in gs),'main'))
    html.append('<p>展开选路可看失分原因和策略。增单与返回耗时始终按本轮 V8 和 V8.1 比较。T02 缺少个人工时参数，只作为模型测试。</p></section>')
    html.append('<section id="memory"><h2>复用旧排班能省多少时间？</h2>')
    html.append(f'<p>完全相同的输入复核后，{rep["identical"]}/30 份班表与各自原班表相同。冷排返回中位数 {num(rep["cold_total"])} 秒，复核返回中位数 {num(rep["warm_total"])} 秒。逐对返回倍速的中位数为 {rep["runtime_ratio"]:.1f} 倍。已变更的 23 组中有 {len(probes)} 组尝试局部修复，其余重算。</p>')
    html.append('<p>下表都与同一版本、同一变更后输入的无档重算对比。返回包含读档和复核。共同目标取双方最终成绩中较弱的一档，比较各自第一次达到它的耗时。空白或横线表示无数据。</p>')
    html.append(table('样本·种子 处理 直接影响 波及单数 试修复用 末案沿用 结果 冷排首案秒 带档首案秒 冷到同档秒 带档同档秒 决策依据',(
        row([x['case']+' · '+str(x['seed']),ACTIONS.get(x['action'],'—'),x['direct'] if x['direct'] is not None else '—',
             x['affected'] if x['affected'] is not None else '—',x['reused'],x['kept'] if x['kept'] is not None else '—',
             tag(x['result']),num(x['cold_first']),num(x['warm_first']),num(x['cold_target']),num(x['warm_target']),
             escape(x['reason'] or '')]) for x in changes),'mem'))
    html.append('</section><section id="extra"><h2>补充验证</h2><h3>三份额外扰动</h3><p>分别缩短一台机组窗口、更改重点保障机组、调整 8 人可用时段。与主赛同源，单独报告。</p>')
    html.append(table('样本 秒限 对照 V8.1 结果', (row([r['case'],r['budget'],fmt(r['v8']['rank']),fmt(r['v81']['rank']),tag(r['result'])]) for r in d['all_runs'] if r['tag']=='hold'),'hold'))
    html.append('<h3>150 单与 400 单日班</h3><p>同一次 300 秒求解在 60 秒、300 秒各取一次已通过复核的最好成绩。</p>')
    html.append(table('样本 秒点 对照 V8.1 结果',(row([x['case'],x['budget'],fmt(x['v8'].get('rank')),fmt(x['v81'].get('rank')),tag(x['result'])]) for x in d['days']),'day'))
    html.append('</section><section><h2>如何看待这些数字</h2><p>两版各跑 110 次，旧优胜算法另跑 69 次，补充日班 4 次。处理器为 Ryzen 7 8845HS，固定逻辑核 6，单线程、串行。取时限内通过复核的最优记录。旧优胜算法沿用原实验的提交计时，其外层复评分在提交后进行。</p><p>这些策略针对已知失分案例设计。多次种子来自相同样本，不能视为相互独立的现场检修。完整复用只能还原已验班表，不能证明全局最优。</p></section>')
    return ''.join(html)+'<script>'+SCRIPT+'</script></main></body></html>\n'


def check(d):
    require(PAGE.read_bytes()==page(d).encode('utf8'),'HTML')
    with TemporaryDirectory() as td:
        dest=Path(td)
        roster(dest,d)
        for p in dest.rglob('*'):
            if p.is_file():
                require(p.read_bytes()==(SAMPLES/p.relative_to(dest)).read_bytes(),p.name)


if __name__=='__main__':
    d=read(E/'metrics.json')
    PAGE.write_bytes(page(d).encode('utf8'))
    roster(SAMPLES,d)
    check(d)
    print('PASS report and sample rosters')
