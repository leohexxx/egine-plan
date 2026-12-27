'use strict';
const $=s=>document.querySelector(s), $$=s=>Array.from(document.querySelectorAll(s));
const D=JSON.parse($('#snapshot').textContent);
let G=LinkGraph.init(D);
const O=Object.fromEntries(D.orders.map(o=>[o.id,o])),W=Object.fromEntries(D.workers.map(w=>[w.id,w])),std=Object.fromEntries(D.orders.map(o=>[o.standard,o.id]));
const S=(o,s)=>O[o].steps.find(a=>a.id===s), P={P0:'必须实施',P1:'优先实施',P2:'允许延期'},TR=['钳工','电工','焊工'],levels=w=>Object.entries(W[w].trades).map(([t,n])=>t+n+'级').join('、'),pid=(o,s)=>o+'-'+s;
const tick=Array.from({length:14},(_,i)=>30+i*30),tm=t=>t==null?'—':String(8+Math.floor(t/60)).padStart(2,'0')+':'+String(t%60).padStart(2,'0'),period=r=>tm(r.begin)+'–'+tm(r.finish);
const esc=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
const match=(s,q)=>!q||s.toLowerCase().includes(q.trim().toLowerCase()),fmt=n=>n.toLocaleString('en-US');
const paths={help:'M12 22a10 10 0 1 0 0-20 10 10 0 1 0 0 20M9 9a3 3 0 1 1 4 2.83c-1 .5-1 1-1 2.17M12 17h.01',
 link:'M10 13a5 5 0 0 0 7 .1l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7-.1l-3 3a5 5 0 0 0 7 7l2-2',
 project:'M3 3v18h19M7 6h8v2H7zM10 12h10v2H10zM7 17h6v1H7z',person:'M9 12a4 4 0 1 0 0-8 4 4 0 1 0 0 8M2 21v-2a5 5 0 0 1 5-4h4a5 5 0 0 1 5 4v2M16 5c5 1 5 6 0 7M18 15q4 1 4 6',chart:'M3 3v18h18M6 15l4-6 4 3 7-8M16 4h5v5',table:'M3 4h18v16H3zM3 9h18M3 14h18M10 9v11',
 search:'M17 17l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0',x:'M6 6l12 12M6 18L18 6',down:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',edit:'M12 20h9M4 15 16 3l5 5L9 20H4zM14 5l5 5',back:'M21 12H4m7-7-7 7 7 7',plus:'M4 12h16M12 4v16',fit:'M8 4H4v4M16 4h4v4M4 16v4h4M20 16v4h-4',locate:'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0M12 1v5m0 12v5M1 12h5m12 0h5M12 12h.01'};
const ic=k=>`<svg viewBox="0 0 24 24" class="icon" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
$$('[data-i]').forEach(n=>n.outerHTML=ic(n.dataset.i));
const opt=(a,v)=>a.map(([k,t])=>`<option value="${esc(k)}" ${String(k)===String(v)?'selected':''}>${esc(t)}</option>`).join('');
const btn=(action,title,cl='',data='')=>`<button data-do="${action}" class="${cl}" ${data}>${title}</button>`;
const tag=(t,cl='')=>`<span class="tag ${cl}">${esc(t)}</span>`;
const trClass=t=>'t'+(TR.indexOf(t)+1),kind=r=>Object.keys(r.crew).length===1?trClass(Object.keys(r.crew)[0]):'t4',roleText=r=>Object.entries(r.crew).map(([t,c])=>t+' × '+(Array.isArray(c)?c.length:c)).join('、');
const scount=(x)=>x.reduce((a,b)=>a+b,0),times=(a,b,t)=>a<=t&&t<b;
function makePlan(p){
 const people={},orders={},steps={},curve=tick.map(t=>({t,all:0,ids:[],orders:new Set(),by:[0,0,0]}));
 for(let w of D.workers)people[w.id]=[];
 for(let r of p.rows){
  steps[pid(r.order,r.step)]=r;(orders[r.order]??=[]).push(r);
  for(let [tr,crew]of Object.entries(r.crew))for(let id of crew){
   people[id].push({order:r.order,step:r.step,begin:r.begin,finish:r.finish,tr,id});
   for(let i=r.begin/30-1;i<r.finish/30-1;i++){let c=curve[i];c.all++;c.by[TR.indexOf(tr)]++;c.ids.push(id);c.orders.add(r.order)}
  }
 }
 Object.values(people).forEach(a=>a.sort((a,b)=>a.begin-b.begin));
 Object.values(orders).forEach(a=>a.sort((a,b)=>a.step.localeCompare(b.step)));
 const peak=Math.max(...curve.map(c=>c.all)),mins=scount(curve.map(c=>c.all*30));
 if(Object.keys(orders).length!==359||p.n!==Object.values(people).filter(a=>a.length).length||mins!==132300||curve.some(c=>new Set(c.ids).size!==c.ids.length))throw Error('排程快照校验失败');
 return {...p,people,orders,steps,curve,peak,mins};
}
const plans=D.plans.map(makePlan),baseline=plans.slice();
const seat=w=>plan().people[w],plan=()=>plans[state.p],crew=r=>Object.values(r.crew).flat(),known=(w,o)=>W[w].history.includes(O[o].standard);
const graphKey=x=>[x.from,x.end,x.to,x.start].join('/'),isCross=l=>l.from!==l.to;
const state={view:'project',p:0,query:'',filter:'all',trade:'all',zoom:0,at:null,only:false,group:null,sel:'',w:'',packet:'',pick:null,tbl:'orders',page:0,legend:new Set(['施工占用','未占用','钳工','电工','焊工']),compare:false};
const ui=$('#canvas'),tip=$('#tip'),drawer=$('#drawer'),shade=$('#shade');
let timer,dialog=null,links=G.base.slice(),logs=[],lookup={},rev=0,errors=[],persisted=false,storageIssue='',dirty=0,linkStatus=[],sessionUndo=[],localKey='T04.Gantt.83.v1.'+D.signature,localRaw=null,externalFile=null;
let cell=92,vrows=[],unitH=158,vstart=-1,voffset=0,lastDrawerFocus=null;
const sameL=(x,y)=>graphKey(x)===graphKey(y);
function toast(message){clearTimeout(timer);$('#toast').textContent=message;$('#toast').hidden=false;timer=setTimeout(()=>$('#toast').hidden=true,3700)}
function reindex(){
 lookup=Object.fromEntries(D.orders.map(o=>[o.id,{local:[],cross:[],bad:[]}]));
 errors=[[],[],[]];linkStatus=[];const base=new Set(G.base.map(graphKey));dirty=0;
 links.forEach((l,i)=>{
  if(!base.delete(graphKey(l)))dirty++;
  if(isCross(l)){lookup[l.to].cross.push(i);lookup[l.from].cross.push(i)}else lookup[l.from].local.push(i);
  linkStatus[i]=[0,1,2].map(p=>{const x=G.impact(l,p);
   if(['conflict','missing'].includes(x.state)){errors[p].push(i);if(p===state.p){lookup[l.to].bad.push(i);if(isCross(l))lookup[l.from].bad.push(i)}}
   return x})
 });
 dirty+=base.size
}
function header(){
 const p=plan();
 $('#plans').innerHTML=baseline.map((x,i)=>btn('plan',`<div class="plabel"><small>V${x.version}　${['原方案','只换人','可调时'][i]}基线</small><i class="mark"></i>${x.label}</div><div class="pnum"><strong>${x.n}</strong> 人</div>`,'plan'+(i===state.p?' active':''),`data-i="${i}" aria-pressed="${i===state.p}"`)).join('');
 $('#metrics').innerHTML=[['排入委托单','359 <em>/ 400</em>'],['同时施工峰值',p.peak+' <em>人</em>'],['直接施工','2,205 <em>人时</em>'],['已派人员净窗利用率',(p.mins/(p.n*420)*100).toFixed(2)+'%']].map(([k,v])=>`<div title="以当前方案施工去重人数 × 净施工窗口 420 分钟计算。原名册 700 人口径为 45%。"><small>${k}</small><strong>${v}</strong></div>`).join('');
 $('#rev').textContent=dirty?'· '+dirty:'';
 const nt=$('#notice');nt.hidden=!dirty&&!storageIssue;
 nt.innerHTML=`${storageIssue?esc(storageIssue)+'　':''}${dirty?`本次计划的关系已改动，当前展示原班表。${errors[state.p].length?'本方案有 '+errors[state.p].length+' 条冲突。':'本方案未发现时间冲突。'} 需重新排程确认。`:''}<div class="grow"></div>${btn('manage','检查关系','plain')}`;
 drawControls();
 $('#tabs').innerHTML=[['project','标准项目'],['person','人员甘特图'],['chart','人员需求曲线'],['table','数据底表'],...(result()?[['pair','前后甘特对比']]:[])].map(([k,t])=>btn('tab',ic(k==='pair'?'project':k)+t,state.view===k?'on':'',`data-view="${k}" aria-pressed="${state.view===k}"`)).join('');
 $('#tabTools').innerHTML=paired()?pairTools():state.view==='project'?btn('relTable',ic('table')+'搭接清单','plain sm')+btn('pick',ic('edit')+(state.pick?'结束选取':'图上维护搭接'),state.pick?'tinted':'primary'):state.view==='table'?btn('csv',ic('down')+'导出筛选结果','tinted'):state.view==='person'?btn('tab',ic('project')+'返回项目','plain sm','data-view="project"'):btn('chartCompare',state.compare?'单方案分工种':'叠加对比三套方案','tinted');
}
function legend(person=false){return `<div class="legend">${[...TR,...(person?[]:['多工种'])].map((t,i)=>`<span class="key t${i+1}"><i class="dot"></i>${t}</span>`).join('')}</div>`}
function search(ph){return `<label class="search">${ic('search')}<input id="search" type="search" aria-label="筛选数据" placeholder="${ph}" value="${esc(state.query)}"></label>`}
function tools(){
 const person=state.view==='person',set=person?[['all','全部名册 · 700'],['used','已派工'],['free','未派工'],['multi','有兼岗']]:[['all','全部委托单 · 400'],['used','已排入 · 359'],['free','未排入 · 41'],['cross','有跨单搭接'],['bad','有关系冲突'],...Object.entries(P)];
 if(paired())set.splice(0,set.length,['all','全部已排 · 359'],...(state.filter==='ends'?[['ends','当前搭接两端']]:[]),...(result().diff.linked.size?[['linked','搭接涉及 · '+result().diff.linked.size]]:[]),['changed','变动项目 · '+result().diff.changed.size],['timed','时刻有变 · '+result().diff.timed.size],['crew','人员有变 · '+result().diff.crew.size]);
 const timeCtrl=state.at!=null?`<label class="chk"><input id="only" type="checkbox" ${state.only?'checked':''}>仅看 ${tm(state.at)} 在施</label>${btn('clearTime','清除','txt sm')}`:'';
 let extra='';
 if(state.pick)extra+=`<div class="modebar">${ic('link')}${state.pick.from?'已选前置　'+O[state.pick.from].standard+' / '+state.pick.end+'　请再点击后置工序，可跨项目搜索。':'依次点击前置和后置工序块，再确认按工序或节点关联。'}<div class="grow"></div>${btn('newLink','手动选择')}${btn('pick','取消')}</div>`;
 if(state.group)extra+=`<div class="modebar">${ic('link')}${O[state.group].standard} · 本单和直接搭接项目　紫色虚线为跨单依赖，红线为冲突。${btn('leaveGroup','返回全部')}</div>`;
 $('#tools').innerHTML=`<div class="toolrow">${search(person?'人员编号 / 姓名 / 班组':'标准项目 / 委托单 / 姓名 / 工号')}<select id="filter" aria-label="范围">${opt(set,state.filter)}</select>${person?`<select id="trade" aria-label="主工种">${opt([['all','全部工种'],...TR.map(t=>[t,t])],state.trade)}</select>`:''}${timeCtrl}<div class="grow"></div>${legend(person)}<div class="split">${btn('minus','−','','title="缩小时间轴" aria-label="缩小时间轴"')}${btn('fit',ic('fit')+'适宽','sm')}${btn('plus','+','','title="放大时间轴" aria-label="放大时间轴"')}</div></div>${extra}`
}
function conditions(){
 if(paired())return pairedOrders();
 const p=plan(),k=state.filter,t=state.only?state.at:null,q=state.query;
 if(state.view==='person')return D.workers.filter(w=>{
  const list=p.people[w.id];
  return (state.trade==='all'||w.main===state.trade)&&(k==='all'||k==='used'&&list.length||k==='free'&&!list.length||k==='multi'&&list.some(r=>r.tr!==w.main))&&
    match([w.id,w.name,w.team,w.main].join(' '),q)&&(t==null||list.some(r=>times(r.begin,r.finish,t)))
 }).map(w=>w.id);
 if(state.group){
  const g=state.group,pre=[],post=[];
  for(let i of lookup[g].cross){let l=links[i];if(l.to===g)pre.push(l.from);else post.push(l.to)}
  return [...new Set([...pre,g,...post])];
 }
 return D.orders.filter(o=>{
  const a=p.orders[o.id]||[],x=lookup[o.id];
  return (k==='all'||k==='used'&&a.length||k==='free'&&!a.length||k==='cross'&&x.cross.length||k==='bad'&&x.bad.length||o.priority===k)
    &&(t==null||a.some(r=>times(r.begin,r.finish,t)))
    &&(!q||match([o.standard,o.id,o.name,o.team].join(' '),q)||a.some(r=>crew(r).some(w=>match(w+W[w].name,q))))
 }).sort((a,b)=>Number(!p.orders[a.id])-Number(!p.orders[b.id])).map(o=>o.id);
}
function render(keep=true,target=null){
 const x=keep?ui.scrollLeft:0,y=keep?ui.scrollTop:0;tip.hidden=true;
 header();if(state.view==='table'){drawTable();return}
 if(state.view==='chart'){drawChart();return}
 tools();drawLanes(x,y,target)
}
function drawLanes(x=ui.scrollLeft,y=0,target=null){
 const person=state.view==='person',p=plan();vrows=conditions();
 if(!vrows.length){ui.innerHTML=`<div class="empty"><h3>没有符合条件的${person?'人员':'委托单'}</h3>${btn('clearAll','恢复全部')}</div>`;$('#foot').innerHTML='';return}
 const left=parseInt(getComputedStyle(document.documentElement).getPropertyValue('--left'));
 cell=state.zoom||Math.max(72,Math.floor((ui.clientWidth-left-1)/14));unitH=person?64:liveHeight(state.group?188:158);
 $('#board').style.setProperty('--cw',cell+'px');$('#board').style.setProperty('--h',unitH+'px');
 const ticks=p.curve.map((c,i)=>btn('time',`${tm(c.t)}<small>${paired()?baseline[state.p].curve[i].all+'→'+result().next.curve[i].all:c.all+' 人'}</small><i class="mini" style="width:${c.all/7}%"></i>`,'tick'+(state.at===c.t?' on':''),`data-t="${c.t}" title="${tm(c.t)}–${tm(c.t+30)} · 点击查看在施工序"`)).join('');
 ui.innerHTML=`<div class="sheet"><div class="axis"><div class="left">${paired()?'重排前 / 后':person?'施工人员':'标准项目 / 委托单'} · ${paired()?vrows.length/2:vrows.length}<small>${paired()?'时段人数 · 原 → 新':'施工窗口 08:30 — 15:30'}</small></div><div class="ticks">${ticks}<span class="endtime">15:30</span></div></div><div id="vbody" style="position:relative;width:calc(var(--left) + var(--cw) * 14);height:${vrows.length*unitH}px"><div id="chunk" style="position:absolute;left:0;right:0"></div></div></div>`;
 $('#foot').innerHTML=`<div class="footcurve"><div class="left">${btn('tab',ic('chart')+'施工占用人数','txt','data-view="chart"')}<small>点柱形筛选 · 700 人名册</small></div><div class="footview"><div class="spark">${p.curve.map(c=>btn('time',`${c.all}<i style="height:${Math.max(2,c.all/700*35)}px"></i>`,state.at===c.t?'on':'',`data-t="${c.t}" title="${tm(c.t)} · ${c.orders.size} 个项目 · ${c.all} 人"`)).join('')}</div></div></div><div class="foots"><span id="range"></span><span class="optional">${person?'空白表示未安排施工，点击色块返回项目':'点连线改搭接 · 点编号查人员 · 橙色下划线为兼岗'}</span>${btn('scrollTop','回到顶部','plain')}</div>`;
 if(paired())$('#foot').innerHTML='<div class="foots"><span id="range"></span><span>橙框为时刻或人员有变　·　红线为原班表与新搭接冲突　·　点编号查当日施工</span>'+btn('scrollTop','回到顶部','plain')+'</div>';
 const j=target?vrows.indexOf(target):-1;
 ui.scrollTop=j>=0?j*unitH:y;ui.scrollLeft=x;vstart=-1;paint()
}
function paint(){
 const div=$('#chunk');if(!div)return;
 const top=Math.max(0,Math.floor(ui.scrollTop/unitH)),end=Math.min(vrows.length,Math.ceil((ui.scrollTop+ui.clientHeight-51)/unitH));
 $('#range').textContent=paired()?`第 ${Math.floor(top/2)+1}–${Math.ceil(end/2)} 单 / 共 ${vrows.length/2} 单`:`第 ${top+1}–${end} 项 / 共 ${vrows.length} 项`;
 if($('.spark'))$('.spark').style.transform='translateX('+(-ui.scrollLeft)+'px)';
 let from=Math.max(0,top-4),to=Math.min(vrows.length,end+5);
 if(state.group){from=0;to=vrows.length}
 if(from===vstart&&voffset===to)return;
 vstart=from;voffset=to;div.style.top=(from*unitH)+'px';
 div.innerHTML=vrows.slice(from,to).map((id,j)=>paired()?pairedLane(id,(j+from)%2):state.view==='person'?personLane(id):projectLane(id)).join('')+(state.group?crossSVG():'')
}
function slice(){return state.at==null?'':`<i class="slice" style="left:${(state.at/30-1)*cell}px"></i>`}
function personLane(w){
 const a=W[w],list=seat(w),mins=scount(list.map(r=>r.finish-r.begin));
 return `<div class="lane ${state.w===w?'sel':''}" data-row="${w}"><div class="left"><div class="linebar">${btn('worker',a.name+' · '+w,'laneTitle plain',`data-w="${w}"`)}${tag(a.main)}</div><small>${a.team} · ${mins} 分钟 · ${new Set(list.map(r=>r.order)).size} 单</small></div><div class="track">${slice()}${list.length?list.map(r=>btn('goStep',O[r.order].standard+'<small>'+S(r.order,r.step).name+((r.finish-r.begin>30||cell>=113)?' · '+r.tr:'')+'</small>','barjob '+trClass(r.tr),`data-o="${r.order}" data-s="${r.step}" data-w="${w}" data-tip="job" style="left:${(r.begin/30-1)*cell+2}px;width:${(r.finish-r.begin)/30*cell-4}px"`)).join(''):'<div class="blank">本方案未派工</div>'}</div></div>`
}
function coord(r){
 const deep=state.group?14:0,cy=(laneCenter.get(r)??(r.step==='s2'?40:r.step==='s3'?117:78))+deep;
 return {x:(r.begin/30-1)*cell+10,y:cy-32,w:(r.finish-r.begin)/30*cell-20,cy}
}
function edgePath(path,color,dash='',thick=1.7){
 return `<path d="${path}" fill="none" stroke="${color}" stroke-linejoin="round" stroke-linecap="round" stroke-width="${thick}" stroke-dasharray="${dash}"/>`
}
function arrow(x,y,c){return `<path fill="${c}" d="M${x-7},${y-4} l7,4 -7,4 z"/>`}
function edgeHot(d,i){
 return `<path class="hot" d="${d}" data-do="editLink" data-i="${i}" stroke="transparent" stroke-width="9" fill="none"><title>${esc(describe(links[i]))} · 点击修改</title></path>`
}
function internal(o){
 let out='';
 for(let i of lookup[o].local){
  const l=links[i],color=linkStatus[i][state.p].state==='conflict'?'#c84025':'#557789';
  for(let e of G.edges(l)){
   const a=coord(plan().steps[pid(o,e.end)]),b=coord(plan().steps[pid(o,e.start)]),x=a.x+a.w,y=a.cy,tx=b.x,ty=b.cy;
   let path;
   if(x+10<=tx){
    let mid=(y===ty?(x+tx)/2:(y===Math.floor(unitH/2)-1?x+9:tx-10));
    if(y===ty&&tx-x>cell*1.5)path=`M${x} ${y}h8V5H${tx-10}V${ty}H${tx-2}`;
    else path=`M${x} ${y}H${mid}V${ty}H${tx-2}`;
   }else path=`M${x} ${y}h6V4H${tx-8}V${ty}H${tx-2}`;
   out+=edgePath(path,color)+arrow(tx,ty,color)+edgeHot(path,i)
  }
 }
 return `<svg class="flow" width="${cell*14}" height="${unitH-1}" aria-hidden="true">${out}</svg>`
}
function crossSVG(){
 const g=state.group;let out='';
 lookup[g].cross.forEach((i,j)=>{
  const l=links[i],ia=vrows.indexOf(l.from),ib=vrows.indexOf(l.to),color=linkStatus[i][state.p].state==='ok'?['#7953b4','#5852b7','#6d47ab'][j%3]:'#c84025';
  const a=ia*unitH,b=ib*unitH;
  const y=a+unitH-6-(j%3)*4,ty=b+6+(j%3)*4;
  const routeX=cell*14-3-j%3*3;
  let has=false;
  for(let e of G.edges(l)){
   let pr=plan().steps[pid(e.from,e.end)],po=plan().steps[pid(e.to,e.start)];if(!pr||!po)continue;
   const p=coord(pr),q=coord(po),sx=p.x+p.w+7,tx=q.x-8;
   const d=ib-ia===1?`M${sx} ${a+p.cy}V${b-2}H${tx}V${b+q.cy}h7`:`M${sx} ${a+p.cy}V${y}H${routeX}V${ty}H${tx}V${b+q.cy}h7`;
   out+=edgePath(d,color,'5 3',2)+arrow(q.x,b+q.cy,color)+edgeHot(d,i);
   out+=`<circle cx="${sx}" cy="${a+p.cy}" r="3" fill="${color}"/>`;has=true;
  }
  if(has)out+=`<text font-weight="700" font-size="11" x="${cell*14-142}" y="${y-2}" fill="${color}">${O[l.from].standard} → ${O[l.to].standard}</text>`
 });
 return `<svg class="flow" width="${cell*14}" height="${vrows.length*unitH}" style="left:var(--left);z-index:4">${out}</svg>`
}
function projectLane(id){
 const o=O[id],rows=plan().orders[id],a=lookup[id],special=[],bad=[];
 if(state.group)for(let i of lookup[state.group].cross)for(let e of G.edges(links[i])){if(e.from===id)special.push(e.end);if(e.to===id)special.push(e.start)}
 for(let i of a.bad)for(let e of G.edges(links[i])){if(e.from===id)bad.push(e.end);if(e.to===id)bad.push(e.start)}
 const attr=`data-o="${id}"`;
 const contents=rows?internal(id)+rows.map(r=>{
  let c=coord(r),s=S(id,r.step),focus=state.packet===pid(id,r.step),short=c.w<125;
  const opTitle=c.w<78?['拆罩','机检',s.name[0]==='电'?'电检':'焊检',s.name[0]==='联'?'复装':'组焊','复核'][+s.id[1]-1]:s.name;
  const names=Object.entries(r.crew).map(([tr,ids])=>ids.map(w=>btn('worker',w,(W[w].main!==tr?'alt ':'')+(state.w===w?'hit':''),`data-w="${w}" ${attr} data-s="${r.step}" data-tip="worker" aria-label="${w} ${W[w].name}"`)).join('')).join('');
  return `<div role="button" tabindex="0" data-do="step" data-tip="step" ${attr} data-s="${s.id}" class="packet ${c.w<78?'compact':''} ${kind(r)} ${paired()&&result().diff.keys.has(pid(id,s.id))?'marked':''} ${focus?'sel':''} ${state.pick?.from===id&&state.pick.end===s.id?'pick':''} ${bad.includes(s.id)?'invalid':special.includes(s.id)?'focused':''}" style="left:${c.x}px;width:${c.w}px;top:${c.y}px">
   <div class="opname">${s.id.slice(1)} ${opTitle}${short?'':' <small>'+s.minutes+'′</small>'}</div><div class="crew">${names}</div></div>`
 }).join(''):'<div class="blank">未排入本次方案 · 可查看维标与维护搭接</div>';
 return `<div class="lane ${state.sel===id||state.group===id?'sel':''}" data-row="${id}"><div class="left"><div class="linebar">${btn('order',o.standard,'plain std',attr)}${tag(P[o.priority],o.priority)}${a.bad.length?tag('冲突','bad'):''}</div>
 ${btn('order',o.name,'plain laneTitle',attr)}<div class="orderMeta">${id} · ${o.team}</div><div class="linebar">${btn('order','工序 5','txt',attr)}${a.cross.length?btn('group',ic('link')+'跨单 '+a.cross.length,'flag',attr):''}${btn('orderLinks','搭接','plain muted',attr)}</div></div><div class="track">${slice()}${contents}</div></div>`
}


function drawChart(){
 $('#tools').innerHTML='';$('#foot').innerHTML=`<div class="foots">每半小时统计 · 名册 700 人的净窗利用率均为 45% · 未占用不代表可立即抽调。${btn('demandTable','需求底表','txt')}</div>`;
 const p=plan(),c=p.curve.find(c=>c.t===state.at)||p.curve.find(c=>c.all===p.peak),pal=['#087e71','#4877bd','#ad5b21','#6a54ba','#b8871d','#84959f','#c15889'];
 const all=state.compare?plans.map((x,i)=>[x.n+' 人 · '+x.label,x.curve.map(c=>c.all),pal[i]]):['施工占用','未占用',...TR,'转场','明确待命'].map((k,i)=>[k,p.curve.map(c=>i===0?c.all:i===1?700-c.all:i<=4?c.by[i-2]:0),['#183f62','#92a2af','#078675','#3e73c4','#c27629','#8871aa','#b94d70'][i]]);
 const X=i=>54+i*74,Y=n=>243-n*0.31,visible=all.filter(x=>state.compare||state.legend.has(x[0]));
 let body='';
 for(let n=0;n<=700;n+=100)body+=`<path d="M50 ${Y(n)}H1090" stroke="#dfe8ef"/><text x="41" text-anchor="end" y="${Y(n)+4}">${n}</text>`;
 body+=`<rect x="${X(c.t/30-1)}" y="26" width="74" height="217" fill="#0d9e8410"/>`;
 for(const [k,vs,color] of visible){
  const path=vs.map((v,i)=>`${i?'L':'M'}${X(i)} ${Y(v)}H${X(i+1)}`).join('');
  if(k==='施工占用')body+=`<path d="${path}V243H54Z" fill="#4488a516"/>`;
  body+=edgePath(path,color,k==='未占用'?'5 4':'',2.7)
 }
 p.curve.forEach((v,i)=>{
  body+=`<text x="${X(i)+37}" y="265" text-anchor="middle">${tm(v.t)}</text><rect class="hitbox" tabindex="0" role="button" data-do="chartTime" data-t="${v.t}" data-tip="chart" x="${X(i)}" width="74" y="16" height="230"></rect>`;
 });
 const buttons=all.map(([name,_,cl],i)=>btn('series',`<i class="dot" style="--c:${cl}"></i>${name}`,'key'+(!state.compare&&!state.legend.has(name)?' off':''),`data-series="${i}" ${state.compare?'disabled':''}`)).join('');
 $('#canvas').innerHTML=`<div class="chartwrap"><div class="title"><h3>${state.compare?'三案同时施工人数':'工种与施工占用人数'}　<small>点击时间段查看对应项目和人员</small></h3></div>
 <div class="legend">${buttons}</div><svg class="demand" viewBox="0 0 1120 284">${body}</svg>
 <div class="row"><h3>${tm(c.t)} — ${tm(c.t+30)}</h3>${tag(c.orders.size+' 个项目','good')}<div class="grow"></div>${btn('atProjects','查看在施项目','tinted',`data-t="${c.t}"`)}${btn('atWorkers','查看施工人员','primary',`data-t="${c.t}"`)}</div>
 <div class="scroll"><table><thead><tr>${'方案 在施项目 施工占用 钳工 电工 焊工 转场 明确待命 名册未占用'.split(' ').map(t=>'<th>'+t+'</th>').join('')}</tr></thead><tbody>${plans.map((x,i)=>{let t=x.curve[c.t/30-1];return '<tr><td>'+btn('plan',x.label+' · '+x.n+' 人','txt',`data-i="${i}"`)+'</td>'+[t.orders.size,t.all,...t.by,0,0,700-t.all].map(k=>'<td>'+k+'</td>').join('')+'</tr>'}).join('')}</tbody></table></div><div class="note">3 套班表均未记录转场或明确待命。这里的 0 只代表记录值。各工种按该时段实际安排的岗位计数，同一人只计一次。</div></div>`
}
const tables={plan:'定修计划',standards:'标准项目',orders:'委托单',steps:'维标工序',links:'关系维护',native:'前置搭接 · 四列',mutex:'互斥项目',workers:'人员名册',history:'项目履历',jobs:'工序排程',day:'人员时间轴',demand:'分时需求',log:'关系变更记录'};
let tableRows=[],tableHead=[],filtered=[],pageSize=70;
function getTable(k){
 const p=plan(),workers=D.workers,orders=D.orders;
 const spec=(cols,rows)=>[cols.split(' '),rows];
 if(k==='plan')return spec('计划号 方案 机组 停机开始 复机 交付分钟 试车分钟 名册 已派人数 完成单数 峰值 直接人分钟 停机分钟 日期',plans.map((x,i)=>[D.plan,baseline[i].n+'人·'+x.label,D.unit,'08:00',tm(Math.max(...x.rows.map(r=>r.finish))+30),30,30,700,x.n,359,x.peak,x.mins,Math.max(...x.rows.map(r=>r.finish))+30,(x===baseline[i]?settings.calendar.date:trials[i].data.calendar.selected)||'未设置']));
 if(k==='standards')return spec('标准项目号 模拟名称 委托单号 工序数 维标人分钟 关联关系数',orders.map(o=>[o.standard,o.name,o.id,o.steps.length,scount(o.steps.map(s=>s.minutes*scount(Object.values(s.crew)))),lookup[o.id].cross.length+lookup[o.id].local.length]));
 if(k==='orders')return spec('委托单号 标准项目号 模拟项目名称 优先级 模拟班组 方案状态 开始 结束 施工去重 跨单关系',orders.map(o=>{let a=p.orders[o.id];return [o.id,o.standard,o.name,P[o.priority],o.team,a?'已排':'未排',a?tm(Math.min(...a.map(x=>x.begin))):'—',a?tm(Math.max(...a.map(x=>x.finish))):'—',a?new Set(a.flatMap(crew)).size:0,lookup[o.id].cross.length]}));
 if(k==='steps')return spec('委托单号 标准项目号 工序号 模拟工序名称 原开始节点 原结束节点 标准分钟 工种人数 等级要求',orders.flatMap(o=>o.steps.map(s=>[o.id,o.standard,s.id,s.name,s.start,s.end,s.minutes,roleText(s),Object.entries(s.grades||{}).map(([t,[l,n]])=>t+l+'级以上 '+n+'人').join('，')||'按工种'])));
 if(k==='workers')return spec('人员编号 模拟姓名 模拟班组 主工种 工种及等级 项目履历数 施工单数 施工分钟 班次',workers.map(w=>[w.id,w.name,w.team,w.main,levels(w.id),w.history.length,new Set(seat(w.id).map(r=>r.order)).size,scount(seat(w.id).map(r=>r.finish-r.begin)),'08:00–16:00']));
 if(k==='history')return spec('人员编号 模拟姓名 标准项目号 模拟项目名称 记录范围',workers.flatMap(w=>w.history.map(s=>[w.id,w.name,s,O[std[s]]?.name||'历史标准','曾参与该项目'])));
 if(k==='jobs')return spec('委托单号 标准项目号 工序号 模拟工序名称 开始 结束 时长分钟 工种人数 人员编号 模拟姓名',p.rows.map(r=>[r.order,O[r.order].standard,r.step,S(r.order,r.step).name,tm(r.begin),tm(r.finish),r.finish-r.begin,roleText(r),crew(r).join(' / '),crew(r).map(w=>W[w].name).join(' / ')]));
 if(k==='day'){
  const out=[];for(let w of workers){
   let t=0;function gap(f){if(t<f)out.push([w.id,w.name,tm(t),tm(f),f-t,'未分配','—','—','—','—','—'])}
   for(const r of seat(w.id)){gap(r.begin);out.push([w.id,w.name,tm(r.begin),tm(r.finish),r.finish-r.begin,'施工',r.tr,r.order,O[r.order].standard,r.step,known(w.id,r.order)?'有':'无']);t=r.finish}gap(480)
  }
  return spec('人员编号 模拟姓名 开始 结束 分钟 事件 岗位 委托单号 标准项目号 工序号 项目履历',out)
 }
 if(k==='links')return spec('序号 类型 前置标准项目号 前置委托单 前置端点 后置标准项目号 后置委托单 后置端点 '+plans.map((x,i)=>'方案'+(i+1)+'_'+x.n+'人').join(' '),links.map((l,i)=>[i+1,isCross(l)?'跨单':'单内',O[l.from].standard,l.from,l.end,O[l.to].standard,l.to,l.start,...linkStatus[i].map(gapText)]));
 if(k==='native')return spec('本单号 本单开始节点 前置单号 前置结束节点',links.filter(l=>isCross(l)&&l.start.startsWith('n')&&l.end.startsWith('n')).map(l=>[l.to,+l.start.slice(1),l.from,+l.end.slice(1)]));
 if(k==='mutex')return spec('委托单甲 标准项目甲 委托单乙 标准项目乙 约束口径',D.mutex.map(([x,y])=>[x,O[x].standard,y,O[y].standard,'禁止同时施工']));
 if(k==='demand')return spec('开始 结束 在施单数 施工占用 钳工 电工 焊工 转场 明确待命 未占用',p.curve.map(c=>[tm(c.t),tm(c.t+30),c.orders.size,c.all,...c.by,0,0,700-c.all]));
 return spec('修订号 操作时间 操作 原关系 新关系 说明',logs.map(x=>[x.rev,x.when,x.action,x.before,x.after,x.note]).reverse())
}
function drawTable(){
 const k=state.tbl;
 const options=k==='links'?`<select id="relFilter" aria-label="关系范围">${opt([['all','全部关系'],['cross','跨单'],['local','单内'],['bad','当前方案冲突'],['any','任一方案冲突']],state.filter)}</select>${btn('newLink','＋ 新增关系','tinted')}${btn('manage','保存 / 导入') }`:'';
 $('#tools').innerHTML=`<div class="toolrow"><select id="tableSelect" aria-label="选择底表">${opt(Object.entries(tables),k)}</select>${search('在当前底表中查找')}${options}<span class="grow"></span><small>${k==='native'?'只列无损表达的跨单节点关系，完整内容见关系维护':k==='links'?'s 为工序，n 为节点 · 点击编辑可调整':k==='steps'?'展示原始维标节点。图上变更另存于关系维护表':'T04 · '+plan().n+' 人方案 · 名称为模拟数据'}</small></div>`;
 [tableHead,tableRows]=getTable(k);filterTable()
}
function filterTable(){
 const k=state.tbl;
 filtered=tableRows.filter((r,i)=>{
  if(k==='links'){
   let f=state.filter,l=links[i];
   if(f==='bad'&&!errors[state.p].includes(i)||f==='any'&&!errors.some(a=>a.includes(i))||f==='cross'&&!isCross(l)||f==='local'&&isCross(l))return false;
  }
  return match(r.join(' '),state.query)
 });state.page=0;page()
}
function page(){
 let k=state.tbl,limit=Math.max(1,Math.ceil(filtered.length/pageSize));
 state.page=Math.max(0,Math.min(state.page,limit-1));const pos=state.page*pageSize;
 const td=v=>typeof v==='string'&&W[v]?.id?btn('worker',v,'txt',`data-w="${v}"`):typeof v==='string'&&(O[v]?.id||std[v]&&O[std[v]]?.id)?btn('order',v,'txt',`data-o="${O[v]?.id||std[v]}"`):esc(v);
 const visible=filtered.slice(pos,pos+pageSize);
 ui.innerHTML=visible.length?`<table><thead><tr>${(k==='links'?['操作',...tableHead]:tableHead).map(x=>'<th>'+esc(x)+'</th>').join('')}</tr></thead><tbody>${visible.map(r=>'<tr>'+(k==='links'?`<td><span class="btns">${btn('editLink','编辑','txt',`data-i="${r[0]-1}"`)}${btn('deleteLink','删除','plain',`data-i="${r[0]-1}"`)}</span></td>`:'')+r.map((v,i)=>'<td>'+(k==='links'&&i>=8?tag(v,v.includes('冲突')||v.includes('缺')?'bad':v.includes('未排')?'':'good'):td(v))+'</td>').join('')+'</tr>').join('')}</tbody></table>`:'<div class="empty">没有符合条件的记录</div>';
 ui.scrollTop=0;
 $('#foot').innerHTML=`<div class="foots"><span>${tables[k]} · ${fmt(filtered.length)} 条记录</span><div class="pages">${btn('previous','上一页','',state.page===0?'disabled':'')}<input type="number" id="page" min="1" max="${limit}" value="${state.page+1}" aria-label="页码"> / ${limit} 页${btn('next','下一页','',state.page+1===limit?'disabled':'')}</div></div>`
}
function fileDownload(text,name,mime){
 const a=document.createElement('a'),url=URL.createObjectURL(new Blob([text],{type:mime}));a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),6000)
}
function csv(){
 const cell=x=>{let s=String(x??'');if(/^\s*[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
 const text=[tableHead,...filtered].map(r=>r.map(cell).join(',')).join('\r\n');
 fileDownload('\ufeff'+text+'\r\n','T04-'+tables[state.tbl]+'-'+plan().n+'人-R'+rev+'.csv','text/csv;charset=utf-8')
}
function switcher(){
 return '<div class="actions">'+plans.map((p,i)=>btn('sameDetail',p.n+' 人 · '+p.label,i===state.p?'tinted sm':'sm',`data-i="${i}"`)).join('')+'</div>'
}
function panel(title,subtitle,content,spec){
 if(drawer.hidden)lastDrawerFocus=document.activeElement;
 dialog=spec;tip.hidden=true;
 drawer.innerHTML=`<div class="dhead"><div class="grow"><small>${esc(subtitle)}</small><h2 id="paneltitle">${esc(title)}</h2></div>${btn('close',ic('x'),'pic','aria-label="关闭"')}</div><div class="dbody">${['order','worker'].includes(spec.type)?switcher():''}${content}</div>`;
 drawer.setAttribute('aria-labelledby','paneltitle');drawer.hidden=shade.hidden=false;drawer.scrollTop=0;drawer.querySelector('.dhead button').focus({preventScroll:true})
}
function closePanel(){drawer.hidden=shade.hidden=true;tip.hidden=true;dialog=null;if(lastDrawerFocus?.isConnected)lastDrawerFocus.focus({preventScroll:true})}
const kv=values=>`<div class="kv">${values.map(([k,v,c])=>`<div class="${c||''}"><small>${esc(k)}</small><strong>${esc(v)}</strong></div>`).join('')}</div>`;
function worker(w,source){
 const a=W[w],events=seat(w),mins=scount(events.map(r=>r.finish-r.begin));
 state.w=w;
 const band=events.map(r=>btn('goStep','',trClass(r.tr),`style="left:${r.begin/4.8}%;width:${(r.finish-r.begin)/4.8}%" data-o="${r.order}" data-s="${r.step}" data-w="${w}" title="${period(r)} · ${r.order}"`)).join('');
 let items='',t=0;
 const gap=b=>{if(t<b)items+=`<div class="vstep muted"><div class="time">${tm(t)}–${tm(b)}</div>未分配 · ${b-t} 分钟</div>`};
 for(const r of events){
  gap(r.begin);let o=O[r.order],s=S(r.order,r.step);
  items+=`<div class="vstep"><div class="time">${period(r)}<small>${r.finish-r.begin} 分钟</small></div><div class="grow"><div class="linebar">${btn('goStep',o.standard+' · '+o.name,'txt',`data-o="${o.id}" data-s="${s.id}" data-w="${w}"`)}${source===o.id?tag('当前项目','good'):''}</div><small>${o.id}　${s.id} ${s.name}</small><div class="subline">${tag(r.tr+(r.tr===a.main?'':' · 兼岗'),r.tr===a.main?'':'warn')}${tag(known(w,o.id)?'有同项目履历':'无同项目记录',known(w,o.id)?'good':'')}</div></div></div>`;t=r.finish
 }
 gap(480);
 panel(a.name+'　'+w,'人员日程 / '+plan().label+' · '+plan().n+' 人',`<div class="worker"><div class="avatar ${trClass(a.main)}">${a.name[0]}</div><div><b>${a.team} · 主工种 ${a.main}</b><div>${levels(w)}</div><small>姓名及班组为模拟值 · 08:00–16:00</small></div></div>
 ${kv([['施工时长',mins+' 分钟'],['参与项目',new Set(events.map(r=>r.order)).size+' 张'],['兼岗时长',scount(events.filter(r=>r.tr!==a.main).map(r=>r.finish-r.begin))+' 分钟']])}
 <div class="actions">${btn('goWorker',ic('locate')+'在人员甘特图定位','primary',`data-w="${w}"`)}${btn('history','查项目履历','',`data-w="${w}"`)}</div>
 <h3>当班施工安排</h3><div class="band">${band}</div><div class="rtitle muted"><span>08:00</span><span>12:00</span><span>16:00</span></div>
 ${events.length?'':'<div class="note">此人本方案未派工。</div>'}${items}
 <div class="note">履历按标准项目号匹配。未分配时段没有明确待命、转场或休息记录。不能据此认定可随时调出。</div>`,{type:'worker',w,source})
}
function order(id,sid=null,onlyLinks=false){
 const o=O[id],a=lookup[id],p=plan(),rows=p.orders[id]||[],people=new Set(rows.flatMap(crew)),att=`data-o="${id}"`;
 state.sel=id;state.packet=sid?pid(id,sid):'';
 let controls=btn('locateOrder',ic('locate')+'定位项目','tinted',att)+btn('newLink','新增搭接','primary',att+(sid?` data-s="${sid}"`:''))+(a.cross.length?btn('group','跨单搭接图','',att):'');
 let html=`<div class="linebar">${tag(P[o.priority],o.priority)}${tag(rows.length?'已排入':'未排',rows.length?'good':'')}${tag(o.team)}<small>名称、班组模拟</small></div><div class="actions">${controls}</div>`;
 const linksFor=()=>`<h3>跨单搭接 · ${a.cross.length}</h3>${a.cross.map(linkCard).join('')||'<p class="muted">尚无跨单关系</p>'}<h3>单内依赖 · ${a.local.length}</h3>${a.local.map(linkCard).join('')||'<p class="muted">尚无单内依赖</p>'}`;
 if(!onlyLinks){
  const n=Array.from(people).filter(w=>known(w,id)).length;
  html+=kv([['工序数',o.steps.length],['施工去重',people.size+' 人'],['有同项目履历',n+' 人']]);
  if(sid){
   const relevant=[...a.cross,...a.local].filter(i=>G.edges(links[i]).some(e=>e.from===id&&e.end===sid||e.to===id&&e.start===sid));
   html+=`<div class="note">当前选中 <b>${sid} · ${S(id,sid).name}</b>　${btn('orderLinks','维护本单搭接','txt',att)}<br>${relevant.map(i=>esc(describe(links[i]))).join('<br>')||'没有关联工序'}</div>`
  }
  html+=o.steps.map(s=>{
   let r=p.steps[pid(id,s.id)];
   return `<div class="block ${sid===s.id?'selected':''}"><div class="rtitle"><b>${s.id}　${s.name}</b><b>${r?period(r):'未排入'}</b></div><small>维标节点 ${s.start} → ${s.end}　·　${s.minutes} 分钟　·　${roleText(s)} ${s.grades?'（含 1 名二级及以上钳工）':''}</small>
   ${r?Object.entries(r.crew).map(([t,ids])=>ids.map(w=>`<div class="subline">${btn('worker',w+' '+W[w].name,'txt',`data-o="${id}" data-w="${w}"`)} ${tag(t+(W[w].main===t?'':' · 兼岗'),W[w].main===t?'':'warn')}${tag(known(w,id)?'有项目履历':'无项目记录',known(w,id)?'good':'')}</div>`).join('')).join(''):''}
   <div class="linebar">${btn('pickFrom','设为前置，去图上选后置','txt',att+` data-s="${s.id}"`)} ${btn('newLink','设置前置','plain muted',att+` data-s="${s.id}"`)}</div></div>`
  }).join('')
 }
 html+=linksFor();
 const pair=D.mutex.filter(m=>m.includes(id)).flat().filter(x=>x!==id);
 if(pair.length)html+='<h3>互斥项目</h3>'+pair.map(x=>btn('order',O[x].standard+' · '+x,'txt',`data-o="${x}"`)).join('');
 panel(o.name,o.standard+' / '+id+' · '+p.n+' 人方案',html,{type:'order',id,sid,onlyLinks})
}


function gapText(x){return x.state==='off'?'后置未排':x.state==='missing'?'缺前置':x.state==='conflict'?'冲突 '+(-x.gap)+' 分':'满足'+(x.gap?' · '+x.gap+' 分':'')}
function labelEnd(o,k){return k.startsWith('s')?k+' '+S(o,k).name:'节点 '+k.slice(1)}
function describe(l){return l?O[l.from].standard+' '+labelEnd(l.from,l.end)+' → '+O[l.to].standard+' '+labelEnd(l.to,l.start):'—'}
function linkCard(i){
 const l=links[i],x=linkStatus[i][state.p],a=`data-i="${i}"`;
 return `<div class="pathcard"><div class="rtitle"><span class="flowkey">${l.from} → ${l.to}</span>${tag(gapText(x),x.state==='ok'?'good':x.state==='off'?'':'bad')}</div>${esc(describe(l))}<div class="linebar">${btn('editLink','编辑','txt',a)}${btn('deleteLink','删除','plain muted',a)}<div class="grow"></div>${btn('locateOrder','看前置','plain muted',`data-o="${l.from}"`)}${btn('locateOrder','看后置','plain muted',`data-o="${l.to}"`)}</div></div>`
}
function getPayload(ls=links,history=logs,r=rev){return {format:'T04-dependencies-v1',plan:D.plan,sha:D.signature,revision:r,links:ls,changes:history}}
function validate(obj){
 if(!obj||obj.format!=='T04-dependencies-v1'||obj.sha!==D.signature||obj.plan!=='T04'||!Number.isSafeInteger(obj.revision)||obj.revision<0||!Array.isArray(obj.links)||obj.links.length>10000)throw Error('请使用与本次 T04 快照一致的关系底表 JSON');
 if(obj.changes!==undefined&&(!Array.isArray(obj.changes)||obj.changes.some(c=>!c||!Number.isSafeInteger(c.rev)||['when','action','before','after','note'].some(f=>typeof c[f]!=='string'))))throw Error('关系文件的维护记录格式错误');
 G.check(obj.links)
}
function initLinks(){
 try{
  localRaw=localStorage.getItem(localKey);
  if(localRaw){const obj=JSON.parse(localRaw);validate(obj);links=obj.links;rev=obj.revision;logs=obj.changes||[];persisted=true}
 }catch(e){storageIssue='浏览器本地记录不可读。请另存关系文件后再关闭。'}
 reindex()
}
function commit(next,action,before,after,note='',undo=false,source=null){
 G.check(next);
 const updated=Math.max(rev,source?.revision||0)+1;
 const item={rev:updated,when:new Date().toLocaleString('zh-CN',{hour12:false}),action,before,after,note};
 const merged=new Map([...logs,...(source?.changes||[])].map(c=>[JSON.stringify(c),c]));
 const history=[...merged.values(),item],text=JSON.stringify(getPayload(next,history,updated));
 let stale=false;
 try{
  if(localStorage.getItem(localKey)!==localRaw)stale=true;
  else{localStorage.setItem(localKey,text);localRaw=text;storageIssue='';persisted=true}
 }catch(e){persisted=false;storageIssue='浏览器未允许保存。本页关系仅临时有效，请导出 JSON 或写入文件。'}
 if(stale)throw Error('其他页面已更新底表。请先导出本页备份，然后刷新后再编辑。');
 if(!undo){sessionUndo.push(links);if(sessionUndo.length>40)sessionUndo.shift()}else sessionUndo.pop();
 invalidate();links=next;rev=updated;logs=history;state.pick=null;reindex();
 const priorPage=state.page,scroll=ui.scrollTop;render();if(state.view==='table'){state.page=priorPage;page();ui.scrollTop=scroll}
 toast(persisted?'已写入本机关系底表 · R'+rev+'，点击「重新排程」按新关系计算':'已更新页面，请立即另存关系底表');
}
function manage(){
 const count=links.filter(isCross).length;
 const all=links.map((_,i)=>i).filter(i=>errors.some(a=>a.includes(i)));
 panel('搭接关系底表','T04 本次计划 · R'+rev,`
 <p>三套方案共用同一份关系。修改后需重新试算，本页临时结果将清除。${persisted?'修订已保存在当前浏览器。':storageIssue?esc(storageIssue):'当前为原始底表。'} 原始维标、已排时刻和正式系统保持不变。</p>
 ${kv([['单内工序关系',links.length-count],['跨单搭接',count],['与初始表差异',dirty]])}
 <div class="actions">${btn('newLink',ic('plus')+'新增关系','primary')}${btn('relTable','逐条维护','tinted')}${btn('pick','图上选两个工序')}</div>
 <h3>展示班表与当前关系核对</h3>${kv(plans.map((p,i)=>[p.n+' 人',errors[i].length+' 条冲突',errors[i].length?'bad':'good']))}
 <small>后置未排的项目不计冲突。已排后置缺少前置或提前开工均提示。关系变更后需重新排程。</small>
 ${all.slice(0,4).map(linkCard).join('')}${all.length?btn('conflictTable','查看所有冲突 · '+all.length,'txt'):''}
 <h3>把底表保存到文件</h3><p class="muted">下次在别的电脑或浏览器打开时，可导入 JSON。通过文件选择器打开的文件允许主动写回。暂不支持文件写入的浏览器可下载新副本。</p>
 <div class="actions">${btn('saveFile',ic('down')+(externalFile?'写入已选底表':'另存关系底表'),'primary')}${btn('download','下载 JSON')}${btn('openFile','打开并导入')}</div>
 ${externalFile?`<div class="note">已选文件　${esc(externalFile.name)}　${btn('detach','解除关联','txt')}</div>`:''}
 <div class="actions">${btn('fullCSV','完整关系 CSV')}${btn('nativeCSV','四列搭接 CSV')}${btn('logs','查看变更记录')}</div>
 <div class="alert">四列搭接 CSV 仅含前后端均为节点的跨单关系。单内工序和指定单道工序的关系请用完整关系表或 JSON，避免扩大搭接范围。</div>
 <div class="actions">${btn('undo','撤销上次修改','',sessionUndo.length?'':'disabled')}${btn('reset','恢复初始关系','danger',dirty?'':'disabled')}</div><div id="filemsg"></div>`,{type:'manage'})
}
let activeEditor=null;
const optionsFor=(o,pre,selected)=>{
 if(!o)return '';
 const nodes=Array.from(new Set(o.steps.map(s=>pre?s.end:s.start))).sort((a,b)=>a-b);
 return '<optgroup label="按工序">'+opt(o.steps.map(s=>[s.id,s.id+' · '+s.name+'（节点 '+s.start+'→'+s.end+'）']),selected)+'</optgroup><optgroup label="按节点">'+opt(nodes.map(n=>['n'+n,'节点 '+n+' · '+(pre?'结束于此的全部工序':'由此出发的全部工序')]),selected)+'</optgroup>'
};
function resolveInput(value){let v=value.trim().toUpperCase().split(/\s+/)[0];return O[v]?.id||std[v]||D.orders.find(o=>o.name===v)?.id||''}
function editRelation(l,i=-1,remove=false){
 let a=O[l.from],b=O[l.to];
 const endpart=(pre,o,endpoint)=>`<div class="block"><h4>${pre?'① 前置 · 等待完成':'② 后置 · 才能开工'}</h4><label class="field">标准项目或委托单<input id="${pre?'src':'dst'}" value="${o?.id||''}" placeholder="输入单号、标准号或名称" list="projectlist" autocomplete="off"></label>
 <div class="muted" id="${pre?'src':'dst'}Name">${o?o.standard+' · '+o.name:''}</div>
 <label class="field">${pre?'前置结束端':'后置开始端'}<select id="${pre?'endpoint':'startpoint'}">${optionsFor(o,pre,endpoint)}</select></label></div>`;
 activeEditor={i,remove};
 panel(remove?'确认删除搭接':i===-1?'新增搭接关系':'修改搭接关系','T04 · 仅本次计划生效',`
 <p class="muted">按工序只关联指定工序。按节点要等前置节点的全部入边完成，后置节点的所有出边才可开工。多条前置须全部满足。</p>
 ${remove?'<div class="alert">'+esc(describe(l))+'<br>删除会放宽该约束，请核对现场要求。</div>':endpart(true,a,l.end)+endpart(false,b,l.start)}
 <datalist id="projectlist">${D.orders.map(o=>`<option value="${o.id}">${o.standard} ${o.name}</option>`).join('')}</datalist>
 <div id="preview"></div><label class="field">维护说明（选填）<input id="reason" maxlength="160" placeholder="例如，需等电气检测完成后再复装"></label>
 <div id="formErr"></div><div class="bottom">${btn('apply',remove?'确认删除并保存':'保存到关系底表',remove?'danger':'primary','id="apply"')}${i>=0&&!remove?btn('deleteLink','删除','danger',`data-i="${i}"`):''}${btn('close','取消')}</div>`,{type:'edit'});
 preview()
}
function pending(){
 let {i,remove}=activeEditor;
 let old=i<0?null:links[i],next=links.slice();
 if(remove){next.splice(i,1);return {old,next}}
 let l={from:resolveInput($('#src').value),end:$('#endpoint').value,to:resolveInput($('#dst').value),start:$('#startpoint').value};
 if(!l.from||!l.to)throw Error('请选择有效的前置和后置委托单。');
 if(old)next[i]=l;else next.push(l);
 G.check(next);return {l,old,next}
}
function preview(){
 const el=$('#preview');$('#apply').disabled=false;
 try{
  let {l,old}=pending();if(!l){el.innerHTML='';return}
  const impacts=plans.map((p,i)=>G.impact(l,i)),bad=impacts.some(x=>['missing','conflict'].includes(x.state));
  const pairs=G.edges(l);
  el.innerHTML=`<b>实际约束 ${pairs.length} 对工序</b><p class="muted">${pairs.map(e=>e.from+'/'+e.end+' → '+e.to+'/'+e.start).join('　')}</p>
   <table><thead><tr><th>方案</th><th>前置完成</th><th>后置开始</th><th>核查</th></tr></thead><tbody>${impacts.map((x,i)=>`<tr><td>${plans[i].n} 人</td><td>${tm(x.finish)}</td><td>${tm(x.begin)}</td><td>${tag(gapText(x),x.state==='ok'?'good':x.state==='off'?'':'bad')}</td></tr>`).join('')}</tbody></table>
  ${bad?'<div class="alert"><label><input type="checkbox" id="ack"> 已知展示班表存在冲突，仍保存新关系，标记待重新排程</label></div>':''}`;
  if(old&&sameL(l,old))$('#apply').disabled=true
 }catch(e){el.innerHTML='<div class="alert error">'+esc(e.message)+'</div>';$('#apply').disabled=true}
}
function apply(){
 try{
  const {l,old,next}=pending();
  if(l&&plans.some((_,i)=>['missing','conflict'].includes(G.impact(l,i).state))&&!$('#ack')?.checked)throw Error('请先确认展示班表冲突提示。');
  commit(next,l?(old?'修改':'新增'):'删除',describe(old),describe(l),$('#reason').value);
  closePanel()
 }catch(e){$('#formErr').innerHTML='<div class="alert error">'+esc(e.message)+'</div>'}
}
function confirmChange(kind,next,file=null,handle=null){
 try{G.check(next)}catch(e){toast(e.message);return}
 const txt=kind==='reset'?'恢复初始关系':kind==='undo'?'撤销本次会话的上一次修改':'导入本地关系底表';
 const orig=new Set(links.map(graphKey));let added=0;for(let x of next)if(!orig.delete(graphKey(x)))added++;
 panel(txt,'提交前核对',`<p>${esc(file||'仅替换本次计划的关系记录。')}</p>
  ${kv([['新关系总数',next.length],['新增',added],['移除',orig.size]])}
  <h3>变更后三案的时间冲突数</h3>${kv(plans.map((p,i)=>[p.n+' 人',next.filter(l=>['missing','conflict'].includes(G.impact(l,i).state)).length+' 条']))}<p>导入或恢复后，三份原班表会按当前关系重新检查，工序时刻保持不变。请先备份现有修改。</p>
  <div class="actions">${btn('confirmChange','确认并写入本机底表','primary')}${btn('manage','返回')}</div>`,{type:'replace',next,kind,txt,handle,file})
}
let fileStamp='';
async function readFile(force=false){
 try{
  if(!force&&window.showOpenFilePicker){
   let [h]=await showOpenFilePicker({multiple:false,types:[{description:'T04 关系底表',accept:{'application/json':['.json']}}]});
   await importFile(await h.getFile(),h)
  }else $('#loadfile').click()
 }catch(e){if(e.name==='AbortError')return;if(e.name==='SecurityError'||e.name==='NotAllowedError')$('#loadfile').click();else toast('读取失败 · '+e.message)}
}
async function importFile(file,h){
 if(!file||file.size>16000000)throw Error('无效的关系底表，文件须小于 16 MB');
 let raw=await file.text(),x=JSON.parse(raw.replace(/^\uFEFF/,''));
 validate(x);confirmChange('import',x.links,file.name,h);dialog.fileStamp=raw;dialog.source=x
}
const fileText=()=>JSON.stringify(getPayload(),null,2),fileName=()=>'T04-搭接关系底表-R'+rev+'.json';
function download(){fileDownload(fileText(),fileName(),'application/json;charset=utf-8')}
async function saveFile(){
 if(!window.showSaveFilePicker&&!externalFile){download();toast('当前浏览器已改为下载 JSON，保留它可恢复关系。');return}
 try{
  let h=externalFile||await showSaveFilePicker({suggestedName:fileName(),types:[{description:'T04 关系文件',accept:{'application/json':['.json']}}]});
  let current=await h.getFile(),now=await current.text();
  if(externalFile&&now!==fileStamp)throw Error('文件在上次读取后已变化，请另存副本或重新导入。');
  if(!externalFile&&current.size){try{validate(JSON.parse(now))}catch(e){throw Error('所选文件不是本次的关系底表，请另存到新文件。')}}
  let raw=fileText(),out=await h.createWritable();await out.write(raw);await out.close();
  const actual=await (await h.getFile()).text();if(actual!==raw)throw Error('写入后核对未通过，请下载独立副本。');
  fileStamp=raw;externalFile=h;manage();toast('写入并重新读取验证成功 · '+h.name)
 }catch(e){if(e.name!=='AbortError'){toast('未写入 · '+e.message+' 可另行下载 JSON。')}}
}
function help(){
 panel('使用说明','V8.3 联动试算 · 本机运行',`<h3>1　从项目查人员</h3><p>最上方切换 689、622 和 318 人方案。三案均排入相同的 359 张单，41 张未排可通过筛选找到。每个工序条按时间安放，端部留白用于画箭头，不代表额外工时。</p>
 <p>点击项目名称看全单，点工序看维标节点，点人员编号看姓名和全天日程。橙色下划线提示兼岗。点击人员日程中的项目可返回对应工序。</p>
 <h3>2　查看上下搭接</h3><p>实线为单内依赖，可以点击连线直接修改。点项目旁的“跨单”并排查看直接前置、本单和后置，紫色虚线跨行标注。点击“搭接”查看准确清单，红线标识当前时间冲突。</p>
 <h3>3　图上修改并落表</h3><p>选择“图上维护搭接”，先后点两个工序块的标题。可以跨项目搜索，也可改选节点。检查三套方案的影响后保存。修改、删除已有关系可从项目的“搭接”或关系底表进入。</p>
 <p>编辑默认限本次计划，在当前浏览器保存。建议用“关系底表 → 另存关系底表”写出 JSON；浏览器支持时，下次“打开并导入”该文件后可主动写回。若浏览器不支持直接写文件，请下载 JSON，并在下次打开时导入。</p>
 <h3>4　统计范围和资料来源</h3><p>本次为 T04 合成数据。原始班表保留标准项目号、委托单、工序 ID、人员编号、时间和履历。姓名、班组、项目名称及工序名称均为模拟展示名，不能据此认定派工或转场。履历仅指参与过同标准项目。</p><p>净窗为 08:30–15:30。上方利用率以各案施工去重人数为分母，固定 700 人名册口径三案均为 45.00%。无明确待命记录，施工空档标记为未分配。</p><div class="alert">选择上方原始方案作为基线，保存关系后点「重新排程」。试算固定同一批 359 单和 8 小时窗口。结果仅在本页比较，可导出留档。每次从选中的原始班表重算，改关系会清除旧试算。未连接生产系统，不下发任务。</div>`,{type:'help'})
}


function cleanView(v){
 state.view=v;state.query='';state.filter='all';state.trade='all';state.group=null;state.only=false;state.page=0;state.packet='';state.pick=null
}
function go(v,target,options={}){
 closePanel();cleanView(v);Object.assign(state,options);render(false,target);
}
function locate(o,s,w){
 go('project',o,{sel:o,packet:s?pid(o,s):'',w:w||'',at:null});
 if(s){let r=plan().steps[pid(o,s)];if(r){const {x}=coord(r);ui.scrollLeft=Math.max(0,x-(ui.clientWidth-210)/2)}}paint()
}
function zoom(step){
 let x=ui.scrollLeft,old=cell;state.zoom=step?Math.max(72,Math.min(230,cell+step)):0;
 drawLanes(x,ui.scrollTop);ui.scrollLeft=x*cell/old;paint()
}
function chooseTime(t,only){
 state.at=state.at===t&&state.only===only?null:t;state.only=state.at!==null&&only;state.group=null;
 if(state.only)state.filter='all';render(false)
}
function clickAction(el){
 let {do:k,w,o,s,i,t,view}=el.dataset;i=+i;t=+t;
 if(k.startsWith('live'))return liveAction(k,el);
 const side=el.closest('[data-side]')?.dataset.side;
 if(side!=null&&paired()&&k!=='editLink')showSide(side==='1');
 switch(k){
 case 'plan':if(!trials[i]&&paired())cleanView('project');state.p=i;reindex();render();break;
 case 'sameDetail':{
  const d=dialog;if(!trials[i]&&paired())cleanView('project');state.p=i;reindex();render();
  if(d.type==='order')order(d.id,d.sid,d.onlyLinks);else worker(d.w,d.source);break
 }
 case 'tab':if(view==='pair'){openPair();break}go(view,null,{at:state.at});break;
 case 'order':order(o);break;
 case 'locateOrder':locate(o);break;
 case 'goStep':locate(o,s,w);break;
 case 'step':
  if(state.pick){
   if(state.pick.from){
    const l={...state.pick,to:o,start:s},j=links.findIndex(x=>sameL(x,l));
    editRelation(l,j)
   }
   else{state.pick={from:o,end:s};render()}
  }else order(o,s);
  break;
 case 'group':
  go('project',null,{group:o,sel:o,at:null});break;
 case 'leaveGroup':locate(state.group);break;
 case 'worker':worker(w,o);break;
 case 'goWorker':go('person',w,{w,at:null});break;
 case 'history':go('table',null,{tbl:'history',query:w});break;
 case 'time':chooseTime(t,true);break;
 case 'chartTime':state.at=t;drawChart();break;
 case 'clearTime':state.at=null;state.only=false;render(false);break;
 case 'atProjects':case 'atWorkers':go(k==='atProjects'?'project':'person',null,{at:t,only:true});break;
 case 'series':{
  const v=['施工占用','未占用',...TR,'转场','明确待命'][+el.dataset.series];
  if(state.legend.has(v)){if(state.legend.size>1)state.legend.delete(v)}else state.legend.add(v);
  drawChart();break}
 case 'chartCompare':state.compare=!state.compare;render();break;
 case 'demandTable':go('table',null,{tbl:'demand'});break;
 case 'scrollTop':ui.scrollTop=0;break;
 case 'plus':zoom(24);break;
 case 'minus':zoom(-24);break;
 case 'fit':zoom(0);break;
 case 'clearAll':go(state.view,null,{at:null});break;
 case 'previous':state.page--;page();break;
 case 'next':state.page++;page();break;
 case 'csv':csv();break;
 case 'help':help();break;
 case 'close':closePanel();break;
 case 'manage':manage();break;
 case 'orderLinks':order(o,null,true);break;
 case 'relTable':case 'conflictTable':go('table',null,{tbl:'links',filter:k==='conflictTable'?'any':'all'});break;
 case 'logs':go('table',null,{tbl:'log'});break;
 case 'pick':
  if(state.view!=='project'){go('project',null,{pick:{},at:null});break}
  closePanel();state.pick=state.pick?null:{};render();break;
 case 'pickFrom':go('project',o,{sel:o,at:null,pick:{from:o,end:s}});break;
 case 'newLink':editRelation({from:'',end:'s1',to:o||state.sel||'',start:s||'s1'});break;
 case 'editLink':editRelation(links[i],i);break;
 case 'deleteLink':editRelation(links[i],i,true);break;
 case 'apply':apply();break;
 case 'reset':confirmChange('reset',G.base.slice());break;
 case 'undo':if(sessionUndo.length)confirmChange('undo',sessionUndo.at(-1));break;
 case 'confirmChange':{
  const d=dialog;commit(d.next,d.txt,links.length+' 条',d.next.length+' 条',d.file||'',d.kind==='undo',d.source);
  if(d.kind==='import'){externalFile=d.handle||null;fileStamp=d.fileStamp||''}manage();break}
 case 'download':download();break;
 case 'saveFile':saveFile();break;
 case 'openFile':readFile();break;
 case 'detach':externalFile=null;fileStamp='';manage();break;
 case 'fullCSV':case 'nativeCSV':go('table',null,{tbl:k==='nativeCSV'?'native':'links'});csv();break;
 }
}
document.addEventListener('click',e=>{
 if(e.target===shade){closePanel();return}
 const el=e.target.closest('[data-do]');if(!el||el.disabled)return;
 tip.hidden=true;
 try{clickAction(el)}catch(err){console.error(err);toast(err.message)}
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){
  if(!drawer.hidden)closePanel();else if(state.pick){state.pick=null;render()}else if(state.group)locate(state.group)
 }
 if(e.key==='Tab'&&!drawer.hidden){
  const f=Array.from(drawer.querySelectorAll('button:not(:disabled),input,select,summary,textarea')).filter(el=>el.offsetWidth>0);
  if(e.shiftKey&&document.activeElement===f[0]){e.preventDefault();f.at(-1)?.focus()}
  else if(!e.shiftKey&&document.activeElement===f.at(-1)){e.preventDefault();f[0]?.focus()}
 }
 if((e.key==='Enter'||e.key===' ')&&e.target.matches('[role=button][data-do]')){e.preventDefault();clickAction(e.target)}
});
document.addEventListener('input',e=>{
 const el=e.target,id=el.id;
 if(id==='search'){
  state.query=el.value.trim();if(state.view==='table')filterTable();else{
   if(state.group){state.group=null;tools();$('#search').focus();$('#search').setSelectionRange(state.query.length,state.query.length)}
   drawLanes(0,0)
  }
 }
 if(id==='src'||id==='dst'){
  let o=O[resolveInput(el.value)],pre=id==='src';
  $('#'+id+'Name').textContent=o?o.standard+' · '+o.name:'请从列表选择或输入完整编号';
  $(pre?'#endpoint':'#startpoint').innerHTML=optionsFor(o,pre,pre?'s5':'s1');preview()
 }
});
document.addEventListener('change',e=>{
 const el=e.target,id=el.id;
 if(id==='tableSelect'){state.tbl=el.value;state.filter='all';state.query='';drawTable()}
 if(id==='relFilter'){state.filter=el.value;filterTable()}
 if(id==='page'){state.page=Math.trunc(+el.value||1)-1;page()}
 if(id==='filter'||id==='trade'||id==='only'){state.group=null;state[id]=id==='only'?el.checked:el.value;render(false)}
 if(id==='endpoint'||id==='startpoint')preview();
 if(id==='loadfile'){let file=el.files[0];el.value='';if(file)importFile(file,null).catch(e=>toast('导入失败 · '+e.message))}
});
function showTip(e,el){
 const side=el.closest('[data-side]')?.dataset.side;
 const onPlan=side==null?plan():side==='0'?baseline[state.p]:result().next;
 const {tip:k,w,o,s,t}=el.dataset;let msg='';
 if(k==='worker'){
  const tr=Object.entries(onPlan.steps[pid(o,s)].crew).find(([_,list])=>list.includes(w))?.[0];
  msg=`<b>${w}　${W[w].name}</b>　<small>模拟姓名</small><br>${W[w].team} · 主工种 ${W[w].main}<br>当前岗位　${tr}　${known(w,o)?'有同项目履历':'无同项目记录'}<br><small>点击查看全天日程</small>`
 }else if(k==='chart'){
  const x=plan().curve[+t/30-1];msg=`<b>${tm(x.t)}–${tm(x.t+30)}</b>　${x.all} 人<br>${TR.map((t,i)=>t+' '+x.by[i]).join('　')}<br><small>${x.orders.size} 张委托单 · 点击联动</small>`
 }else{
  const r=onPlan.steps[pid(o,s)],u=S(o,s);
  msg=`<b>${O[o].standard}　${O[o].name}</b><br>${o} · ${s} ${u.name} · 节点 ${u.start} → ${u.end}<br>${period(r)} · ${u.minutes} 分钟<br>${Object.entries(r.crew).map(([tr,a])=>tr+'　'+a.map(w=>w+' '+W[w].name).join('、')).join('<br>')}<br><small>${k==='job'?'点击返回项目':state.pick?'点击选择搭接端点':'点击工序查看明细及搭接'}</small>`
 }
 if(tip.innerHTML!==msg)tip.innerHTML=msg;tip.hidden=false;
 tip.style.left=Math.max(5,Math.min(innerWidth-tip.offsetWidth-10,e.clientX+14))+'px';
 tip.style.top=Math.max(5,e.clientY+tip.offsetHeight+20<innerHeight?e.clientY+16:e.clientY-tip.offsetHeight-10)+'px'
}
document.addEventListener('pointermove',e=>{const el=e.target.closest('[data-tip]');if(el&&e.pointerType!=='touch')showTip(e,el);else tip.hidden=true});
document.addEventListener('pointerleave',()=>tip.hidden=true);
ui.addEventListener('scroll',()=>{tip.hidden=true;paint()},{passive:true});
let rt;window.addEventListener('resize',()=>{clearTimeout(rt);rt=setTimeout(()=>{if($('#chunk'))drawLanes(ui.scrollLeft,ui.scrollTop)},140)});
// Boot in live.js after registering the replan controls.
