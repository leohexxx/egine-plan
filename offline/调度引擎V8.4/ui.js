'use strict';
const $=s=>document.querySelector(s), $$=s=>Array.from(document.querySelectorAll(s));
const db=JSON.parse($('#d').textContent),names=db.labels,ui=$('#canvas');
const col=['#167b77','#377ab0','#775fb3','#b56a2b'],tone=['#e0f4ee','#e4f0fc','#eee9fb','#ffefdc'];
const E=x=>String(x??'').replace(/[<>"'&]/g,k=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[k]));
const pill=(s,k='')=>`<span class="pill ${k}">${E(s)}</span>`,dot=(c,t)=>`<span><i class="dot" style="--c:${c}"></i>${E(t)}</span>`;
const btn=(act,t,cl='',id='',extra='')=>`<button data-act="${act}" class="${cl}" data-id="${E(id)}" ${extra}>${E(t)}</button>`;
const opts=(pairs,v)=>pairs.map(([k,t])=>`<option value="${E(k)}" ${String(v)===String(k)?'selected':''}>${E(t)}</option>`).join('');
const select=(id,items,v)=>`<select aria-label="${id}" id="${id}">${opts(items,v)}</select>`;
const tbl=(head,rows)=>`<table><thead><tr>${head.split(' ').map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')}</tbody></table>`;
const tm=n=>n==null?'—':(n>=1440?'次日 ':'')+String(Math.floor(n/60)%24).padStart(2,'0')+':'+String(n%60).padStart(2,'0');
const num=n=>Number(n.toFixed(2)), h=n=>num(n/60), period=e=>tm(e.begin)+'–'+tm(e.finish);
const signed=n=>n>0?'+'+num(n):String(num(n)),sum=a=>a.reduce((s,n)=>s+n,0),uniq=a=>[...new Set(a)],flat=r=>Object.values(r.crew).flat();
const by=(a,key)=>{let z={};for(let x of a)(z[x[key]]??=[]).push(x);return z};
const map=(a,k='id')=>Object.fromEntries(a.map(x=>[x[k],x]));
const kind=e=>e.locked?'锁定日修':({work:'施工',briefing:'交底',transfer:'转场',wait:'待命'})[e.kind]||e.kind;
const priority={P0:'必须',P1:'优先',P2:'可延期'},modeLabels={overview:'机组总览',orders:'项目甘特',staff:'人员甘特',loans:'借调与冲突',demand:'投入与工期'};
let C,P,O,W,A,B,base='unit',next='company',state={},pair=[],left=0,end=0,ax=0,conflictIDs=new Set(),rowsChanged=new Set(),working=false,notifyTimer;
const app=$('#panel'),shade=$('#shade'),tip=$('#tip');
function toast(t){clearTimeout(notifyTimer);$('#toast').innerText=t;$('#toast').hidden=false;notifyTimer=setTimeout(()=>$('#toast').hidden=true,4200)}
function close(){app.hidden=shade.hidden=tip.hidden=true}
function panel(title,sub,body){
 app.innerHTML=`<div class="phead"><div><small>${E(sub)}</small><h2>${E(title)}</h2></div>${btn('close','关闭 ×','sm')}</div><div class="body">${body}</div>`;
 app.hidden=shade.hidden=false;tip.hidden=true;app.scrollTop=0;app.querySelector('button').focus({preventScroll:true})
}
function setCase(id){
 C=db.cases.find(c=>c.id===id);P=map(C.plans,'plan');O=map(C.orders);W=map(C.workers);
 C.plans.forEach((p,i)=>p.color=col[i]);base='unit';next='company';initIndex();goto('overview')
}
function initIndex(){
 for(const [k,x] of Object.entries(C.variants)){
  x.events.sort((a,b)=>a.begin-b.begin||a.finish-b.finish);
  Object.defineProperty(x,'idx',{configurable:true,value:{orders:by(x.rows,'order'),people:by(x.events,'worker'),conf:by(x.conflicts,'worker'),key:k}})
 }
}
function resetPair(){
 A=C.variants[base];B=C.variants[next];pair=[A,B];
 conflictIDs=new Set(C.variants.isolated.conflicts.map(r=>r.worker));
 rowsChanged=new Set(C.orders.filter(o=>sig(A,o.id)!==sig(B,o.id)).map(o=>o.id))
}
const sig=(x,o,step)=>JSON.stringify((x.idx.orders[o]||[]).filter(r=>!step||step===r.step).map(r=>[r.step,r.begin,r.finish,Object.entries(r.crew).map(([k,v])=>[k,[...v].sort()]).sort()]).sort());
const badge=x=>x.executable?pill('可执行','ok'):x.conflicts.length?pill('仅诊断','bad'):pill('缺 '+x.metrics.holes+' 岗','warn');
function goto(view,options={}){close();state={view,query:'',filter:'all',pid:'',side:1,zoom:1,topic:'loans',trade:'',metric:'work',...options};draw()}
function namesFor(k){return names[k]||k}
function controls(){
 const options=Object.keys(C.variants).map(k=>[k,namesFor(k)]);
 $('#headinfo').textContent=[C.plans.length+' 台机组',C.orders.length+' 张委托单',sum(C.orders.map(o=>o.steps.length))+' 道工序',C.workers.length+' 人名册'].join('　 /　 ');
 $('#status').textContent=live?'本机引擎 · 合成样例':'离线交互 · 合成样例';
 $('#controls').innerHTML=`<label>样例 ${select('case',db.cases.map(c=>[c.id,c.title]),C.id)}</label>
 <label>调整前 ${select('before',options,base)}</label>${btn('swap','⇄','sm','','title="交换两套方案" aria-label="交换两套方案"')}
 <label>调整后 ${select('after',options,next)}</label><div class="grow"></div>${btn('summary','全部方案')}
 ${C.id==='four'?btn('support','试借人员','tint')+btn('run',working?'正在求解…':live?'重新排程':'如何重排','primary','',working?'disabled':''):btn('demo','手算说明','primary')}`;
 const m=A.metrics,n=B.metrics,ready=A.executable&&B.executable;
 let msg;
 if(C.id!=='four')msg=`${B.message}${C.id==='triTravel'?' 转场按 15 / 30 / 60 分钟计。':' 手算时转场设为零。'}`;
 else if(!ready)msg='独立试排共 '+conflictIDs.size+' 人涉及 '+C.variants.isolated.conflicts.length+' 处冲突。冲突班表仅供定位，不能据此计算净减员或工期收益。';
 else {
  const t=m.finish-n.finish;
  msg=`同批 100 单均通过复核。调整后${t?'最晚复机'+(t>0?'提前':'推迟')+Math.abs(t)+' 分钟':'最晚复机时刻不变'}，${n.loans?'有 '+n.loans+' 人跨检修单位施工':'无跨检修单位借调'}。${next==='trial'?'本次含临时条件，详见试算记录。':'去重人数按工号合并。'}`
 }
 $('#notice').innerHTML=`<div class="story ${ready?'':'problem'}">${badge(A)}<span>→</span>${badge(B)}<span>${E(msg)}</span><div class="grow"></div>${btn('conflicts','初排冲突 · '+conflictIDs.size+' 人 ›','sm')}</div>`;
 const metrics=C.id==='four'?[['施工去重','people','人'],['施工峰值','peak','人'],['累计停机','stop','台时'],['最晚复机','finish','时刻'],['转场','travel','人时'],['定修加班','overtime','人时']]:
 [['施工去重','people','人'],['缺口','holes','岗'],['跨单位支援','loans','人'],['最晚复机','finish','时刻'],['转场','travel','人时'],['加班','overtime','人时']];
 $('#cards').innerHTML=metrics.map(([title,k,u])=>{
  const valid=x=>x.executable||(['people','loans','holes'].includes(k)&&!x.conflicts.length);
  const val=v=>u==='时刻'?tm(v):u.endsWith('时')?h(v):v;
  const a=valid(A),b=valid(B),delta=n[k]-m[k],s=k==='finish'?signed(delta)+' 分钟':signed(val(delta))+' '+u;
  return `<div class="card"><small>${title}${u!=='时刻'?' · '+u:''}</small><div class="line"><span class="was">${a?val(m[k]):'—'}</span><span class="arr">→</span><strong>${b?val(n[k]):'—'}</strong></div><div class="delta ${a&&b&&delta&&k!=='loans'?(delta<0?'down':'up'):'muted'}">${!a||!b?'未齐套不计收益':!ready&&k!=='holes'?'仅列已分配人员':delta?s:'持平'}</div></div>`
 }).join('');
 $('#tabs').innerHTML=Object.entries(modeLabels).map(([k,t])=>btn('nav',t,k===state.view?'on':'',k)).join('');
 $('#actions').innerHTML=btn('changes','调整明细 · '+rowsChanged.size+' 单','tint sm')+btn('csv','导出对比 CSV','sm')
}
function tools(){
 const v=state.view;
 const plans=select('pid',[['','全部机组'],...C.plans.map(p=>[p.plan,p.unit])],state.pid);
 const search=`<input id="find" aria-label="检索" type="search" placeholder="${v==='orders'?'委托单 / 维标 / 工号':'工号 / 检修单位 / 任务'}" value="${E(state.query)}">`;
 const emp=select('filter',[['all','全部人员'],['borrow','跨单位支援'],['cross','跨机组施工'],['changed','安排有变'],['problem','初排冲突'],['out','退出本批'],['add','新加入']],state.filter);
 const zoom=`<div class="stack">${btn('zoom','−','sm','-1')}${btn('zoom','适宽','sm','0')}${btn('zoom','＋','sm','1')}</div>`;
 let bar='';
 if(v==='overview')bar=`<div class="legend">${dot('#6f879e','上 · '+namesFor(base))}${dot('#167b77','下 · '+namesFor(next))}${dot('#d0dce6','交付 / 试车')}${dot('#edf2f7','窗口余量')}</div><div class="grow"></div><small>点击工期条展开项目　·　虚线为停机截止</small>${zoom}`;
 if(v==='orders')bar=search+plans+select('filter',[['all','全部委托单'],['changed','排程有变化'],['problem','涉及初排冲突'],['hole','仍缺人'],...Object.entries(priority)],state.filter)+`<div class="grow"></div><small>橙框为变动工序 · 点工号看日程</small>${zoom}`;
 if(v==='staff')bar=search+plans+emp+`<div class="grow"></div><div class="legend">${C.plans.map(p=>dot(p.color,p.unit)).join('')}<span><i class="dot travel"></i>转场</span>${dot('#8591a1','日修')}</div>${zoom}`;
 const side=`<div class="stack">${pair.map((q,i)=>btn('side',(i?'后 · ':'前 · ')+namesFor(q.idx.key),state.side===i?'sm on':'sm',i)).join('')}</div>`;
 if(v==='loans')bar=`<div class="stack">${Object.entries({loans:'跨单位支援',conflict:'初排冲突',gap:'缺口',change:'工序变化'}).map(([k,t])=>btn('topic',t,state.topic===k?'sm on':'sm',k)).join('')}</div>${search}<div class="grow"></div>${['gap','loans'].includes(state.topic)?side:''}`;
 if(v==='demand')bar=plans+select('metric',Object.entries(curves),state.metric)+(state.metric==='work'?select('trade',[['','全部工种'],...uniq(C.workers.flatMap(w=>Object.keys(w.trades))).map(t=>[t,t])],state.trade):'')+`<div class="grow"></div><small>按半小时取峰值，人数按工号去重　·　下表为整批统计</small>`;
 $('#tools').innerHTML=bar
}
function draw(){resetPair();controls();tools();paint(true)}
const tagPlan=pid=>P[pid]?dot(P[pid].color,P[pid].unit):'日修',workerButton=w=>btn('worker',w,'link',w),ordButton=o=>O[o]?btn('order',o,'link',o):E(o);
function paint(top=false){
 tip.hidden=true;if(top){ui.scrollTop=0;ui.scrollLeft=0}
 $('#foot').innerHTML='';
 if(state.view==='loans')return details();
 if(state.view==='demand')return demand();
 gantt()
}
function shape(){
 const v=state.view,overview=v==='overview',jobs=v==='orders',four=C.id==='four';
 left=Math.min(...C.plans.map(p=>p.begin));end=Math.max(...C.plans.map(p=>p.begin+p.window));
 if(v==='staff'){left=Math.min(left,...pair.flatMap(x=>x.events.map(e=>e.begin)));end=Math.max(end,...pair.flatMap(x=>x.events.map(e=>e.finish)))}
 left=Math.floor(left/30)*30;end=Math.ceil(end/30)*30;
 const colL=parseInt(getComputedStyle(document.body).getPropertyValue('--left'));
 const right=innerWidth<=640?0:overview?153:jobs?0:110;
 const tick=four?60:30;
 ax=Math.max(Math.floor(ui.clientWidth-colL-right-1),(end-left)/tick*(jobs?184:overview?48:60))*state.zoom;
 const tickWide=tick*ax/(end-left);
 const rule=`--right:${right}px;--axis:${ax}px;--grid:${tickWide}px;--h:${overview?Math.min(72,Math.max(34,Math.floor((ui.clientHeight-50)/(C.plans.length*2)))):jobs?118:48}px`;
 const ticks=Array.from({length:(end-left)/tick},(_,i)=>`<i style="left:${i*tickWide}px"></i>${i===(end-left)/tick-1&&tickWide<82?'':`<span style="left:${i*tickWide}px">${tm(left+i*tick)}</span>`}`).join('');
 return `<div class="sheet ${overview?'summ':''}" style="${rule}"><div class="axis"><div class="left">${overview?'机组 / 停机窗口':jobs?'标准项目 / 委托单':'人员 / 所属单位'}</div><div class="ticks">${ticks}<span class="end">${tm(end)}</span></div>${right?`<div class="rightcol">${overview?'复机 · 人数 · 峰值':'施工 / 转场'}</div>`:''}</div>`
}
const X=t=>ax*(t-left)/(end-left),pos=(a,b)=>`left:${X(a)}px;width:${Math.max(1,X(b)-X(a))}px`;
function lane(info,tracks,right=''){
 return `<div class="lane"><div class="left has">${info}<div class="levels"><span>前</span><span>后</span></div></div><div class="tracks">${tracks.map((x,i)=>`<div data-side="${i}" class="track ${i?'after':'before'}">${x}</div>`).join('')}</div>${right?`<div class="rightcol">${right}</div>`:''}</div>`
}
const planEvents=(x,id)=>x.events.filter(e=>e.plan===id&&e.kind==='work');
function overviewRow(p){
 const a=p.begin,b=a+p.window;
 const info=`<div class="line">${btn('unit',p.unit,'link',p.plan)}${p.key_unit?pill('重点','warn'):''}</div><small>${p.plant} · ${p.plan} · ${A.byPlan[p.plan].count} 单</small><small>${tm(a)} – ${tm(b)}</small>`;
 const tracks=pair.map((x,i)=>{
  const m=x.byPlan[p.plan],z=m.finish,r=z-p.restart,start=a+p.delivery;
  const width=t=>100*t/p.window;
  const valid=x.executable,ev=planEvents(x,p.plan);
  const values=[];for(let t=start;t<r;t+=15)values.push(ev.filter(e=>e.begin<=t&&e.finish>t).length);
  const hi=Math.max(1,...values),profile=values.map((n,j)=>`<rect x="${j*10}" y="${40-40*n/hi}" width="10.1" height="${40*n/hi}" fill="#ffffff" opacity=".18"/>`).join('');
  const summary=valid?`${tm(start)} – ${tm(r)}　·　停机 ${h(z-a)} h　·　窗口余量 ${b-z} 分`:m.holes?'尚缺 '+m.holes+' 个岗位，无法确认复机':'仅为安排草案，不能据此确认复机';
  return `<div class="win" style="${pos(a,b)}">
   <div class="pad" style="width:${width(p.delivery)}%"></div>
   <div class="load" style="left:${width(p.delivery)}%;width:${width(r-start)}%;--c:${p.color};${valid?'':'background:#b56a45'}">
   <svg viewBox="0 0 ${values.length*10} 40" preserveAspectRatio="none">${profile}</svg>
   <button class="stamp" data-act="unit" data-id="${p.plan}" data-tip="${E(p.unit+' · '+namesFor(x.idx.key)+'　'+summary)}"><span>${valid?'停机 '+h(z-a)+' h':m.holes?'缺 '+m.holes+' 岗':'待协调'}</span><span class="when">${X(r)-X(start)>187&&valid?'复机 '+tm(z):''}</span></button></div>
   <div class="tail" style="left:${width(r-a)}%;width:${width(p.restart)}%"></div><div class="spare" style="left:${width(z-a)}%;right:0">${b-z>=90&&valid?'余 '+h(b-z)+' h':''}</div></div>
   <i class="limit" style="left:${X(b)-2}px"></i>`
 });
 return lane(info,tracks,pair.map(x=>{
  const m=x.byPlan[p.plan];return `<div><b>${x.executable?tm(m.finish):'待确认'}</b>　${m.people} 人 · ${x.executable?m.peak:'—'}</div>`
 }).join(''))
}


function activity(x,w){return x.idx.people[w]||[]}
function tasks(x,w){return activity(x,w).filter(e=>e.kind==='work'&&!e.locked)}
const problemOrders=()=>new Set(C.variants.isolated.incident);
const includes=s=>String(s).toLowerCase().includes(state.query.toLowerCase().trim());
function peopleRows(){
 const k=state.filter;
 return C.workers.filter(w=>{
  const id=w.id,all=pair.flatMap(x=>activity(x,id)),relevant=pair.flatMap(x=>tasks(x,id));
  return (!state.pid||all.some(e=>e.plan===state.pid))&&(!state.query||includes([id,w.main,w.company,...all.map(e=>e.order)]))&&
   (k==='all'||k==='borrow'&&relevant.some(e=>e.borrow)||k==='cross'&&pair.some(x=>uniq(tasks(x,id).map(e=>e.plan)).length>1)||k==='changed'&&JSON.stringify(activity(A,id))!==JSON.stringify(activity(B,id))||k==='problem'&&conflictIDs.has(id)||k==='out'&&tasks(A,id).length&&!tasks(B,id).length||k==='add'&&tasks(B,id).length&&!tasks(A,id).length)
 }).sort((a,b)=>Number(conflictIDs.has(b.id))-Number(conflictIDs.has(a.id))||a.id.localeCompare(b.id))
}
function staffRow(w){
 const id=w.id,ls=pair.map(x=>activity(x,id)),over=ls.some(events=>events.some((e,i)=>i&&events[i-1].finish>e.begin));
 const info=`<div class="line">${workerButton(id)}${conflictIDs.has(id)?pill('初排冲突','warn'):''}</div><small>${w.company} · ${w.main}</small>`;
 return lane(info,ls.map((events,i)=>{
  const free=[];
  const slots=events.map(e=>{let j=free.findIndex(t=>t<=e.begin);if(j<0)j=free.length;free[j]=e.finish;return j});
  const ht=over?Math.max(7,40/Math.max(1,free.length)):31;
  return events.map((e,j)=>{
   const hit=pair[i].idx.conf[id]?.some(c=>[c.a,c.b].includes(e.order)&&e.begin<=c.finish&&e.finish>=c.begin);
   const desc=`${id} · ${period(e)}　${kind(e)}\n${e.origin?e.origin+' → ':''}${e.order} / ${e.step}　${e.trade}${e.borrow?'　跨单位':''}\n${e.overtime?'含加班 '+e.overtime+' 分钟':''}`;
   return `<button class="segment ${e.kind==='transfer'?'travel':e.kind==='briefing'?'talk':''} ${e.overtime?'ot':''} ${hit?'collision':''}" data-act="worker" data-id="${id}" data-tip="${E(desc)}" style="${pos(e.begin,e.finish)};--c:${P[e.plan]?.color||'#8591a1'};height:${ht}px;top:${(over?3:8)+slots[j]*ht}px">${X(e.finish)-X(e.begin)>27?(e.kind==='work'&&!e.locked?P[e.plan].unit:kind(e)):''}</button>`
  }).join('')||'<small style="padding:14px;display:inline-block">未派工</small>'
 }),ls.map((arr,i)=>{
  const total=kind=>sum(arr.filter(e=>e.kind===kind&&!e.locked).map(e=>e.finish-e.begin));
  return `<div>${pair[i].conflicts.length?'仅诊断':total('work')+' / '+total('transfer')+' 分'}</div>`
 }).join(''))
}
function orderRows(){
 const k=state.filter,prob=problemOrders();
 return C.orders.filter(o=>(!state.pid||o.plan===state.pid)&&(!state.query||includes([o.standard,o.id,o.company,o.equipment,...pair.flatMap(x=>x.idx.orders[o.id].flatMap(flat))]))&&
 (k==='all'||k===o.priority||k==='problem'&&prob.has(o.id)||k==='changed'&&rowsChanged.has(o.id)||k==='hole'&&pair.some(x=>x.gaps.some(g=>g.order===o.id))))
}
function orderRow(o){
 const p=P[o.plan],info=`<div class="line">${ordButton(o.id)} ${pill(priority[o.priority])}</div><small>${o.standard}</small><small>${p.unit} · ${o.company}</small>
 <small>${o.equipment}</small>${rowsChanged.has(o.id)?pill('有变动','warn'):pill('相同')}`;
 return lane(info,pair.map(x=>{
  const rs=x.idx.orders[o.id].map(r=>{
   const s=o.steps.find(s=>s.id===r.step);
   const j=s.id==='检测'?0:['自然等待','施焊'].includes(s.id)?1:.5;
   return {...r,s,cx:X(r.begin)+3,cy:4+j*55,w:X(r.finish)-X(r.begin)-6}
  });
  const lines=rs.flatMap(a=>rs.filter(b=>a.s.end===b.s.start||a.s===b.s&&a.finish===b.begin).map(b=>{
   const x1=a.cx+a.w,y1=a.cy+25,x2=b.cx,y2=b.cy+25;
   return `<path d="M${x1} ${y1} H${x1+2} V${y2} H${x2}" fill="none" stroke="#7a8c9b" stroke-width="1.5"/><path d="M${x2-5} ${y2-3}l5 3-5 3Z" fill="#5b7285"/>`
  })).join('');
  return `<svg class="flow" width="${ax}" height="117">${lines}</svg>`+rs.map(r=>{
   const idx=r.s.kind==='wait'?2:r.crew['钳工']?0:r.crew['焊工']?3:1;
   const open=x.gaps.some(g=>g.order===o.id&&g.step===r.step);
   const label=flat(r).map(workerButton).join('')||(open?pill('缺人','bad'):'无人占用');
   const diff=sig(A,o.id,r.step)!==sig(B,o.id,r.step);
   return `<div role="button" tabindex="0" class="packet ${diff?'changed':''}" style="--fg:${col[idx]};--bg:${tone[idx]};top:${r.cy}px;left:${r.cx}px;width:${r.w}px;height:50px" data-tip="${E(period(r)+'　'+o.id+' / '+r.step+'\n节点 '+r.s.start+' → '+r.s.end+'　'+flat(r).join(' '))}" data-act="order" data-id="${o.id}"><div class="op">${r.step} ${r.w>130?tm(r.begin):''}</div><div class="crew">${label}</div></div>`
  }).join('')
 }))
}
function gantt(){
 $('#foot').innerHTML=btn('top','回顶部','sm');
 const begin=shape(),v=state.view,overview=v==='overview',orders=v==='orders';
 const list=overview?C.plans:orders?orderRows():peopleRows();
 const fn=overview?overviewRow:orders?orderRow:staffRow;
 ui.innerHTML=list.length?begin+list.map(fn).join('')+'</div>':'<div class="empty">没有符合条件的记录</div>';
 $('#foot').innerHTML=`<span>共 ${list.length} ${overview?'台机组':orders?'张委托单':'名人员'}　·　上行调整前，下行调整后</span><span>${overview?'条内深浅表示施工并发量，灰色斜纹为停机交付，青色斜纹为试车':orders?'自然等待不占用人员　·　工序块间留白用于画线':'橙色下边为加班　·　虚线框为交底　·　日修计入工时约束'}</span>${btn('top','回顶部','sm')}`
}
const crewText=r=>Object.entries(r.crew).map(([t,ids])=>t+' '+ids.join('、')).join(' / ')||'自然等待';
const rowText=(x,id,step)=>x.idx.orders[id].filter(r=>r.step===step).map(r=>period(r)+' '+crewText(r)).join('；');
function changes(){
 return C.orders.filter(o=>rowsChanged.has(o.id)).flatMap(o=>o.steps.filter(s=>sig(A,o.id,s.id)!==sig(B,o.id,s.id)).map(s=>[o.plan,o.id,s.id,rowText(A,o.id,s.id),rowText(B,o.id,s.id)]))
}
function details(){
 const x=pair[state.side],topic=state.topic;
 let head,list;
 if(topic==='conflict'){
  head='工号 初排冲突 时间 任务甲 任务乙 调整后';
  list=C.variants.isolated.conflicts.map(e=>[workerButton(e.worker),pill(e.reason,'bad'),period(e),ordButton(e.a)+' '+e.left,ordButton(e.b)+' '+e.right,B.conflicts.length?'仍为独排':B.executable?pill('已复核','ok'):pill('整批缺人','warn')])
 }else if(topic==='gap'){
  head='计划 任务 工序 需要时段 工种 缺口';
  list=x.gaps.map(e=>[tagPlan(O[e.order].plan),ordButton(e.order),e.step,period(e),e.trade,pill(e.count+' 人','bad')]);
 }else if(topic==='change'){
  head='机组 委托单 工序 调整前 调整后';
  list=changes().map(([p,id,s,a,b])=>[tagPlan(p),ordButton(id),s,a,b])
 }else{
  head='工号 调出单位 接收单位 机组 任务 工序 岗位 施工时段 加班';
  list=x.events.filter(e=>e.borrow).map(e=>[workerButton(e.worker),W[e.worker].company,O[e.order].company,tagPlan(e.plan),ordButton(e.order),e.step,e.trade,period(e),e.overtime+' 分']);
 }
 list=list.filter(r=>includes(r.join(' ').replace(/<[^>]+>/g,'')));
 ui.innerHTML=list.length?tbl(head,list):`<div class="empty">${topic==='gap'?'本方案没有显式空岗，请同时查看冲突核查。':'当前条件下没有记录。'}</div>`;
 $('#foot').innerHTML=`<span>共 ${list.length} 条　${topic==='loans'?'同一人可支援多段，方案共 '+x.metrics.loans+' 名跨单位施工人员':topic==='conflict'?'按独立试排定位，不等同于需要增援的人数':'按当前所选方案对比'}</span>${btn('top','回顶部','sm')}`
}
const curves={work:'施工并发',busy:'施工与转场',all:'含交底和待命',loans:'跨单位人员',transfer:'转场人数',gap:'岗位缺口'};
function demand(){
 const ts=[];for(let t=Math.min(...C.plans.map(p=>p.begin));t<Math.max(...C.plans.map(p=>p.begin+p.window));t+=30)ts.push(t);
 const values=pair.map(x=>{
  const k=state.metric;
  if(k==='gap')return ts.map(t=>sum(x.gaps.filter(e=>(!state.pid||O[e.order].plan===state.pid)&&e.begin<t+30&&e.finish>t).map(e=>e.count)));
  const events=x.events.filter(e=>!e.locked&&(!state.pid||e.plan===state.pid)&&(
   k==='work'?e.kind==='work'&&(!state.trade||state.trade===e.trade):k==='busy'?['work','transfer'].includes(e.kind):k==='loans'?e.borrow:k==='transfer'?e.kind==='transfer':true));
  return ts.map(t=>Math.max(...[t,...events.filter(e=>e.begin>t&&e.begin<t+30).map(e=>e.begin)].map(q=>new Set(events.filter(e=>e.begin<=q&&e.finish>q).map(e=>e.worker)).size)))
 });
 const high=4*Math.ceil(Math.max(1,...values.flat())/4),X=i=>50+i*1050/ts.length,Y=n=>192-n*162/high;
 const axes=Array.from({length:5},(_,i)=>`<path d="M50 ${Y(high*i/4)}H1100" stroke="#d7e3eb"/><text x="40" y="${Y(high*i/4)+4}" text-anchor="end">${num(high*i/4)}</text>`).join('');
 const chart=axes+values.map((row,j)=>`<path d="${row.map((v,i)=>`${i?'V':'M'+X(0)+' '}${Y(v)}H${X(i+1)}`).join('')}" stroke="${j?'#00796c':'#738da7'}" stroke-width="3" fill="none" stroke-dasharray="${j?'':'6 3'}"/>`).join('')+
 ts.map((t,i)=>`${i%2&&ts.length>18?'':`<text x="${X(i)}" y="219">${tm(t)}</text>`}<rect x="${X(i)}" y="18" width="${X(1)-X(0)}" height="180" fill="transparent" data-tip="${tm(t)}–${tm(t+30)}　前 ${values[0][i]} 人 / 后 ${values[1][i]} 人"/>`).join('');
 const per=[...C.plans,{plan:null,unit:'全公司'}].map(p=>{
  const ms=pair.map(x=>p.plan?x.byPlan[p.plan]:x.metrics);
  const line=(fn,needs=true)=>ms.map((m,i)=>needs&&!pair[i].executable?'—':fn(m)).join(' → ');
  return [p.unit,line(m=>m.people,false),line(m=>m.peak),line(m=>m.loans,false),line(m=>h(m.travel)),line(m=>h(m.overtime)),line(m=>tm(m.finish)),line(m=>h(p.plan?m.finish-p.begin:m.stop))]
 });
 const dept=uniq([...C.workers.map(w=>w.company),...C.orders.map(o=>o.company)]).sort().map(d=>{
  const lines=pair.map(x=>{
   const jobs=x.events.filter(e=>e.kind==='work'&&!e.locked);
   const ws=jobs.filter(e=>W[e.worker].company===d);
   const n=es=>new Set(es.map(e=>e.worker)).size;
   return [n(ws),n(ws.filter(e=>e.borrow)),n(jobs.filter(e=>e.borrow&&O[e.order].company===d)),h(sum(ws.map(e=>e.finish-e.begin))),x.executable?h(sum(x.events.filter(e=>!e.locked&&W[e.worker].company===d).map(e=>e.overtime))):'—']
  });return [d,...lines[0].map((v,i)=>v+' → '+lines[1][i])]
 });
 ui.innerHTML=`<div class="wrap"><h3>${curves[state.metric]} · ${P[state.pid]?.unit||'全部机组'} / ${state.metric==='work'&&state.trade||'全部工种'}</h3><div class="legend">${dot('#738da7',namesFor(base))}${dot('#00796c',namesFor(next))} ${pair.every(x=>x.executable)?'':'缺岗仅画已派人员，冲突仅为草案'}</div>
 <div class="scroll"><svg class="chart" viewBox="0 0 1140 228" font-size="12" fill="#516880">${chart}</svg></div>
 <h3>各机组及公司合计　<small>调整前 → 调整后，统计全工种。公司累计停机按台小时相加。</small></h3><div class="scroll">${tbl('机组 去重人数 施工峰值 跨单位借入 转场人时 加班人时 复机时刻 停机小时',per)}</div>
 <h3>各检修单位　<small>按人员归属统计，借入按委托单接收单位统计</small></h3><div class="scroll">${tbl('检修单位 施工人数 借出人数 借入人数 本部人员施工人时 本部人员加班人时',dept)}</div></div>`;
 $('#foot').textContent='公司人数按人员编号去重。峰值取同一时刻的人数。施工时间不含交底和转场，加班不含锁定日修。'
}


function worker(w){
 const a=W[w],problems=C.variants.isolated.idx.conf[w]||[];
 const rows=x=>activity(x,w).map(e=>[period(e),tagPlan(e.plan),kind(e),ordButton(e.order),E(e.step),e.borrow?pill('借调','ok'):e.trade||'—',e.overtime||'—']);
 panel(w+'　'+a.main,a.company+' · 合成人员编号',`<div class="pillbox">${Object.entries(a.trades).map(([k,g])=>pill(k+g+' 级')).join('')}${pill('项目履历 '+(a.history||[]).length+' 条')}</div>
 <p>正常班次　${a.normal.map(([s,t])=>tm(s)+'–'+tm(t)).join(' / ')}　${(a.unavailable||[]).map(([s,t])=>tm(s)+'–'+tm(t)+' 不可用').join(' ')}</p>
 <div class="quick">${btn('showStaff','定位人员甘特','tint',w)}${C.id==='four'&&live?btn('block','试设不可用','',w):''}</div>
 ${problems.length?`<div class="alert">各机组独排时有 ${problems.length} 处冲突。${problems.map(c=>`<p>${period(c)}　${c.reason}　${ordButton(c.a)} / ${ordButton(c.b)}</p>`).join('')}</div>`:''}
 ${pair.map((x,i)=>{
 const es=activity(x,w).filter(e=>!e.locked),mins=k=>sum(es.filter(e=>e.kind===k).map(e=>e.finish-e.begin));
 return `<h3>${i?'后':'前'} · ${namesFor(x.idx.key)}　${badge(x)}</h3>
 <small>${x.conflicts.length?'冲突诊断，累计工时不作执行依据':`施工 ${mins('work')} 分　转场 ${mins('transfer')} 分　交底 ${mins('briefing')} 分　加班 ${sum(es.map(e=>e.overtime))} 分`}</small>
 <div class="scroll">${activity(x,w).length?tbl('时段 机组 类别 任务 工序 岗位 加班分',rows(x)):'未分配施工任务'}</div>`
 }).join('')}
 <p>履历仅代表参加过该标准项目。日修参与工时与可用性校验，单独列示。排程空档还需核对资格、往返和休息。</p>`)
}
function order(id){
 const o=O[id];
 const meeting=x=>(x.briefings||[]).find(m=>m.plan===o.plan&&m.team===o.team);
 panel(o.standard,id+' · '+P[o.plan].unit+' · '+o.company,`<div class="pillbox">${pill(priority[o.priority])}${pill(o.equipment)}${o.locked?pill('锁定','warn'):''}</div>
 <div class="quick">${btn('showOrder','在项目图定位','tint',id)}${C.id==='four'&&live?btn('edge','设为前置项目','',id):''}</div>
 ${pair.map((x,i)=>{
 const talk=meeting(x);
 return `<h3>${i?'后':'前'} · ${namesFor(x.idx.key)}　${badge(x)}</h3>
 ${o.briefing&&talk?`<p>集中交底　${period(talk)}　${talk.team}　${talk.workers.length} 人</p>`:''}
 <div class="scroll">${tbl('节点 工序 时段 岗位及要求 实派',x.idx.orders[id].slice().sort((a,b)=>a.begin-b.begin).map(r=>{
  const s=o.steps.find(s=>s.id===r.step);
  return [s.start+' → '+s.end,r.step,period(r),Object.entries(s.crew).map(([t,n])=>t+' × '+n+(s.grades?.[t]?'　'+s.grades[t][0]+'级以上 '+s.grades[t][1]+'人':'')).join(' / ')||'自然等待',flat(r).map(workerButton).join(' ')||(Object.keys(s.crew).length?pill('缺人','bad'):'无人占用')]
 }))}</div>`
 }).join('')}
 <p>相同起始节点允许并行。汇合节点要等所有前置完成。分段施工分别列出人员和时间。</p>`)
}
function summary(){
 const all=Object.values(C.variants);
 panel('全部方案',C.title,`<p>点击任意方案切换“调整后”。同一场景始终锁定停机时间及委托单清单。</p><div class="scroll">
 ${tbl('方案 状态 施工人数 借入 停机台时 转场人时 加班人时',all.map(x=>{
  const m=x.metrics;return [btn('switch',namesFor(x.idx.key),'link',x.idx.key),badge(x),x.conflicts.length?'—':m.people,x.conflicts.length?'—':m.loans,...['stop','travel','overtime'].map(k=>x.executable?h(m[k]):'—')]
 }))}</div>${C.id==='four'?`<h3>比较范围</h3><p>单位自平衡只允许使用负责该委托单的检修单位在册人员。只换人不调时固定自平衡方案的工序时刻，尝试合并人员。公司少借调最多使用 2 名外单位三级焊工。公司统筹放开单位限制。</p><p>V8.1 和 V8.2 是旧版留档的同一批样例。前三种调时策略均按累计停机优先，其次比较加班与转场之和、去重人数。方案为限时搜索可行解。</p>`:`<p>${E(C.description)}</p>`}
 <h3>查看差异</h3><div class="quick">${btn('changes','工序及人员变化','tint')}${btn('conflicts','独立初排冲突') }${btn('nav','进入投入与工期','','demand')}</div>`)
}
function changePanel(){
 const a=A.metrics,b=B.metrics,remove=a.ids.filter(w=>!b.ids.includes(w)),add=b.ids.filter(w=>!a.ids.includes(w));
 const list=changes(),valid=pair.every(x=>x.executable);
 const kpi=(title,u,v,unit)=>[title,u,v,signed(v-u)+' '+unit];
 panel('调整明细',namesFor(base)+' → '+namesFor(next),`<div class="quick">${badge(A)} → ${badge(B)}</div>
 ${pair.some(x=>x.trialRecord)?`<div class="note">${E(trialRecord.note)}<br>${E(trialRecord.conditions)}${trialRecord.param.edges.map(l=>{
 const time=x=>tm(Math.max(...x.idx.orders[l.from].filter(r=>r.step===l.end).map(r=>r.finish)))+' / '+tm(Math.min(...x.idx.orders[l.to].filter(r=>r.step===l.start).map(r=>r.begin)));
 return `<p>${ordButton(l.from)} → ${ordButton(l.to)}　前置完 / 后置开<br>原对照　${time(A)}　调整后　${time(B)}</p>`
 }).join('')}</div>`:''}
 ${valid?`<div class="scroll">${tbl('全公司 调整前 调整后 差值',[
 kpi('施工人数',a.people,b.people,'人'),kpi('跨单位施工',a.loans,b.loans,'人'),kpi('跨机组施工',a.cross,b.cross,'人'),
 kpi('施工峰值',a.peak,b.peak,'人'),kpi('含转场、交底占用峰值',a.busyPeak,b.busyPeak,'人'),
 ...[['work','施工'],['travel','转场'],['brief','交底'],['wait','待命'],['overtime','定修加班']].map(([k,t])=>kpi(t,h(a[k]),h(b[k]),'人时')),
 kpi('累计停机',h(a.stop),h(b.stop),'台时'),kpi('首停至末复机',h(a.span),h(b.span),'小时')])}</div>
 <h3>人员进出</h3>${[['退出本批',remove],['新加入',add]].map(([t,l])=>`<p>${t} ${l.length} 人　${l.map(workerButton).join(' ')}</p>`).join('')}<small>退出本批不代表可直接借出，需要复核资格、占用及往返时间。</small>`:
 `<div class="alert">有一方尚未通过整批复核，不能把少排岗位算成减员或工期收益。</div>${btn('gaps','查看缺口','sm')}`}
 <h3>${rowsChanged.size} 张单有变化 · ${list.length} 道工序</h3>
 <div class="quick">${btn('changesTable','逐项核对','tint')}${btn('csv','导出对比 CSV')}</div>
 ${list.slice(0,14).map(([p,id,s,u,v])=>`<p>${ordButton(id)} · ${s}<br>前　${u}<br>后　${v}</p>`).join('')}
 `)
}
function help(){
 panel('使用说明','V8.4 · 固定窗口、同一清单',`
 <h3>1　从两套班表开始</h3><p>顶部可任选调整前和调整后。机组总览按统一时间轴画出交付、作业区间和试车，剩余部分为窗口余量。每台机组都可以点击查看委托单、工序和工号。人员甘特图按机组着色，遇到冲突可点进人员日程查看原因。</p>
 <h3>2　先核对冲突，再比较指标</h3><p>各机组独立试排会重复使用共享人员。将工序和交底合并，检查重复占用以及相邻任务的转场缺口。初排冲突清单用于诊断。整批方案重新计算完整的转场、员工工时与资质后才会标为可执行。</p>
 <p>按人员编号去重。施工统计不含自然等待、交底和转场。定修加班包含交底和转场在正常班外的部分，排除 50 条锁定日修本身。转场记入到达任务。停机按各自停机时间至预计复机计算，累计值按台相加。</p>
 <h3>3　三机组校准</h3><p>甲、丙同时需要 5 名焊工。乙有 1 人锁定、2 人可后移。先用零转场验算，再切换 6 人且含转场样例，检查能否按时返回。缺岗一律保留，不自动延期。</p>
 <h3>4　四机组试算</h3><p>调时模式固定 J100K 的 100 单、500 道工序、180 人和 4 个停机窗口。样例含 3 家单位，精轧为重点。转场参数为同机不同设备 15 分钟、同厂不同机组 30 分钟、跨厂 60 分钟。限制借调模式只向酸轧和镀锌开放少量三级焊工。</p>
 <p>${live?'在“重新排程”可临时增加搭接、禁用人员时段并重新计算。重新排程结果只保留在本页面中，离开前可导出。':'当前为离线可交互快照。重新求解或试借人员，请双击同目录的“启动联合调度.cmd”，在打开的新页面操作。'}</p>
 <div class="note">只在合成数据中试算，不向生产系统写入。数字为可行候选值，未证明最优。停机日期固定，休息日偏好不改变本轮试验。</div>`)
}
function demo(){
 panel('三机组手工复算',C.title,`<p>${E(C.description)}</p><p>甲需要 3 人，丙需要 2 人。乙的 B001 锁定，B002 与 B003 的原任务可后移。</p>
 ${tbl('方案 甲获得 丙获得 仍缺 状态',Object.entries(C.variants).filter(([k])=>k!=='isolated').map(([k,x])=>[names[k],x.byPlan.J1.people,x.byPlan.J3.people,x.metrics.holes,badge(x)]))}
 <h3>调整支援的另一种分配</h3><p>${C.variants.company.alternatives.map(t=>'甲 '+t.J1+' 人，丙 '+t.J3+' 人').join('　/　')}</p>
 <p>直接支援与内部调整是两次独立测算，借出人数不能相加。上限受 1 个锁定岗位与必要往返时间限制。</p>${btn('demoCompare','对照直接支援和调时支援','primary')}`)
}
function download(s,file,mime='application/json'){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([s],{type:mime}));a.download=file;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)
}
function exportDiff(){
 const data=[['前方案','后方案','计划号','机组','委托单','工序','前时刻及分工','后时刻及分工']];
 for(let [p,id,s,u,v] of changes())data.push([namesFor(base),namesFor(next),p,P[p].unit,id,s,u,v]);
 download('\uFEFF'+data.map(r=>r.map(x=>'"'+String(x).replaceAll('"','""')+'"').join(',')).join('\r\n'),'V84-'+C.id+'-工序变化.csv','text/csv;charset=utf-8')
}
function offline(){panel('启用本机引擎','当前为可直接浏览的离线快照',`<p>双击交付目录里的 <b>启动联合调度.cmd</b>，用浏览器打开 <a href="http://127.0.0.1:18744/" rel="noopener" target="_blank">本机联排工作台</a>。该入口支持临时添加工序搭接、人员不可用和直接支援查询。离线页内可以直接切换查看已验收方案。</p>`)}
const field=(label,control)=>`<label class="field">${label}${control}</label>`,int=(id,n,max=60)=>`<input type="number" id="${id}" value="${n}" min="1" max="${max}">`;
const times=(id,n)=>select(id,Array.from({length:73},(_,i)=>[360+i*15,tm(360+i*15)]),n);
const val=id=>$('#'+id).value;
async function post(api,param){
 const r=await fetch('/api/'+api,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(param)});
 const data=await r.json();if(!r.ok)throw Error(data.message||'请检查输入');return data
}
function support(){
 if(!live)return offline();
 const companies=uniq(C.workers.map(w=>w.company)).sort().map(v=>[v,v]);
 panel('可直接支援多少人','原班表不动 · 试借新岗位',`<div class="line">${field('作为依据的班表',select('borrowKey',['unit','local','company','fixed','v81','v82'].map(k=>[k,names[k]]),['isolated','trial'].includes(next)?'company':next))}${field('目标机组',select('borrowPlan',C.plans.map(p=>[p.plan,p.unit]),'J2'))}</div>
 <div class="line">${field('调出单位',select('source',[['','所有其他单位'],...companies],''))}${field('接收单位',select('dest',companies,'检修二部'))}</div>
 <div class="line">${field('工种',select('role',['钳工','焊工','电工'].map(t=>[t,t]),'钳工'))}${field('最低等级',int('grade',1,3))}${field('需要人数',int('need',3,180))}</div>
 <div class="line">${field('需要开始',times('fromTime',840))}${field('需要结束',times('toTime',870))}</div>
 <p>核对前后任务、当班时间、资质及往返。目标按机组内另一台设备估算。只作临时容量查询，不占用人、不改变已排工序或追加交底。</p>
 ${btn('query','查询并复核','primary')}<div id="answer"></div>`)
}
async function query(){
 const answer=$('#answer'),key=val('borrowKey');
 const request={plan:val('borrowPlan'),company:val('dest'),source:val('source'),begin:+val('fromTime'),finish:+val('toTime'),grade:+val('grade'),count:+val('need'),trade:val('role')};
 answer.innerHTML='<p>复核中…</p>';
 try{
  const d=await post('support',{key,request});
  answer.innerHTML=`<div class="note">${names[key]} · ${request.trade} ${period(request)}　合格 ${d.eligible.length} 人，推荐 ${d.recommended.length} 人，缺 ${d.shortage} 人</div>
  <div class="scroll">${tbl('工号 调出单位 推荐 去程分 后续转场分 转场变化 加班变化',d.eligible.map(x=>[btn('borrower',x.worker,'link',x.worker,`data-key="${key}"`),x.company,d.recommended.includes(x.worker)?pill('推荐','ok'):'备选',x.approach,x.onward,signed(x.travel),signed(x.overtime)]))}</div>
  <details><summary>未推荐原因 · ${d.rejected.length} 人</summary>${d.rejected.map(x=>`<p>${btn('borrower',x.worker,'link',x.worker,`data-key="${key}"`)}　${E(x.reason)}</p>`).join('')}</details>`
 }catch(e){answer.innerHTML=`<div class="alert">${E(e.message)}</div>`}
}


