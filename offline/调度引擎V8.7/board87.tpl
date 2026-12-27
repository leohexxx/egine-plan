<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>定年修 · 联合调度 V8.7</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f7;color:#18344b;font:14px/1.55 "Microsoft YaHei",system-ui;font-variant-numeric:tabular-nums}main,nav{max-width:1240px;margin:auto;padding:0 26px}header{background:#102e40;color:#fff}nav,.row{display:flex;align-items:center;gap:14px;flex-wrap:wrap}nav{min-height:61px}nav b{letter-spacing:1px}nav span{color:#83dfd3;font-size:13px}.push{margin-left:auto}a{color:#086961;text-underline-offset:4px}nav a{color:white}main{padding-bottom:40px}h1{font-size:24px;margin:22px 0 4px}h2{font-size:17px;margin:0}p{margin:7px 0;color:#536c7d}small{color:#50677b}button,select{cursor:pointer;background:#fff;color:#26485f;border:1px solid #c9d6df;border-radius:6px;padding:7px 13px;font:inherit}button:hover,select:hover{border-color:#148576}button[aria-pressed=true]{background:#116960;color:white;border-color:transparent}button:focus-visible,select:focus-visible{outline:3px solid #e48630}article{background:white;border:1px solid #dce3e8;border-radius:10px;margin-top:13px;padding:17px 20px}.row{gap:11px}.hint{padding:10px 16px;background:#fff2df;border-left:4px solid #d88429;border-radius:5px;margin:14px 0;color:#854811}
.kpis{display:grid;grid-template-columns:repeat(6,1fr);gap:1px;background:#dce5e8;border:1px solid #dce5e8;border-radius:9px;margin-top:12px;overflow:hidden}.kpis div{padding:10px 16px;background:white}.kpis strong{display:block;font-size:21px;color:#16364a}.kpis div:first-child strong{color:#00796d}
.scroll{overflow:auto;margin:9px 0}.lanes{min-width:810px}.line{display:grid;grid-template-columns:134px 1fr 154px;gap:10px;align-items:center;min-height:42px;border-bottom:1px solid #e6edf0}.line:last-child{border:0}.line span:last-child{text-align:right}.line small{font-size:12px}.line.axis{height:24px;min-height:24px;font-size:12px;color:#6c808e}.axis i{position:absolute;transform:translateX(-50%);font-style:normal;top:1px}.track{height:42px;position:relative;background:linear-gradient(to right,#deeaef 1px, transparent 1px);background-size:var(--grid) 100%}.axis .track{height:24px;background:none}.block{position:absolute;top:5px;height:24px;border-radius:4px;color:white;font-size:12px;display:grid;place-content:center;overflow:hidden;white-space:nowrap;border:1px solid white;background:#147e74}.old{background:#bac8d4;height:5px;top:32px;border:0}.grey{background:#536e86}.blue{background:#27639b}.amber{background:#f4c585;color:#6b3707}.red{background:#bc4924}.dot{display:inline-block;height:10px;width:10px;margin:0 4px 0 10px;border-radius:2px}.legend{font-size:12px;color:#476072}.teal{background:#147e74}.slate{background:#bac8d4}.plots{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(320px,1fr);gap:20px;margin-top:12px}svg{width:100%;display:block}svg text{font:13px system-ui;fill:#40566c}svg rect{cursor:pointer}.panel{padding:13px;background:#f1f6f8;border-radius:7px}table{border-collapse:collapse;width:100%;font-size:13px;white-space:nowrap}th,td{text-align:left;border-bottom:1px solid #dce5eb;padding:7px 9px}th{font-weight:500;color:#536c7d}td button{padding:1px 7px}#detail{min-height:143px}#times{width:100%}#tools{margin-top:10px}#tools button{padding:3px 11px}footer{padding-top:18px}summary{cursor:pointer;color:#086961;padding:7px 0}#shift b{color:#b45221}h2 em{font-size:12px;font-style:normal;color:#00766d;letter-spacing:1px;margin-right:10px}
@media(max-width:824px){.plots{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(3,1fr)}nav,main{padding:10px}.kpis div,article{padding:11px}.kpis strong{font-size:17px}h1{font-size:21px;margin-top:5px}nav b{flex-basis:100%}nav .push{margin-left:0}.legend{line-height:2}.push{margin-left:0}}@media print{article,.kpis{break-inside:avoid}*{print-color-adjust:exact}}
</style>
<header><nav><b>定年修　/　联合调度</b><span>V8.7　合成演练 · 只读</span><a class="push" href="#shift">在施抢修</a><a href="#memory">历史复用</a><a href="V8.7业务验收.html">逐条验收 ↗</a></nav></header>
<main><h1>四台机组怎样共用一名焊工？</h1>
<p>每台停机 2 小时，交付和试车各占 30 分钟。酸轧不可移动，镀锌重点保障。保留全部委托单，试算其他机组的停机时间。</p>
<div class="hint" id="lack"></div><div id="picks" class="row"></div><div class="kpis" id="kpis"></div>
<article><div class="row"><h2><em>01</em>停机窗口与焊工行程</h2><div class="legend push"><i class="dot slate"></i>原停机<i class="dot teal"></i>建议停机<i class="dot blue"></i>H01 焊接<i class="dot amber"></i>转场</div></div>
<div class="scroll"><div class="lanes" id="lanes"></div></div>
<small id="why"></small></article>
<article><div class="row"><h2><em>02</em>按时段查用工</h2><div class="legend push"><i class="dot blue"></i>施工含交底<i class="dot teal"></i>占用含转场<i class="dot amber"></i>待命</div></div>
<div class="plots"><div><div id="plot"></div><div class="row" id="tools"></div><p>点击图上的时段查看工号。选择工种可查施工峰值出现在哪些时段。</p></div>
<div class="panel"><select id="times" aria-label="选择时段"></select><div id="detail"></div></div></div>
<details id="agenda"><summary>查看个人全天安排</summary><select id="who" aria-label="查看工号"></select><div class="scroll" id="day"></div></details></article>
<article id="shift"><div class="row"><h2><em>03</em>在施调整　双机组抢修</h2><a class="push" href="evidence/动态/双机组抢修.json">输入与试排明细</a></div>
<p>09:30 接到抢修。实绩已确认，前 90 分钟保持原样。灰线为原派工，深色为已做，橙色为抢修，绿色为续作。</p>
<div class="scroll"><div id="live" class="lanes"></div></div><p id="outcome"></p></article>
<article id="memory"><div class="row"><h2><em>04</em>历史复用　相同输入的两次均值</h2><a class="push" href="evidence/记忆/冷热实测.csv">逐次测量</a><a href="evidence/记忆/变更对照.csv">人员变更对照</a></div>
<div class="scroll" id="benchmark"></div><p>每次限 60 秒，绑定同一逻辑核，冷热顺序互换。首次可行时间与含搜索、校验和读写的总耗时分开计。热读通过全量复核后跳过重复搜索，四次输出派工一致。</p>
<div class="hint">人员变化时先复核。500 单停用 W008 后保留 499 单，转场多 60 人分、加班多 45 人分。千单停用 W001 后修复失败，回退重算比直接冷算慢约 4 秒。</div></article>
<footer class="row"><a href="evidence/移窗/机组逐案对照.csv">机组对照</a><a href="evidence/移窗/逐时人数.csv">逐时人数</a><a href="evidence/移窗/班表明细.csv">人员班表</a><a href="evidence/移窗/联合排程.json">完整方案</a><a href="README.md" class="push">方法与边界</a></footer></main>
<script>
const {run,live,mem}=@@DATA@@;
const $=id=>document.getElementById(id),tm=n=>[Math.floor(n/60),n%60].map(t=>('0'+t).slice(-2)).join(':'),range=(a,b)=>tm(a)+'–'+tm(b),list=(h,a)=>'<table><thead><tr>'+h.map(c=>'<th>'+c+'</th>').join('')+'</tr></thead><tbody>'+a.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
const kind={work:'施工',transfer:'转场',briefing:'交底',wait:'待命',busy:'其他占用'};
function ruler(a,b,q){
 const pc=n=>(n-a)/(b-a)*100,block=(s,e,t,k='')=>`<div class="block ${k}" title="${t} ${range(s,e)}" style="left:${pc(s)}%;width:${pc(e)-pc(s)}%">${t}</div>`,
 lane=(l,c,r,k='')=>`<div class="line ${k}"><span>${l}</span><div class="track" style="--grid:${100*q/(b-a)}%">${c}</div><span>${r}</span></div>`;
 let marks='';for(let n=a;n<=b;n+=q)marks+=`<i style="left:${pc(n)}%">${tm(n)}</i>`;
 return [lane('机组 / 人员',marks,'调整结果','axis'),lane,block]
}
let o,idx=0,trade='',part=0;
const h=run.original_pressure;
$('lack').textContent=`原案冲突　${range(h.begin,h.finish)}　${h.trade}需要 ${h.required} 人分，现有 ${h.capacity} 人分。四处同时开工缺 ${(h.required-h.capacity)/(h.finish-h.begin)} 名焊工。`;
function select(i){
 idx=i;o=run.options[i];const m=o.m;
 $('picks').innerHTML=run.options.map((z,j)=>`<button aria-pressed="${j===i}" onclick="select(${j})">${z.id}　${j?'备选':'推荐'} · ${z.impact} 分</button>`).join('')+'<small class="push">影响分越低越好 · 待厂部确认</small>';
 $('kpis').innerHTML=[['实施委托',m.count+' / 16'],['施工去重',m.people+' 人'],['跨单位借调',m.loans+' 人'],['转场',m.travel/60+' 人时'],['待命',m.wait/60+' 人时'],['加班',m.overtime/60+' 人时']].map(([k,n])=>`<div><small>${k}</small><strong>${n}</strong></div>`).join('');
 let [axis,l,b]=ruler(360,810,30);
 $('lanes').innerHTML=axis+o.planRows.map(p=>l(p.unit+(p.protected?'　重点':p.plan=='J1'?'　固定':''),b(p.before,p.originalEnd,'','old')+b(p.after,p.end,range(p.after,p.end)),(p.after===p.before?'不变':(p.after>p.before?'推迟 ':'提前 ')+Math.abs(p.after-p.before)+' 分')+' · '+p.people+' 人')).join('')+l('焊工 H01',o.agenda.filter(z=>z.worker=='H01').map(z=>b(z.begin,z.finish,z.kind=='work'?z.unit:'转',z.kind=='transfer'?'amber':'blue')).join(''),'施工 4 小时');
 $('why').textContent=`最晚 ${tm(m.finish)} 复机，各机组无剩余时间。每次转场 30 分钟。影响分按错峰分钟加权，镀锌提前、精轧推迟权重为 2，其他为 1。检查 ${run.grids} 组变动，${run.stop_reason}，未证明全局最优。`;
 $('who').innerHTML=[...new Set(o.agenda.map(z=>z.worker))].sort().map(w=>'<option>'+w+'</option>').join('');
 $('times').innerHTML=o.chart.periods.map((z,j)=>`<option value="${j}">${range(z.begin,z.finish)}　占用 ${z.occupied} 人　待命 ${z.wait} 人</option>`).join('');pickTrade('');day();
}

function pickTrade(t){
 trade=t;const ranges=o.chart.periods;
 $('tools').innerHTML=['',...Object.keys(o.chart.tradePeak)].map(k=>`<button aria-pressed="${k===t}" onclick="pickTrade('${k}')">${k?k+'峰值 '+o.chart.tradePeak[k]:'全部工种'}</button>`).join('');
 choose(t?ranges.findIndex(z=>z.trades[t]===o.chart.tradePeak[t]):ranges.findIndex(z=>z.wait&&z.occupied));
}
function choose(i){
 const r=o.chart.periods;i=Math.max(i,0);part=i;const z=r[i];$('times').value=i;
 const X=t=>38+588*(t-r[0].begin)/(r.at(-1).finish-r[0].begin),Y=y=>149-29*y;
 let g=`<svg viewBox="0 0 655 190" role="img" aria-label="施工、占用和待命人数"><rect fill="#e3f3f0" x="${X(z.begin)}" y="8" height="141" width="${X(z.finish)-X(z.begin)}"/>`;
 for(let n=0;n<5;n++)g+=`<text x="10" y="${Y(n)+5}">${n}</text><path stroke="#d5dee4" d="M38 ${Y(n)}H626"/>`;
 const lines=trade?[[a=>a.trades[trade]||0,'#1e5c92',4,'']]:[[a=>a.occupied,'#117c6e',6,''],[a=>a.work+a.brief,'#254f96',2.6,'7 3'],[a=>a.wait,'#ce7409',3,'']];
 for(const [f,c,w,d] of lines)g+=`<path d="${r.map((a,j)=>(j?'L':'M')+X(a.begin)+' '+Y(f(a))+' H'+X(a.finish)).join(' ')}" stroke="${c}" stroke-width="${w}" stroke-dasharray="${d}" fill="none"/>`;
 r.forEach((a,j)=>{if(j%2===0)g+=`<text x="${X(a.begin)}" y="175" text-anchor="middle">${tm(a.begin)}</text>`;g+=`<rect x="${X(a.begin)}" y="8" width="${X(a.finish)-X(a.begin)}" height="150" fill="transparent" onclick="choose(${j})"><title>${range(a.begin,a.finish)} · 施工 ${a.work} · 转场 ${a.transfer} · 待命 ${a.wait}</title></rect>`});
 $('plot').innerHTML=g+'</svg>';
 const actions=o.agenda.filter(a=>a.begin<=z.begin&&a.finish>=z.finish&&(!trade||a.kind=='work'&&a.trade===trade));
 $('detail').innerHTML=`<p>${trade?trade+'施工 '+(z.trades[trade]||0)+' 人':'施工 '+z.work+'　转场 '+z.transfer+'　待命 '+z.wait+'　合计 '+z.onsite+' 人'}</p>`+(actions.length?list(['工号','机组','工种','动作'],actions.map(a=>[`<button onclick="day('${a.worker}')">${a.worker}</button>`,a.unit,a.trade||'—',kind[a.kind]])):'时段内无对应人员');
}
function day(w){
 if(w){$('agenda').open=true;$('who').value=w}
 $('day').innerHTML=list(['时间','机组','委托单','工序或目的工序','动作','分钟'],o.agenda.filter(a=>a.worker===$('who').value).sort((a,b)=>a.begin-b.begin).map(a=>[range(a.begin,a.finish),a.unit,a.order,a.step,kind[a.kind],a.minutes]));
}
$('who').onchange=()=>day();$('times').onchange=e=>choose(+e.target.value);
function active(){
 const z=live.result;let [s,l,b]=ruler(480,720,30);
 for(const p of live.case.plans){
  const id=p.orders[0].id,base=live.case.published_rows.find(a=>a.order==id),who=base.crew['钳工'][0],delay=z.finish_delta[p.plan];
  s+=l(p.unit+'　'+who,b(base.begin,base.finish,'','old')+z.rows.filter(a=>a.order==id).map(a=>b(a.begin,a.finish,(a.finish<=z.now?'已施工 ':'续作 ')+(a.finish-a.begin)+' 分',a.finish<=z.now?'grey':'')).join('')+z.assignment.filter(a=>a.worker==who).map(a=>b(a.begin,a.finish,'抢修 '+(a.finish-a.begin)+' 分','red')).join(''),delay?'推迟 '+delay+' 分':'按期复机')
 }
 $('live').innerHTML=s;$('outcome').innerHTML='<b>需管理组确认</b>　精轧 11:00 → 12:00，卷取仍在 11:00 复机。试算不会改动原委托单。'
}
$('benchmark').innerHTML=list(['场景','人数','冷首解 / 秒','热首解 / 秒','冷总计 / 秒','热总计 / 秒'],mem.map(([s,n,...a])=>[s.includes('年修')?s:s+' 单',n,...a.map(t=>t.toFixed(3))]));select(0);active()
</script></html>
