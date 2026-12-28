<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>定年修 · 人员与成本测算 V8.9</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#18364a;font:14px/1.6 "Microsoft YaHei UI",system-ui,sans-serif;font-variant-numeric:tabular-nums}main,nav{margin:auto;max-width:1260px;padding:0 22px}header{background:#102e40;color:white}nav,.line,.tabs{display:flex;align-items:center;gap:12px;flex-wrap:wrap}nav{height:60px}nav b{font-size:16px}nav a{color:white;margin-left:auto}a{color:#09685f;text-underline-offset:4px}.logo{display:flex;align-items:end;height:19px;gap:3px}.logo i{background:#65dcca;height:12px;width:5px;border-radius:2px}.logo i:nth-child(2){height:19px}.logo i:last-child{height:15px}h1,h2,p{margin:0}h1{font-size:25px}h2{font-size:17px}.lead{margin:19px 0 15px}.muted,small,.caption{color:#536f80;font-size:13px}.push{margin-left:auto}.tabs{gap:0;border:1px solid #c5d6df;border-radius:7px;overflow:hidden}.tabs button{border:none;border-radius:0;padding:8px 19px}.active,.primary{background:#106e66;color:white;border-color:#106e66}input,select,button{font:inherit;border-radius:6px;border:1px solid #c6d5df;background:white;color:inherit;padding:7px 10px;max-width:100%}select,button,summary{cursor:pointer}button:hover{box-shadow:inset 0 0 0 2px #52aeac}button:disabled{opacity:.5}button,input,select{min-height:34px}.panel{background:white;border:1px solid #dce5eb;border-radius:11px;padding:16px 19px;margin-bottom:14px}.rate{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-top:12px}.rate label{color:#445d70;font-size:13px}.rate input{margin-top:5px;display:block;font-size:16px;color:#112e40;width:100%;padding:5px 10px}.rate input.bad{border-color:#b46900;background:#fff5e1}.pill{display:inline-block;border-radius:5px;background:#e1f5f0;color:#09685f;padding:2px 8px;font-size:12px}.warn{background:#fff1d9;color:#854e0b}.metrics{display:grid;grid-template-columns:1.15fr 1.2fr 1.15fr 1.35fr;gap:12px}.metrics .panel{padding:14px 17px}.metrics strong{display:block;font:700 28px/1.56 system-ui;color:#122f43}.metrics .win{background:#0e665f;color:#ebfffb;border-color:#0e665f}.win strong,.win small{color:white}.split{display:grid;grid-template-columns:minmax(0,1.62fr) minmax(326px,1fr);gap:14px}#chart{width:100%;display:block}#chart text{fill:#537080;font-size:13px}#chart circle{cursor:pointer}#chart circle:hover{stroke:#102e40;stroke-width:2.5}.stack{display:flex;height:14px;overflow:hidden;border-radius:3px;margin:12px 0}.stack span{display:block}.bill{display:grid;grid-template-columns:1fr auto auto;gap:6px 15px;align-items:center;margin:8px 0}.bill span:nth-child(3n+2),.bill span:nth-child(3n){text-align:right}.bill i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px}hr{border:none;border-top:1px solid #deeaee;margin:10px 0}.caption{margin-top:6px}#hint{border-left:3px solid #dda04d;padding:7px 11px;background:#fff7e9;margin-top:10px;color:#714715}.scroll{overflow:auto;max-height:580px;margin-top:12px}table{white-space:nowrap;border-collapse:collapse;font-size:13px;width:100%;text-align:right}th{background:#eef3f6;font-weight:500;color:#3c586d;position:sticky;top:0}th,td{padding:9px;border-bottom:1px solid #e5ecf0}td:first-child,th:first-child{text-align:left}tbody tr{cursor:pointer}tbody tr:hover,tbody tr.picked{background:#eef4fb}tr.best{background:#e2f6ef;color:#095e54;font-weight:600}summary{font-weight:600}details p{margin-top:9px}footer{margin:20px 0 32px}.money{color:#0d695e}.tag{font-size:12px;margin-left:6px;color:#0e665f}.dot{font-size:16px}#detail{min-height:230px}.muted a{margin-right:12px}
@media(max-width:950px){.metrics{grid-template-columns:repeat(2,1fr)}.split{grid-template-columns:1fr}.rate{grid-template-columns:repeat(3,1fr)}.push{margin-left:0}.lead>div:first-child{width:100%}}
@media(max-width:580px){main,nav{padding:0 10px}.panel,.metrics .panel{padding:12px}.rate{grid-template-columns:repeat(2,1fr)}.metrics{gap:7px}.metrics strong{font-size:20px}.metrics small{font-size:11px}.line{gap:7px}h1{font-size:21px}nav b{font-size:14px}nav{gap:8px}.bill{gap:4px 8px;font-size:13px}.scroll{max-height:440px}.tabs button{padding:6px 10px}.rate label{font-size:12px}#chart text{font-size:17px}}
</style>
<header><nav><span class="logo"><i></i><i></i><i></i></span><b>定年修　/　人员调度</b> V8.9 <a href="V8.9业务验收.html">116 条业务验收 ↗</a></nav></header>
<main>
<div class="line lead"><div><h1>投入多少人，综合成本更低？</h1>
<p class="muted">4 个机组同时定修 · 同一批委托单 · 各机组复机不晚于原班表 S27</p></div>
<div class="tabs push"><button id="n500" class="active">500 单</button><button id="n1000">1000 单</button></div>
<select id="scope" aria-label="限制条件"><option value="保限">借调人数不增加</option><option value="双限">借调、加班、转场均不增加</option><option value="放开">允许增加借调</option></select></div>
<section class="panel">
<div class="line"><h2>计价参数</h2><span class="pill warn" id="status">示例单价 · 非现场报价</span>
<select class="push" id="profile" aria-label="费率情景"></select><button id="load">导入单价</button><input type="file" id="file" hidden accept=".json"><button id="reset">恢复示例</button><button id="params">导出单价</button></div>
<div class="rate" id="prices"></div>
<p id="help" class="caption"></p></section>
<div id="summary" class="metrics" aria-live="polite"></div>
<div class="split">
<section class="panel"><div class="line"><h2>不同投入人数的成本</h2><span class="muted push" id="legend"></span></div>
<svg id="chart" viewBox="0 0 660 230" role="img" aria-label="横轴为去重人数，纵轴为模拟费用，点击圆点查看班表成本"></svg>
<p class="caption" id="near"></p><p id="hint"></p></section>
<section class="panel" id="detail"></section></div>
<section class="panel"><div class="line"><h2>方案逐档对比</h2><span id="count" class="muted"></span>
<select class="push" id="mode" aria-label="展示档位"><option value="key">关键档位</option><option value="unique">各人数最低成本</option><option value="all">所有合格班表</option></select>
<button class="primary" id="download">导出当前范围 CSV</button></div>
<p class="caption">点击行查看明细。净减少等于原参与者退出人数减去新加入人数，不能直接折算为全天可借调人数。</p>
<div class="scroll"><table><thead id="head"></thead><tbody id="rows"></tbody></table></div></section>
<details class="panel" open><summary>最少人数还能降多少？</summary><p id="bound"></p>
<p class="caption">下界来自工种、岗位与可用时间等必要条件，上界有完整可行班表。只有上下界相等，才能据此确认最少人数。最低费用和最少人数是两个不同的目标。</p>
<p class="muted"><a href="evidence/下界/说明.md">证明方法</a><a href="evidence/下界/逐台截止.csv">逐台复机证书</a><a href="evidence/锁时/I4锁定工序时刻.csv">锁定工序证书</a></p></details>
<details class="panel"><summary>费用口径和样例底表</summary>
<p>每名实际施工人员在本批次计一次固定投入。假如减少一人无法带来任何节约或调配价值，请把这项设为 0。加班只填超出正常班次的额外费用，转场只填交通等额外损失。两者可以同时发生，请勿重复填报工资。借调按跨单位施工的工号去重，可另外按实际借调施工人时计费。</p>
<p>横轴按全期参加施工的人员去重。连线仅帮助读图，只有实心点对应可行班表。变更单价后在已核验候选中重新排序，命令行可按新价格再搜索。费用相同时依次偏好加班少、转场少、借调少、投入少、借调人时少和编号靠前的方案。计算采用整数分乘人分，合计后四舍五入。</p>
<p class="muted"><a href="示例单价.json">单价模板</a><a href="evidence/经济/各档成本.csv">各档成本底表</a><a href="evidence/经济/费率情景.csv">7 种示例情景</a><a href="evidence/经济/单价切换区间.csv">单价敏感性</a>
<a href="evidence/经济/500单推荐人员.csv">500 单人员账</a><a href="evidence/经济/1000单推荐人员.csv">1000 单人员账</a>
<a href="evidence/经济/500单推荐班表.json.gz">500 单班表</a><a href="evidence/经济/1000单推荐班表.json.gz">1000 单班表</a></p></details>
<footer class="muted">合成样例试算 · 底表按示例基准单价生成 · 所有方案仅供比较，未回写现场计划。</footer></main>
<script>
const data=@@DATA@@;
const $=id=>document.getElementById(id),labels=['投入机会成本 · 元/人','加班增量 · 元/人时','转场损失 · 元/人时','借调协调 · 元/人','借调附加 · 元/施工人时'];
const colors=['#14796c','#3275b3','#e8a243','#8453a2','#697a91'], f=(x,d=0)=>x.toLocaleString('zh-CN',{minimumFractionDigits:d,maximumFractionDigits:d}),fmt=x=>f(Math.round(Math.abs(x)/60)/100,2),hr=x=>f(x/60,2);
let pack=data.packs[0],state,chosen=null;
$('prices').innerHTML=data.keys.map((k,i)=>`<label>${labels[i]}<input inputmode="decimal" type="text" id="${k}"></label>`).join('');
$('profile').innerHTML=[...Object.keys(data.profiles),'未提供单价','自定义'].map(s=>`<option>${s}</option>`).join('');
function preset(name){
 $('profile').value=name;
 if(name!=='自定义')data.keys.forEach(k=>$(k).value=data.profiles[name]?.[k]??'');
 refresh();
}
function parse(){
 const all=data.keys.map(k=>{
 const s=$(k).value.trim(),valid=/^\d+(\.\d{1,2})?$/.test(s)&&Number(s)<=1000000;
 $(k).classList.toggle('bad',!valid&&$('profile').value!=='未提供单价');
 return valid?Math.round(Number(s)*100):null;
 });
 return all.includes(null)?null:all;
}
function cmp(a,b){
 const x=a.m,y=b.m;
 return a.cost-b.cost||x.overtime-y.overtime||x.travel-y.travel||x.loans-y.loans||x.people-y.people||x.loanWork-y.loanWork||(a.id<b.id?-1:a.id>b.id?1:0);
}
function interval(pool,best,price){
 const wins=p=>pool.every(r=>cmp({...best,cost:best.cost+(p-price)*60*best.m.people},{...r,cost:r.cost+(p-price)*60*r.m.people})<=0);
 let a=0,b=price;
 while(a<b){const m=Math.floor((a+b)/2);if(wins(m))b=m;else a=m+1}
 const low=a;b=100000000;a=price;
 while(a<b){const m=Math.ceil((a+b)/2);if(wins(m))a=m;else b=m-1}
 return [low,b]
}
function refresh(keep=false){
 if(!keep)chosen=null;
 const p=parse(),scope=$('scope').value,base=pack.rows[0].m,limit=pack.limits;
 const pool=pack.rows.filter(({m})=>scope==='放开'||m.loans<=base.loans&&(scope==='保限'||(m.travel<=base.travel&&m.overtime<=base.overtime))).map(r=>{
 const m=r.m,fees=p?[m.people*60,m.overtime,m.travel,m.loans*60,m.loanWork].map((v,i)=>v*p[i]):[];
 return {...r,fees,cost:fees.reduce((a,b)=>a+b,0)};
 });
 const origin=pool[0],ranked=[...pool].sort(cmp),best=p?ranked[0]:null;
 const sorted=[...ranked].sort((a,b)=>a.m.people-b.m.people),points=sorted.filter((a,i)=>i===0||sorted[i-1].m.people!==a.m.people);
 const few=points[0],pick=pool.find(x=>x.id===chosen)||best||few;

 $('params').disabled=!p;
 $('status').textContent=!p?'无完整单价 · 仅看技术指标':$('profile').value==='自定义'?'自定义单价 · 试算':'示例单价 · 非现场报价';
 $('help').textContent=p?'每名施工人员按本批计一次投入。加班和转场只填各自的额外费用。修改后即时比较已核验班表。':'请填齐 5 项单价，每项 0 至 100 万元、最多两位小数。无附加费请填 0，未填齐时暂停费用推荐。';
 const card=(title,value,note,cls='')=>`<div class="panel ${cls}">${title}<strong>${value}</strong><small>${note}</small></div>`;
 $('summary').innerHTML=card('候选最低成本方案',p?f(best.m.people)+' 人':'暂不推荐',p?`${best.id} · 比原班表净少 ${base.people-best.m.people} 人`:'未填全单价','win')+
 card('模拟综合成本',p?'¥'+fmt(best.cost):'—',p?'原班表 ¥'+fmt(origin.cost):'没有使用默认报价')+
 card('比原班表少',p?'¥'+fmt(origin.cost-best.cost):'—',p&&origin.cost?'降幅 '+f(100*(1-best.cost/origin.cost),2)+'%':'原投入 '+f(base.people)+' 人')+
 card('本范围最少已排人数',f(few.m.people)+' 人',p?`${few.id} · 比最低成本多 ¥${fmt(few.cost-best.cost)}`:'原班表 '+f(base.people)+' 人');
 $('legend').innerHTML='<span style="color:#14796c">●</span> 同人数最低　<span style="color:#d28218">●</span> 原班表';
 $('chart').style.display=p?'block':'none';
 $('legend').style.display=p?'block':'none';
 if(p){
   const near=points.filter(r=>r.cost*100<=best.cost*101);
   $('near').textContent='比最低成本高出不超过 1% 的已测档位有 '+near.map(z=>z.m.people).join('、')+' 人。点击图中圆点查看费用。';
   const [l,h]=interval(pool,best,p[0]);
   $('hint').textContent=`其他单价不变时，投入机会成本在 ${f(l/100,2)} 至 ${f(h/100,2)} 元/人之间，${best.m.people} 人方案费用最低或并列最低。`;
   draw(points,origin,best,pick);
 }else{
   $('near').textContent='未计价。表格保留工时、借调和全部人数档位。';
   $('hint').textContent='投入最少的方案仍可能增加加班和转场，补充单价后可比较。';
 }
 const m=pick.m;
 const times=Object.entries(m.resume).map(([k,t])=>k+' '+Math.floor(t/60)+':'+String(t%60).padStart(2,'0')).join('　');
 $('detail').innerHTML=`<div class="line"><h2>${m.people} 人 · ${pick.id}</h2><span class="pill push">${pick.id===best?.id?'候选最低成本':pick.group}</span></div>`+
 (p?`<div class="stack">${pick.fees.map((v,i)=>`<span style="background:${colors[i]};width:${100*v/(pick.cost||1)}%"></span>`).join('')}</div>`:'')+
 `<div class="bill"><span class="muted">费用组成</span><span class="muted">用量</span><span class="muted">模拟金额 / 元</span>${['人员投入','加班增量','转场损失','跨单位借调','借调附加'].map((s,i)=>`<span><i style="background:${colors[i]}"></i>${s}</span><span>${[f(m.people)+' 人',hr(m.overtime)+' 人时',hr(m.travel)+' 人时',m.loans+' 人',hr(m.loanWork)+' 人时'][i]}</span><span>${p?fmt(pick.fees[i]):'—'}</span>`).join('')}</div><hr>
 <div class="line"><b>模拟合计</b><b class="push money">${p?'¥'+fmt(pick.cost):'—'}</b></div>
 <p class="caption">相对原班表，${pick.removed} 人退出，${pick.added} 人新加入。施工 ${hr(m.work)} 人时，转场中有 ${hr(m.travel_overtime)} 人时发生在加班时段。</p><p class="caption">复机　${times}</p>`;
 const key=new Set([pick.id,best?.id,origin.id,few.id,...points.slice().sort(cmp).slice(0,3).map(r=>r.id)]);
 for(let i=1;i<=4;i++)key.add(points[Math.round(i*(points.length-1)/4)].id);
 const mode=$('mode').value,shown=mode==='all'||!p?sorted:mode==='unique'?points:sorted.filter(r=>key.has(r.id));
 const cols=['编号','投入人数','净减少','借调人数','加班人时','转场人时','施工峰值','模拟总额 / 元','比最低多 / 元','比原表少 / 元'];
 const row=r=>[r.id,r.m.people,base.people-r.m.people,r.m.loans,hr(r.m.overtime),hr(r.m.travel),r.m.peak,p?fmt(r.cost):'—',p?fmt(r.cost-best.cost):'—',p?(r.cost>origin.cost?'−':'')+fmt(origin.cost-r.cost):'—'];
 $('count').textContent=`本范围 ${pool.length} 套 · ${points.length} 档人数 · 展示 ${shown.length} 套`;
 $('head').innerHTML='<tr>'+cols.map(x=>'<th>'+x+'</th>').join('')+'</tr>';
 $('rows').innerHTML=shown.map(r=>`<tr tabindex="0" data-ref="${r.id}" class="${r===best?'best':r===pick?'picked':''}">${row(r).map((v,i)=>`<td>${v}${i===0?'<span class="tag">'+(r===best?'推荐':r===origin?'原表':r===few?'最少':'')+'</span>':''}</td>`).join('')}</tr>`).join('');
 const lock=pack.lock;
 $('bound').innerHTML=`以下固定借调上限为 ${limit.cap} 人，独立于上方筛选。允许移动工序时刻，区间由 ${limit.oldLower}–${limit.oldUpper} 人缩至 <b>${limit.lower}–${limit.upper} 人</b>。若锁定 I4 方案中每道工序的起止时刻，只调整人员，区间为 <b>${lock}–${limit.upper} 人</b>。`;
 state={p,pool,points,best,pick,few,scope,csv:[cols,...sorted.map(row)]};
}
function draw(points,origin,best,pick){
 const all=[...points,origin,pick],a=points[0].m.people,b=points.at(-1).m.people;
 const lo=best.cost,hi=Math.max(...all.map(r=>r.cost));
 const val=v=>lo+(hi-lo)*v/4;
 const x=r=>77+536*(r.m.people-a)/(b-a||1),y=r=>178-141*(r.cost-lo)/(hi-lo||1);
 let s='';
 for(let k=0;k<=4;k++){
 const t=178-141*k/4;
 s+=`<path d="M77 ${t} H621" stroke="#dae5eb"/><text x="67" y="${t+5}" text-anchor="end">${f(val(k)/6000,0)}</text>`;
 }

 let last=-100;
 for(const r of points){
 if(r!==points.at(-1)&&(x(r)-last<82||613-x(r)<65))continue;
 s+=`<text x="${x(r)}" y="201" text-anchor="middle">${r.m.people}人</text>`;last=x(r);
 }
 s+='<text x="19" y="17">费用 / 元</text>';
 s+=`<polyline points="${points.map(r=>x(r)+','+y(r)).join(' ')}" fill="none" stroke="#138678" stroke-width="2.4" stroke-linejoin="round"/>`;
 for(const r of [...points,origin,pick]){
 const is=r.id===pick.id,other=is&&r!==origin&&!points.includes(r);
 s+=`<circle data-ref="${r.id}" cx="${x(r)}" cy="${y(r)}" r="${is?6:r===origin?5:4.6}" fill="${r===origin?'#d28218':other?'#556996':'#14796c'}" stroke="${is?'#123448':'white'}" stroke-width="${is?2:1}"><title>${r.id} · ${r.m.people} 人 · ${fmt(r.cost)} 元</title></circle>`;
 }
 const xx=Math.max(150,Math.min(x(best),554)),yy=5;
 s+=`<path d="M${xx} 27 L${x(best)} ${y(best)-7}" stroke="#58a99f" stroke-dasharray="3,4" pointer-events="none"/><rect x="${xx-57}" y="${yy-3}" width="114" height="25" rx="6" fill="#e0f4ef" pointer-events="none"/><text x="${xx}" y="${yy+14}" text-anchor="middle" style="fill:#0f6359;font-weight:bold" pointer-events="none">${best.m.people} 人最低</text>`;
 $('chart').innerHTML=s;
}
function select(evt){
 const r=evt.target.closest('[data-ref]');if(!r)return;
 chosen=r.dataset.ref;refresh(true);
}
$('chart').onclick=$('rows').onclick=select;
$('rows').onkeydown=e=>{if(e.key==='Enter')select(e)};
[500,1000].forEach((n,i)=>$('n'+n).onclick=()=>{
 pack=data.packs[i];[500,1000].forEach(x=>$('n'+x).classList.toggle('active',x===n));refresh();
});
$('profile').onchange=e=>preset(e.target.value);
$('scope').onchange=()=>refresh();
$('mode').onchange=()=>refresh(true);
$('reset').onclick=()=>preset('示例基准');
$('prices').oninput=()=>{$('profile').value='自定义';refresh()};
function save(text,filename,type){
 const url=URL.createObjectURL(new Blob([text],{type})),a=document.createElement('a');
 a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
}
$('load').onclick=()=>$('file').click();
$('file').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{
   if(file.size>4096)throw Error();
   const config=JSON.parse((await file.text()).replace(/^\uFEFF/,''));
   if(!Object.keys(config).every(k=>data.keys.includes(k)))throw Error();
   const values=data.keys.map((k,i)=>i===4&&!Object.hasOwn(config,k)?0:config[k]);
   if(values.some(v=>!['number','string'].includes(typeof v)||!/^\d+(\.\d{1,2})?$/.test(String(v))||+v>1000000))throw Error();
   $('profile').value='自定义';
   data.keys.forEach((k,i)=>$(k).value=values[i]);
   refresh();
 }catch(err){$('help').textContent='未导入，已保留原参数。请使用本页导出的单价 JSON 格式。'}
 finally{e.target.value=''}
};
$('params').onclick=()=>save(JSON.stringify(Object.fromEntries(data.keys.map((k,i)=>[k,state.p[i]/100])),null,2),'单价.json','application/json');
$('download').onclick=()=>{
 const labels=state.p?state.p.map(v=>v/100):data.keys.map(()=>'未填');
 const csv=state.csv.map((r,i)=>[...r,...(i===0?data.keys:labels)].map(v=>'"'+String(v).replaceAll(',','').replaceAll('−','-')+'"').join(',')).join('\r\n');
 save('\ufeff'+csv,'V89-'+pack.n+'单-'+state.scope+'.csv','text/csv;charset=utf-8')
};
preset('示例基准');
</script></html>