let edits=[],blocks=[],scope='company',budget=12,prefer=true,trialRecord=null;
function setup(pre='',wid=''){
 if(!live)return offline();
 const orders=C.orders.map(o=>[o.id,o.id]),pick=pre||'精轧-03',to='酸轧-12';
 const steps=(id,s)=>O[id].steps.map(t=>[t.id,t.id]);
 panel('重新排程','四机组 · 固定停机窗口 · 同一批 100 单',`
 <div class="line">${field('调度范围',select('scope',['unit','local','company'].map(k=>[k,names[k]]),scope))}${field('预算（秒）',int('budget',budget))}</div>
 <label><input type="checkbox" id="reuse" ${prefer?'checked':''}> 先复核对应范围的历史班表</label>
 <p>同一输入可直接回放。若改变条件，旧班表必须通过新约束复核。关掉此选项可从头求解。目标优先减少累计停机，再看加班与转场之和、人数。</p>
 <h3>增加工序搭接</h3><small>原维标与搭接保留。先完成前置，再开始后置，多条前置须全部完成。</small>
 <div class="line">${field('前置单',select('from',orders,pick))}${field('结束工序',select('end',steps(pick),'拆卸'))}</div>
 <div class="line">${field('后置单',select('to',orders,to))}${field('开始工序',select('start',steps(to),'试验'))}${btn('addEdge','添加搭接','tint')}</div>
 <h3>人员临时不可用</h3><div class="line">${field('人员',select('wid',C.workers.map(w=>[w.id,w.id+' '+w.main]),wid))}${field('开始',times('offA',840))}${field('结束',times('offB',900))}${btn('blockTime','添加时段','tint')}</div>
 <div id="edits"></div>
 <div class="note">只使用已添加的条件。新结果存为“本次试算”，与所选范围的原方案对照。再次试算会覆盖上一份临时结果。可导出后留存。</div>
 <div class="quick">${btn('submit','按新条件计算','primary','',working?'disabled':'')}${btn('close','取消')}</div><div id="response"></div>
 ${trialRecord?`<h3>上一次成功试算</h3><p>${E(trialRecord.note)}</p><p>${E(trialRecord.conditions)}</p>`:''}`);
 showEdits()
}
function showEdits(){
 $('#edits').innerHTML='<h3>本次附加条件 · '+(edits.length+blocks.length)+'</h3>'+[...edits.map(l=>l.from+' / '+l.end+' → '+l.to+' / '+l.start),...blocks.map(e=>e.worker+'　'+period(e)+' 不可用')].map((s,i)=>`<div class="line"><span>${E(s)}</span>${btn('remove','移除','link',i)}</div>`).join('')
}
async function solveNow(){
 if(working)return;
 const param={scope:val('scope'),seconds:+val('budget'),reuse:$('#reuse').checked,edges:edits.slice(),blocked:blocks.slice()};
 scope=param.scope;prefer=param.reuse;budget=param.seconds;
 const out=$('#response'),target=C;
 out.innerHTML='<p>正在核对所有工序与个人时间轴…</p>';working=true;
 const submit=$('[data-act="submit"]');submit.disabled=true;controls();
 try{
  const data=await post('run',param);
  if(data.status!=='feasible'){throw Error(data.message)}
  const m=data.memory==='replayed'?'历史整表复核通过':data.memory==='rejected'?'原班表不符合新条件，已重算':'新方案通过复核';
  const note=m+'　·　'+data.elapsed+' 秒　·　'+names[scope];
  const conditions=[...param.edges.map(l=>l.from+'/'+l.end+' → '+l.to+'/'+l.start),...param.blocked.map(e=>e.worker+' '+period(e)+' 不可用')].join('，')||'未添加额外条件';
  trialRecord={note,conditions,param};
  target.variants.trial={...data.variant,trialRecord};names.trial='本次试算';
  setCase('four');base=scope;next='trial';goto('overview');toast(note)
 }catch(e){
  out.innerHTML=`<div class="alert">${E(e.message)}　保留原结果。</div>`;
  if(!out.isConnected||app.hidden)toast(e.message)
 }finally{working=false;submit.disabled=false;controls()}
}
function act(el){
 const {act:k,id}=el.dataset;
 switch(k){
 case 'close':close();break;
 case 'help':help();break;
 case 'nav':goto(id);break;
 case 'unit':goto('orders',{pid:id});break;
 case 'conflicts':goto('loans',{topic:'conflict'});break;
 case 'gaps':goto('loans',{topic:'gap'});break;
 case 'topic':state.topic=id;state.query='';draw();break;
 case 'side':state.side=+id;draw();break;
 case 'summary':summary();break;
 case 'changes':changePanel();break;
 case 'changesTable':goto('loans',{topic:'change'});break;
 case 'demo':demo();break;
 case 'demoCompare':base='direct';next='company';goto('staff');break;
 case 'switch':next=id;goto('overview');break;
 case 'swap':[base,next]=[next,base];draw();break;
 case 'worker':worker(id);break;
 case 'borrower':next=el.dataset.key;draw();worker(id);break;
 case 'order':order(id);break;
 case 'showStaff':goto('staff',{query:id});break;
 case 'showOrder':goto('orders',{query:id});if(O[id])ui.scrollLeft=Math.max(0,X(Math.min(...pair.flatMap(x=>x.idx.orders[id].map(r=>r.begin))))-40);break;
 case 'support':support();break;
 case 'query':query();break;
 case 'run':setup();break;
 case 'edge':setup(id);break;
 case 'block':setup('',id);break;
 case 'addEdge':{
  const edge={from:val('from'),end:val('end'),to:val('to'),start:val('start')};
  if(edits.some(l=>JSON.stringify(edge)===JSON.stringify(l)))return toast('已添加该搭接');
  edits.push(edge);showEdits();break
 }
 case 'blockTime':if(+val('offA')>=+val('offB'))return toast('结束时间应晚于开始时间');blocks.push({worker:val('wid'),begin:+val('offA'),finish:+val('offB')});showEdits();break;
 case 'remove':if(+id<edits.length)edits.splice(+id,1);else blocks.splice(+id-edits.length,1);showEdits();break;
 case 'submit':solveNow();break;
 case 'csv':exportDiff();break;
 case 'export':download(JSON.stringify({case:C,before:base,after:next,labels:names},null,2),'V84-'+C.id+'-联合排程底表.json');break;
 case 'top':ui.scrollTop=0;break;
 case 'zoom':state.zoom=+id?Math.max(1,Math.min(3,state.zoom+Number(id)*.25)):1;paint();break
 }
}
document.addEventListener('click',e=>{
 if(e.target===shade)return close();
 const el=e.target.closest('[data-act]');if(!el||el.disabled)return;tip.hidden=true;act(el)
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape')close();
 if(e.target.classList.contains('packet')&&e.key==='Enter')act(e.target)
});
document.addEventListener('change',e=>{
 const k=e.target.id,v=e.target.value;
 if(k==='case')return setCase(v);
 if(k==='before'||k==='after'){if(k==='before')base=v;else next=v;draw()}
 if(k==='metric'){state.metric=v;tools();paint(true)}
 if(['pid','filter','trade'].includes(k)){state[k]=v;paint(true)}
 if(k==='from'||k==='to')$(k==='from'?'#end':'#start').innerHTML=opts(O[v].steps.map(s=>[s.id,s.id]),'')
});
document.addEventListener('input',e=>{if(e.target.id==='find'){state.query=e.target.value;paint(true)}});
document.addEventListener('pointermove',e=>{
 const target=e.target.closest('[data-tip]');
 if(!target||e.pointerType==='touch'){tip.hidden=true;return}
 tip.textContent=target.dataset.tip;tip.hidden=false;
 tip.style.left=Math.min(innerWidth-tip.offsetWidth-12,e.clientX+12)+'px';
 tip.style.top=Math.min(innerHeight-tip.offsetHeight-8,e.clientY+12)+'px'
});
ui.addEventListener('scroll',()=>tip.hidden=true);
let timer;window.addEventListener('resize',()=>{clearTimeout(timer);timer=setTimeout(()=>paint(),130)});
setCase('four');
