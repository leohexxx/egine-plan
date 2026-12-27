<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>年修现场 · V8.6 排程复核</title><style>
*{box-sizing:border-box}body{margin:0;background:#eff3f6;color:#18334d;font:14px/1.5 "Microsoft Yahei UI",sans-serif;font-variant-numeric:tabular-nums}
header,.flex{display:flex;gap:9px;align-items:center;flex-wrap:wrap}header{background:#112e44;color:white;padding:18px 3vw}
header strong{font-size:21px}header span{color:#95bdd0}header i{background:#00b294;width:8px;height:31px;border-radius:3px}
nav{display:flex;flex-wrap:wrap;gap:4px}button,select,input{color:inherit;background:white;font:inherit;padding:7px 12px;cursor:pointer;border-radius:7px;border:1px solid #ced9e2}button:hover{filter:brightness(.91)}nav button{background:transparent;color:#b7cde1;border:0}nav .on,.on{background:#dcf7f0;color:#006958;font-weight:700}
main{padding:18px 3vw;max-width:1960px;margin:auto}.grow{flex:1}.dim,small{color:#58718a}h2,h3{margin:0;font-size:17px}
.stats{display:grid;grid-template-columns:repeat(6,1fr);gap:10px;margin:14px 0}.box,.stat{background:white;border-radius:11px;border:1px solid #dce5ec;padding:15px;min-width:0}.stat b{display:block;font:600 25px/1.4 Arial;margin-top:5px}.stat:nth-child(5) b{color:#b36306}
.badge{color:#057c74;background:#e2f4ef;border-radius:5px;padding:4px 9px}.chart{overflow:auto;border:1px solid #d8e2ea;margin-top:12px;max-height:470px;border-radius:7px}
.line{display:flex;height:68px;border-bottom:1px solid #e6edf1;position:relative}.stub{position:sticky;left:0;width:186px;flex:none;background:white;z-index:3;padding:10px 12px;border-right:1px solid #d4dfe5}
.stamp{position:sticky;top:0;z-index:5;height:47px;background:#edf2f7}.stamp .stub{background:#edf2f7}.band{position:relative;flex:1;background:repeating-linear-gradient(90deg,#e0e6ec 0 1px,transparent 1px var(--tick))}
.stamp .band>span{position:absolute;top:5px;font-size:12px;padding-left:6px;color:#45627d}.bar,.chip{position:absolute;overflow:hidden;white-space:nowrap;top:8px;height:50px;border:0;background:#167f78;color:white;border-radius:5px;padding:4px 6px;font-size:12px;line-height:20px;text-align:center}
.bar{box-shadow:inset 0 0 0 1px #fff}.alt{background:#3565a5}.night{background:#544e97}.wait{background:repeating-linear-gradient(130deg,#dfe6ee 0 7px,#eff3f7 7px 14px);color:#354e65}
.person{font-size:12px;border:0;padding:1px 4px;color:#055c62;background:#def5f0;margin:0 2px}.bar .person{background:#fff2;color:white}.bar.four{font-size:10px;line-height:13px;white-space:normal;padding:2px 2px}.bar.four .person{font:11px/14px Consolas,monospace;width:54px;padding:0 1px;margin:1px 2px}.bar .person:hover{background:#fff;color:#123}
.move{background:#e79020;color:#432909}.stub small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin:0 4px}.tools{margin:10px 0;font-size:13px}.tools input{width:210px}
.detail{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px}.list{max-height:295px;overflow:auto;margin-top:10px}.item{padding:8px 0;border-bottom:1px solid #edf0f3;font-size:13px}
#worker{max-width:180px}#jump{gap:4px}#jump button{padding:5px 11px}.focus{background:#fff2ce}footer{padding:14px 0;color:#617788;font-size:12px}
@media(max-width:900px){.stats{grid-template-columns:repeat(3,1fr)}.detail{grid-template-columns:1fr}.stat{padding:9px}.stat b{font-size:20px}.stub{width:154px}}
</style>
<header><i></i><strong>年修施工甘特图</strong><span>智慧检修　/　V8.6</span><div class="grow"></div><nav id="tabs"></nav></header>
<main><div class="flex"><h2 id="title"></h2><span class="badge">已复核 · 合成样例</span><div class="grow"></div><span id="window"></span></div>
<div class="stats" id="stats"></div><div class="box">
<div class="flex"><h3>项目与工序</h3><div class="grow"></div><div class="flex" id="jump"></div></div>
<div class="flex tools"><input id="q" placeholder="查项目、工序或工号" type="search"><span id="count"></span><div class="grow"></div>
<span><i class="dot" style="background:#167f78"></i>施工</span><span><i class="dot alt"></i>中班</span><span><i class="dot night"></i>夜班</span><span><i class="dot move"></i>接班提前到场</span><span><i class="dot wait"></i>工艺等待</span></div>
<div id="hint" class="dim"></div><div class="chart" id="chart"></div></div>
<div class="detail"><section class="box"><h3 id="step"></h3><div id="explain" class="dim"></div><div class="list" id="segments"></div></section>
<section class="box" id="roster"><div class="flex"><h3>个人时间轴</h3><div class="grow"></div><select id="worker"></select></div>
<div class="dim" id="summary"></div><div class="list" id="events"></div></section></div>
<footer>按实际施工工号去重。接班提前到场占用人员，计入转场和工时，施工时长单独统计。右下方显示所选人员的全程安排。时间以样例当地首日零点为起点，竣工包含试车。此页面仅查看已复验班表。</footer></main>
<script>
const data=@@DATA@@,$=k=>document.getElementById(k),pad=n=>String(n).padStart(2,'0'),day=t=>Math.floor(t/1440)+1,clock=t=>pad(Math.floor(t/60)%24)+':'+pad(t%60),at=t=>'第'+day(t)+'天 '+clock(t),h=n=>+(n/60).toFixed(2),crew=r=>Object.values(r.crew).flat(),tag=id=>`<button class="person" data-person="${id}">${id}</button>`;
let key,d,p,m,rows,groups,last,person,filter=0;
function load(k){
 key=k;d=data[k];p=d.plan;m=d.m;rows=d.rows;filter=0;last=day(m.finish-1);$('q').value='';
 $('tabs').innerHTML=Object.keys(data).map(i=>`<button data-sample="${i}" class="${k===i?'on':''}">${data[i].title}</button>`).join('');
 $('title').textContent=p.plant+' · '+p.unit+'　'+p.plan+' / '+d.ref;
 $('window').textContent='停机 '+at(p.begin)+'　→　复机 '+at(m.finish);
 $('stats').innerHTML=[['委托单',m.count],['施工去重 · 人',m.people],['施工峰值 · 人',m.peak],['人员更换 · 次',m.changes],['接班提前 · 人时',h(m.handover)],['停机 · 小时',h(m.stop)]].map(([a,b])=>`<div class="stat"><span class="dim">${a}</span><b>${b}</b></div>`).join('');
 groups=p.orders.map(o=>({o,R:rows.filter(r=>r.order===o.id).sort((a,b)=>a.begin-b.begin)}));
 $('worker').innerHTML=Object.keys(m.shifts).sort().map(i=>`<option>${i}</option>`).join('');
 $('hint').textContent=last>2?'监护连续施工，橙条为接班人提前占用。点击天数放大，点工号联动个人安排。':'点击工序看分段、起止时间与人员。空白为该项目未施工时段。';
 draw();detail(0);show(d.events.find(e=>e.kind==='transfer'&&e.handover)?.worker||Object.keys(m.shifts)[0])
}
function draw(){
 $('jump').innerHTML=Array.from({length:last+1},(_,i)=>`<button data-day="${i}" class="${filter===i?'on':''}">${i?'第'+i+'天':'全程'}</button>`).join('');
 const all=!filter&&last>2,L=filter?(filter-1)*1440:Math.floor(p.begin/60)*60,R=filter?L+1440:Math.ceil(m.finish/60)*60;
 const delta=all?480:60,unit=all?134:115,total=(R-L)*unit/delta,px=t=>(t-L)*unit/delta;
 let top='';
 for(let t=L;t<R;t+=delta)top+=`<span style="left:${px(t)}px">第${day(t)}天<br>${clock(t)}</span>`;
 const style=(a,b)=>`left:${px(Math.max(L,a))}px;width:${Math.max(3,px(Math.min(b,R))-px(Math.max(a,L)))}px`;
 const line=(s,b,c='')=>`<div class="line ${c}" style="min-width:${total+186}px"><div class="stub">${s}</div><div class="band" style="width:${total}px;flex:none;--tick:${unit}px">${b}</div></div>`;
 let html=line('标准项目 / 设备',top,'stamp'),count=0;
 const q=$('q').value.trim().toLowerCase();
 for(let [idx,g] of groups.entries()){
  let {o,R:parts}=g, bands='';
  if(q&&!JSON.stringify(g).toLowerCase().includes(q))continue;
  for(let r of parts){
   if(r.begin>=R||r.finish<=L)continue;
   const ids=crew(r),shift=m.shifts[ids[0]],css=!ids.length?'wait':shift==='夜'?'night':shift==='中'?'alt':'';
   const caption=`${r.step}　${at(r.begin)} — ${at(r.finish)}　${ids.join(' ')}`;
   bands+=`<div tabindex="0" class="bar ${css} ${ids.length===4&&all?'four':''}" data-idx="${idx}" title="${caption}" style="cursor:pointer;${style(r.begin,r.finish)}">${r.step} · ${h(r.finish-r.begin)}h<br>${ids.length?ids.map(tag).join(''):'不占人力'}</div>`
  }
  if(!bands)continue;
  count++;
  html+=line(`<b data-idx="${idx}" style="cursor:pointer">${o.standard}</b><small>${o.id} · ${o.equipment}</small>`,bands);
  let transfers=d.events.filter(e=>e.order===o.id&&e.kind==='transfer'&&e.handover&&e.begin<R&&e.finish>L);
  if(transfers.length)html+=line('<b>接班提前占用</b><small>选中橙条查看人员</small>',transfers.map(e=>`<button data-person="${e.worker}" class="chip move" title="${e.worker} · ${at(e.begin)} 到 ${at(e.finish)}" style="padding:0;${style(e.begin,e.finish)}">${all?'':e.worker}</button>`).join(''))
 }
 $('count').textContent=count+' 个项目';$('chart').innerHTML=html+(count?'':'未匹配到施工段');$('chart').scrollTo(0,0);
}
function detail(i){
 const {o,R}=groups[i];
 $('step').textContent=o.standard+' · 施工分段';
 $('explain').textContent=o.company+' / '+o.team+'　'+(o.requires||[]).map(x=>`前置 ${x.order} 节点 ${x.node} → 节点 ${x.at}`).join(' ');
 $('segments').innerHTML=R.map(r=>`<div class="item"><b>${r.step}</b>　${at(r.begin)} – ${at(r.finish)}　${crew(r).map(tag).join('')||'工艺等待'}</div>`).join('');
 $('segments').scrollTop=0;
}
function show(id){
 person=id;$('worker').value=id;const w=d.workers.find(x=>x.id===id),arr=d.events.filter(e=>e.worker===id).sort((a,b)=>a.begin-b.begin);
 const mins=k=>h(arr.filter(e=>e.kind===k).reduce((n,e)=>n+e.finish-e.begin,0));
 $('summary').textContent=id+' · '+w.company+' · '+w.main+'　施工 '+mins('work')+' 小时　转场 '+mins('transfer')+' 小时';
 $('events').innerHTML=arr.map(e=>`<div class="item ${e.kind==='transfer'?'focus':''}"><b>${e.kind==='transfer'?(e.handover?'提前接班':'转场'):e.step}</b>　${at(e.begin)} – ${at(e.finish)}　${e.finish-e.begin} 分钟</div>`).join('');
 $('events').scrollTop=0
}
$('worker').onchange=e=>show(e.target.value);$('q').oninput=draw;
document.onclick=e=>{
 const a=e.target.closest('[data-person],[data-sample],[data-day],[data-idx]');if(!a)return;
 const x=a.dataset;
 if(x.sample)load(x.sample);
 if(x.day){filter=+x.day;draw()}
 if(x.idx){detail(+x.idx);$('segments').scrollIntoView({block:'nearest'})}
 if(x.person){const row=a.closest('[data-idx]');if(row)detail(+row.dataset.idx);show(x.person);$('roster').scrollIntoView({block:'nearest'})}
}
load('large')
</script></html>
