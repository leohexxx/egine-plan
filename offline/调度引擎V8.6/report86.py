"""Self-contained, filterable business evidence report."""
from matrix86 import P,build,read,check
from html import escape
from collections import Counter
import json,re

def make():
    data=build()
    count=Counter(x['本轮结果'] for x in data)
    software=(P/'本轮测试.txt').read_text(encoding='utf-8')
    runs=int(re.search(r'Ran (\d+) tests',software).group(1))
    meta=json.loads((P/'回归/回归汇总.json').read_text(encoding='utf-8'))
    check(meta['unchanged'] and sum(meta['legacy_modules'].values())==801 and meta['V85']['records']==154,'回归')
    ui=json.loads((P/'甘特验收.json').read_text(encoding='utf8'))
    check(not ui['errors'] and len(ui['done'])==8,'甘特图')
    check(len(read('年修审计/反向核验.csv'))==9 and all(x['结论']=='拦截' for x in read('年修审计/反向核验.csv')),'反向校验')
    check(all(x['结果']=='通过' for x in read('年修审计/独立核算.csv')),'年修独立复核')
    rows=[]
    for x in data:
        n,scope,why,new,title,evidence=[escape(x[k]) for k in ['题号','本轮结果','原缺口分类','处理和剩余边界','业务口径','复核证据']]
        source=escape(x['原代码依据'])
        note=escape(x['原缺口说明'])
        test=escape(x['验收方法'])
        first=evidence.split(' / ')[0]
        rows.append(f'<details data-old="{why}" data-now="{scope}"><summary><b>{n}</b><strong>{title}</strong><small>{why}</small><span>{scope}</span></summary><article><p><b>原版情况</b>{note}</p><p><b>这次处理</b>{new}</p><p><b>核查方法</b>{test}</p><p><b>定位原代码</b>{source}</p><p><b>证据</b><a href="evidence/{first}">{evidence}</a></p></article></details>')
    def choices(k):
        return ''.join(f'<option value="{key}">{key} · {num}</option>' for key,num in Counter(x[k] for x in data).items())
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>V8.6 · 87 条业务复核</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f6f8;color:#18344b;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}main,header>div{max-width:1180px;margin:auto;padding:25px}header{background:#112f42;color:white}h1{font-size:27px;line-height:1.4;margin:10px 0}header small{color:#8bdfd3;letter-spacing:2px}a{color:#00726a;text-decoration:none}header a{color:white;border-bottom:1px solid #85dfd5;margin-right:18px}nav,section{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:18px}section>div{flex:1;background:white;border:1px solid #d6e1e7;border-radius:10px;padding:16px;min-width:155px}section b{color:#05776b;font-size:25px;display:block}small{font-size:13px;color:#526879}nav{position:sticky;top:0;background:#f2f6f8;padding:12px 0;z-index:2;align-items:center}button,input,select{border:1px solid #cbd9e1;color:inherit;border-radius:7px;background:white;font:inherit;padding:7px 13px}button,summary{cursor:pointer}input{flex:1}details{background:white;border:1px solid #d9e2ea;border-radius:9px;margin-bottom:7px}summary{display:grid;grid-template-columns:60px 1fr 215px 128px;align-items:center;gap:10px;padding:12px 18px}summary:hover{background:#eaf7f6}summary>b{color:#087c76}summary>span{font-size:13px;text-align:center;background:#e1f5ef;color:#086c5a;padding:3px 8px;border-radius:6px}details:not([data-now="样例已验证"]) summary>span{background:#fff1dc;color:#8c4a00}article{padding:0 25px 12px;background:#fbfdfe;overflow-wrap:anywhere}article b{display:inline-block;width:108px}details[open]{border-color:#59a8a4}strong{font-weight:550}p{margin:10px 0}details[open] summary{border-bottom:1px solid #d9e5ea}
@media(max-width:750px){main,header>div{padding:15px}summary{grid-template-columns:38px 1fr;gap:4px}summary small,summary span{grid-column:2}summary span{justify-self:start}nav{position:static}input,select{max-width:100%}article b{display:block}}
</style><header><div><small>智慧检修　/　V8.6　/　合成样例验收</small><h1>87 条业务要求逐项复核</h1>
<a href="V8.6年修甘特图.html">查看年修甘特图 ↗</a><a href="evidence/87条逐项处置.csv">87 条底表</a><a href="evidence/116条合并复核.csv">全部 116 条</a><a href="evidence/年修审计/逐段接班.csv">逐段接班</a></div></header>
<main><section>@@cards</section><p>44 条原部分覆盖和 43 条原模块复验均已核查。点开条目查看代码位置、试验与限制。选择原缺口分类可单看仅缺样例的 11 条。</p>
<small>本轮 @@runs 项自动化测试含原版缺口复现。原 116 条继承测试独立复验。年修 3 套候选复算通过，9 个篡改样例均被拦截。这里的“已验证”以列明的合成场景为限，未进行现场签收。</small>
<nav><select id="old" aria-label="原缺口"><option value="">原缺口 · 全部</option>@@old</select><select id="now" aria-label="结果"><option value="">本轮结果 · 全部</option>@@now</select><input id="q" type="search" placeholder="搜索题号、工序、交接等"><button id="more">全部展开</button><b id="total"></b></nav>
@@rows<script>
const $=s=>document.getElementById(s),all=Array.from(document.querySelectorAll('details'));let expanded=false;
function update(){let c=0;for(let row of all){let q=$('q').value.trim();row.hidden=!!(['old','now'].some(k=>$(k).value&&row.dataset[k]!==$(k).value)||(q&&(/^[0-9]+[ab]?$/.test(q)?row.querySelector('b').textContent!==q:!row.textContent.includes(q))));if(!row.hidden)c++} $('total').textContent=c+' / '+all.length}
document.addEventListener('input',update);$('more').onclick=()=>{expanded=!expanded;for(let row of all)row.open=expanded;$('more').textContent=expanded?'全部收起':'全部展开'};update()
</script></main></html>"""
    html=html.replace('@@rows','\n'.join(rows)).replace('@@runs',str(runs)).replace('@@old',choices('原缺口分类')).replace('@@now',choices('本轮结果'))
    cards=''.join(f'<div><b>{count[k]}</b>{k}</div>' for k in ('样例已验证','仍部分覆盖','待外部联调','历史交付复核'))
    (P.parent/'V8.6业务验收.html').write_text(html.replace('@@cards',cards),encoding='utf-8',newline='\n')

if __name__=='__main__':
    make()
