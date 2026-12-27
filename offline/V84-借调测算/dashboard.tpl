<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>借调多少人更合适 · J100K</title>
<style>
*{box-sizing:border-box}body{font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif;background:#f2f5f8;color:#152f45;margin:0;font-variant-numeric:tabular-nums}
header{background:#142f43;color:white}header>div,main{max-width:1480px;padding:16px 3%;margin:auto}h1,h2,p{margin:0}h1{font-size:23px;font-weight:650}h2{font-size:16px}small,.sub{color:#587083;font-size:12px}header .sub{color:#b3cedd}button,select,input{font:inherit;background:#fff;border:1px solid #cfdae3;border-radius:7px;color:inherit;padding:7px 12px}button,select{cursor:pointer}button:hover,button.on{background:#e2f4f0;color:#006859;border-color:#69bfae}button.accent{background:#057d70;color:white;border-color:#057d70}button.accent:hover{background:#05655a}
.title,.bar,.tabs{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.grow{flex:1}.tag{color:#aff4df;background:#1d4a58;border-radius:6px;font-size:12px;padding:5px 10px}
.box{background:white;border:1px solid #dbe4ec;border-radius:12px;padding:16px;margin-bottom:14px}.grid{display:grid;grid-template-columns:1.1fr 1fr;gap:14px}
.choices{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin:14px 0 8px}.choices button{text-align:left;display:block;padding:12px;line-height:1.6}.choices strong{font-size:23px;font-weight:650}.choices span,.choices small{display:block}.choices small{font-size:12px;color:#48687c}
#chart{width:100%;margin:5px 0 0;display:block}
#chart text{font-size:12px;font-family:inherit;fill:#526b7f}#chart .value{fill:#0a6e64;font-weight:700}
#chart g[data-go]{cursor:pointer}#chart g:hover circle{fill:#e58040}
.tabs{gap:5px} .tabs button{padding:6px 10px;font-size:13px}
.wrap{overflow:auto;max-height:465px;margin:12px -16px 0}table{border-collapse:separate;border-spacing:0;width:100%;white-space:nowrap}td,th{padding:9px 11px;border-bottom:1px solid #e5ebf1;text-align:right}td:first-child,th:first-child{text-align:left;padding-left:16px}
th{top:0;position:sticky;background:#f0f5fa;font-size:12px;color:#4a6378;z-index:1}td button{font-size:12px;padding:4px 10px}td b{color:#027669}tr.sel td{background:#e5f6f2}tbody tr:hover{background:#f7fafc}#selection,.result{border-radius:8px;background:#edf7f5;color:#174f49;padding:11px 13px;margin:12px 0}#selection{min-height:77px}
#selection b{font-size:15px}.sub a{color:#057d70}summary{cursor:pointer;font-weight:600}details p{margin:8px 0}.price label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:#50697b}.price input{width:112px;font-size:14px}
#layer{position:fixed;inset:0;z-index:100;background:white}#layer .bar{background:#103447;color:white;padding:6px 12px;height:48px;flex-wrap:nowrap;overflow:auto;white-space:nowrap}#layer button{color:#16374e;padding:5px 10px}iframe{border:0;width:100%;height:calc(100% - 48px);display:block}
#baseline{max-width:215px}#selected{min-width:210px;max-width:100%}#how{margin-top:8px}.hint{font-size:13px;line-height:1.7}#limit{width:92px}
@media(max-width:980px){.grid{grid-template-columns:1fr;gap:0}.box{padding:12px}.wrap{margin:8px -12px 0}.choices button{padding:7px}.choices strong{font-size:20px}header>div,main{padding:12px}.choices{gap:4px}}
</style></head><body>
<header><div class="title"><div><h1>借调多少人更合适？</h1><div class="sub">智慧检修　/　V8.4 借调专题　·　固定窗口和委托单</div></div><div class="grow"></div><span>4 台机组　100 单　500 道工序　180 人名册</span><span class="tag">J100K　合成样例</span></div></header>
<main><div class="grid">
<section class="box"><div class="title"><h2>按实际借调人数看工期</h2><div class="grow"></div><small>累计停机 · 台小时，越低越好</small></div>
<svg id="chart" viewBox="0 0 600 205"></svg>
<div class="hint">从单位自平衡的 31 台小时起，借 6 人可省 5.5 台小时。多借 9 人再省 1.5 台小时，四台机组都达到工序路径下限。两案最晚都在 19:30 复机。</div><small>点圆点查看方案。曲线保留各借调限额内工期最短的已验候选，平台段仅表示当前找到的结果。</small></section>
<section class="box"><div class="bar"><h2>按现场目标选方案</h2><div class="grow"></div><small>点击卡片切换</small></div>
<div class="choices" id="choices"></div><div id="selection"></div>
<div class="bar"><label>对照 <select id="baseline"></select></label><div class="grow"></div><button id="show" class="accent">打开两套甘特图 ↗</button></div></section></div>
<section class="box">
<div class="bar"><h2>班表对比</h2><div class="tabs" id="tabs"></div><div class="grow"></div><button id="download">导出本表 CSV</button></div>
<div class="sub" id="how"></div>
<div class="wrap"><table><thead><tr id="cols"></tr></thead><tbody id="table"></tbody></table></div>
</section>
<details class="box" id="cost"><summary>按现场单价试算　·　从已验候选中找费用最低的方案</summary>
<p class="sub">单位为元。只填要比较的增量成本，空白按零计。停机价值可按机组分别填写。加班填额外溢价，转场只填额外损失，避免重复计费。借调协调费按不同人员各计一次。</p>
<div class="bar price" id="rates"></div>
<div class="bar" style="margin-top:12px"><label>借调上限 <input id="limit" type="number" min="0" max="180" step="1" value="180"></label><label>累计停机上限 <select id="hours"><option value="40">不限</option><option>24</option><option>24.5</option><option>25.5</option><option>27.5</option><option>31</option></select></label><button id="calc" class="accent">测算费用</button><button id="reset">清空</button></div><div class="result" id="estimate">未预设停机损失或人工单价。填入现场单价后试算。</div></details>
<details class="box"><summary>104 人是怎么来的？如何复核这次试验？</summary>
<p>原“少借调”仅在酸轧、镀锌的三级焊工岗位开放 2 个外借名额。“公司统筹”允许三种工种跨全部机组，借调只有局部代价。原方案有 104 人曾为外单位施工，合计 256 段、176 人时，同时跨单位施工最多 33 人。同一人同一时刻在多台机组施工会被判冲突。</p>
<p>本次从 0 到 180 设 19 档上限，所有机组、工种规则一致。每档 3 个固定种子、单核、每次 20 秒预算，按工期择优。人员再分配、锁定工期补测、原方案和交底时刻锁定对照另列。同期实际施工始终 394 人时，锁定日修仍占用人员，其 50 人时加班不计入本表。</p>
<p>机组窗口依次从 08:00、10:00、12:00、14:00 开始，各 10 小时。按交付、交底、工序搭接和试车推算，最快分别为 6、5.5、7、5.5 小时。15 人是本次达到 24 台小时的最少实借记录，尚未证明人数下界。更高上限允许继续使用原较低档的方案。</p>
<p>甘特图内可查看工序、工号、全天任务和跨单位明细。统计按合成工号去重，跨单位与跨机组分别统计。所有试算均未修改业务系统。</p></details></main>
<section id="layer" hidden><div class="bar"><button id="back">← 返回借调对比</button><strong id="which"></strong></div><iframe title="借调方案甘特图"></iframe></section>
<script>
const db=@@CASES@@,blob=@@BLOB@@,template='@@FRAME@@';

const $=id=>document.getElementById(id), by=Object.fromEntries(db.cases.map(x=>[x.id,x])), h=m=>m/60,
fmt=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0'), hr=s=>String(s).padStart(2,'0'),
rec='target-018-balanced',few='Ccap-008-227',small='Ccap-002-227',low='target-024-labor',light='Rcap-032-349';
const tags={unit:'原单位自排',company:'原公司统筹',fixed:'原只换人',local:'原少借调',Runit:'单位重配',lean:'原时刻减工时',labor:'原时刻减人数',balanced:'原时刻压借调',[rec]:'工期优先',[few]:'少量支援',[small]:'两人支援',[low]:'精简人数',[light]:'减少加班'};
const name=x=>tags[x.id]||x.id, title=x=>name(x)+' · 借 '+x.loans+' 人',prefix=x=>x.id.startsWith('cap-')?'初排':x.kind;
const lists={'关键方案':['unit','Runit',small,few,rec,low,light,'company','local','balanced'],'锁定原工序时刻':['company','balanced','lean','labor'],'19 档重配':db.tiers,'57 次独立试算':db.cases.filter(x=>x.kind==='独立试算').map(x=>x.id),'全部记录':db.cases.slice().sort((a,b)=>a.loans-b.loans||a.stop-b.stop).map(x=>x.id)};
const explains=['同批 100 单完成，施工去重含借调人员。跨单位支援使用全公司唯一工号。两人支援开放所有机组工种，与原少借调范围不同。','500 道工序、12 场交底的起止时刻完全一致。只变更人员及对应交底名单。','每档独立试算后选一套，在该档上限内优化用工。未沿用低档班表，放宽上限后实借可能下降，独立搜索结果也可能变差。','统一单核、20 秒预算、种子 113 / 227 / 349。每行展示一次独立排程，未做后续重配。','包含归档、独立试算、人员重配与补测。相同班表可能被不同试验复现。上限为试验输入，实借为该班表实际使用的人数。'];
let chosen=rec,tab=0,rows=[],full=[];
const headers=['候选','上限','实借','借调峰值','投入人数','施工峰值','累计台时','最晚复机','转场人时','加班人时','酸轧','镀锌','精轧','卷取','查看'];
const order=['company','unit','Runit',few,small,'local',rec,low,light,...Object.keys(by)];
$('baseline').innerHTML=[...new Set(order)].map(id=>`<option value="${id}">${title(by[id])}</option>`).join('');
$('cols').innerHTML=headers.map(s=>`<th>${s}</th>`).join('');
function chart(){
 let line='',pts='',grid='';
 const X=n=>45+28*n,Y=t=>20+(31-t)*20;
 for(const t of [31,29,27,25,24])grid+=`<text x="33" y="${Y(t)+4}" text-anchor="end">${t}</text><path d="M45 ${Y(t)}H554" stroke="${t===24?'#53a997':'#dce5eb'}" stroke-dasharray="${t===24?'5 4':'0'}"/>`;
 for(const k of db.curve){
  let o=by[k],n=o.loans,t=h(o.stop),x=X(n),y=Y(t);
  line+=n===0?`M${x} ${y}`:` H${x} V${y}`;
  pts+=`<g data-go="${o.id}"><title>借 ${n} 人 · ${t} 台时</title><circle cx="${x}" cy="${y}" r="${by[chosen].loans===n?7:5}" stroke="white" stroke-width="2" fill="${by[chosen].loans===n?'#e28336':'#008879'}"/><text text-anchor="middle" class="value" x="${x+(n===0?15:n===14?-22:n===15?16:14)}" y="${y-9}">${t}</text><text x="${x}" y="182" text-anchor="middle">${n}</text></g>`;
 }
 $('chart').innerHTML=grid+`<path d="${line} H554 V160 H45Z" fill="#028d7910"/><path d="${line} H554" fill="none" stroke="#098271" stroke-width="2.7"/>${pts}<text x="554" y="182" text-anchor="end">实借人数</text>`
}
function paint(){
 const x=by[chosen];
 $('choices').innerHTML=[[few,'尽量少协调'],[rec,'尽早复机'],[low,'少投入人员']].map(([id,t])=>`<button class="${id===chosen?'on':''}" data-go="${id}"><span>${t}</span><strong>借 ${by[id].loans} 人</strong><small>${h(by[id].stop)} 台时 · 投入 ${by[id].people} 人</small></button>`).join('');
 $('selection').innerHTML=`<b>${title(x)}</b>　施工 ${x.people} 人　同时支援最多 ${x.loanPeak} 人<br><span class="hint">最晚 ${fmt(x.finish)} 复机　转场 ${h(x.travel)} 人时　加班 ${h(x.overtime)} 人时</span>`;
 $('tabs').innerHTML=Object.keys(lists).map((k,i)=>`<button data-tab="${i}" class="${i===tab?'on':''}">${k}</button>`).join('');
 $('how').textContent=explains[tab];rows=Object.values(lists)[tab].map(id=>by[id]);
 full=rows.map(r=>[name(r),r.cap??'—',r.loans,r.loanPeak,r.people,r.peak,h(r.stop),fmt(r.finish),h(r.travel),h(r.overtime),...r.times.map(fmt)]);
 $('table').innerHTML=full.map((r,i)=>`<tr data-go="${rows[i].id}" class="${chosen===rows[i].id?'sel':''}">${r.map((v,j)=>`<td>${j===2?'<b>'+v+'</b>':v}</td>`).join('')}<td><button data-open="${rows[i].id}">甘特图</button></td></tr>`).join('');chart()
}
const rateLabels=['酸轧 / 台时','镀锌 / 台时','精轧 / 台时','卷取 / 台时','转场 / 人时','加班 / 人时','投入 / 人','协调 / 借调人'];
$('rates').innerHTML=rateLabels.map((s,i)=>`<label>${s}<input id="r${i}" type="number" min="0" step="any" placeholder="未填"></label>`).join('');
$('calc').onclick=()=>{
 const q=rateLabels.map((_,i)=>Number($('r'+i).value)),lim=+$('limit').value, result=$('estimate');
 if(q.some(v=>v<0||!Number.isFinite(v))||!q.some(Boolean)||lim<0||lim>180||!Number.isInteger(lim)||!$('limit').value){result.textContent='请至少填一个正单价，并将人数上限填为 0 至 180 的整数。';return}
 const fits=db.cases.filter(x=>x.loans<=lim&&h(x.stop)<=+$('hours').value);
 if(!fits.length){result.textContent='现有候选中未找到符合这两个上限的方案。';return}
 const cost=o=>[...o.times.map((t,i)=>h(t)-8-2*i),h(o.travel),h(o.overtime),o.people,o.loans].reduce((a,v,i)=>a+q[i]*v,0);
 const best=fits.sort((a,b)=>cost(a)-cost(b)||a.stop-b.stop||a.loans-b.loans)[0];
 const fmtMoney=n=>n.toLocaleString('zh-CN',{maximumFractionDigits:2});
 const diff=cost(by[$('baseline').value])-cost(best);
 result.innerHTML=`已核对 ${fits.length} 条记录。最低估算费用 <b>${fmtMoney(cost(best))} 元</b>，较选定对照${diff>=0?'减少':'增加'} ${fmtMoney(Math.abs(diff))} 元。 <button data-open="${best.id}">查看 ${title(best)} ↗</button>`;
 chosen=best.id;paint()
};
$('reset').onclick=()=>{for(const el of $('rates').querySelectorAll('input'))el.value='';$('limit').value=180;$('hours').value=40;$('estimate').textContent='已清空现场单价。'};
document.addEventListener('input',e=>{if(e.target.closest('#cost')||e.target.id==='baseline')$('estimate').textContent='参数已变化，请重新测算。'});
$('download').onclick=()=>{
 const data=[headers.slice(0,-1).concat(['试验编号','类别']),...full.map((r,i)=>r.concat([rows[i].id,rows[i].kind]))];
 const link=document.createElement('a');link.href=URL.createObjectURL(new Blob(['\uFEFF'+data.map(row=>row.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
 link.download=Object.keys(lists)[tab]+'.csv';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000)
};
const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
async function unpack(key){
 const stream=new Blob([bytes(blob[key])]).stream().pipeThrough(new DecompressionStream('gzip'));
 return new Response(stream).json()
}
async function openCharts(b){
 const a=$('baseline').value;
 try{
  const c=await unpack('fixture'),labels={isolated:'各机组独排'};
  for(const k of new Set([a,b,'isolated'])){c.variants[k]=await unpack(k);if(k!=='isolated')labels[k]=title(by[k])}
  const body=new TextDecoder().decode(bytes(template)).replace('"PAYLOAD"',()=>JSON.stringify({cases:[c],labels,left:a,right:b}).replaceAll('<','\\u003c'));
  $('which').textContent=title(by[a])+'　→　'+title(by[b])+(a===b?'　（当前对照与候选相同）':'');
  document.querySelector('iframe').srcdoc=body;$('layer').hidden=false;document.body.style.overflow='hidden';
 }catch(e){alert('请使用支持压缩数据读取的新版 Edge 或 Chrome。'+e.message)}
}
$('show').onclick=()=>openCharts(chosen);
$('back').onclick=()=>{$('layer').hidden=true;document.body.style.overflow='';document.querySelector('iframe').srcdoc=''};
document.addEventListener('click',e=>{
 let k=e.target.closest('[data-open]');if(k){chosen=k.dataset.open;paint();openCharts(chosen);return}
 k=e.target.closest('[data-go]');if(k){chosen=k.dataset.go;paint();return}
 k=e.target.closest('[data-tab]');if(k){tab=+k.dataset.tab;paint();document.querySelector('.wrap').scrollTop=0}
});
paint();
</script></body></html>
