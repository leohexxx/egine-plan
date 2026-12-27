/* T04 single-window replanning. Each original plan remains an immutable baseline. */
const trials=[null,null,null],result=()=>trials[state.p],paired=()=>state.view==='pair';
const goals={stable:'少改动',people:'少用人',time:'早复机'};
const initial={goal:'stable',seconds:12,calendar:{date:'',before:0,after:0,enabled:true,weight:3,work:[],rest:[]}};
let settings=initial,busy=false,problem='',expired=false;
const configKey=localKey+'.settings';
try{
 const v=JSON.parse(localStorage.getItem(configKey));
 if(v&&Object.hasOwn(goals,v.goal)&&v.calendar&&Array.isArray(v.calendar.work)&&Array.isArray(v.calendar.rest))settings=v
}catch{}
function invalidate(){
 if(paired())cleanView('project');
 for(let i=0;i<3;i++){trials[i]=null;plans[i]=baseline[i]}
 G=LinkGraph.init(D);problem='';
}
function indexPlans(){G=LinkGraph.init({...D,plans});reindex()}
function showSide(after){
 const trial=result();if(!trial)return;
 plans[state.p]=after?trial.next:baseline[state.p];indexPlans();render()
}
function compareRows(before,after){
 const timed=new Set(),staff=new Set(),changed=new Set(),keys=new Set(),rows=[];
 function roster(r){return Object.keys(r.crew).sort().map(t=>t+' '+[...r.crew[t]].sort().join(' ')).join(' / ')}
 for(let a of before.rows){
  const id=a.order,k=pid(id,a.step),b=after.steps[k];
  const time=a.begin!==b.begin||a.finish!==b.finish,people=roster(a)!==roster(b);
  if(time)timed.add(id);if(people)staff.add(id);
  if(time||people){keys.add(k);changed.add(id);rows.push({a,b,time,people,old:roster(a),now:roster(b)})}
 }
 const drop=[],add=[];
 for(const w of Object.keys(W)){
  if(before.people[w].length&&!after.people[w].length)drop.push(w);
  if(!before.people[w].length&&after.people[w].length)add.push(w)
 }
 const oldKeys=new Set(G.base.map(graphKey)),added=links.filter(l=>!oldKeys.has(graphKey(l)));
 const newKeys=new Set(links.map(graphKey)),deleted=G.base.filter(l=>!newKeys.has(graphKey(l)));
 const linked=new Set([...added,...deleted].flatMap(l=>[l.from,l.to]).filter(id=>before.orders[id]));
 return {timed,crew:staff,changed,keys,rows,drop,add,added,deleted,linked}
}
const laneCenter=new WeakMap();
function liveHeight(h){
 return h+(result()&&(paired()||plan()===result().next)?result().extra:0)
}
function layoutChanges(p){
 // Preserve the original fork/join geometry except where newly parallel steps overlap.
 let max=2;
 for(const rows of Object.values(p.orders)){
  if(!rows.some((a,i)=>rows.slice(i+1).some(b=>
   a.begin<b.finish&&b.begin<a.finish&&!['s2s3','s3s2'].includes(a.step+b.step))))continue;
  const free=[];
  for(const a of [...rows].sort((l,r)=>l.begin-r.begin)){
   let slot=free.findIndex(t=>t<=a.begin);
   if(slot===-1)slot=free.length;
   free[slot]=a.finish;
   laneCenter.set(a,40+77*slot)
  }
  max=Math.max(free.length,max)
 }
 return (max-2)*77
}
function pairedOrders(){
 const {diff,next}=result(),old=baseline[state.p],filter=state.filter==='ends'?state.endSet:diff[state.filter];
 return D.orders.filter(o=>{
  const a=old.orders[o.id],b=next.orders[o.id];if(!a||filter instanceof Set&&!filter.has(o.id))return false;
  if(state.at!=null&&state.only&&!a.concat(b).some(r=>times(r.begin,r.finish,state.at)))return false;
  return match([o.standard,o.id,o.name,o.team].join(' '),state.query)||
    a.concat(b).some(r=>crew(r).some(w=>match(w+W[w].name,state.query)))
 }).sort((a,b)=>Number(diff.changed.has(b.id))-Number(diff.changed.has(a.id))).flatMap(o=>[o.id,o.id])
}
function pairedLane(id,after){
 const trial=result(),original=plans[state.p],prevBad=lookup[id].bad,from=baseline[state.p];
 const dep=lookup[id],indices=dep.local.concat(dep.cross),prior=indices.map(i=>linkStatus[i][state.p]);
 try{
  const p=plans[state.p]=after?trial.next:from;
  dep.bad=indices.filter(i=>{
   const x=(after?trial.graph:trial.originalGraph).impact(links[i],0);
   linkStatus[i][state.p]=x;return ['missing','conflict'].includes(x.state)
  });
  const d=trial.diff,detail=[d.timed.has(id)?'调时':'',d.crew.has(id)?'换人':''].filter(Boolean).join(' · ');
  const date=after?trial.data.calendar.selected:trial.data.calendar.original;
  return projectLane(id).replace('data-row=',`data-side="${after}" data-row=`).replace('<div class="left">',`<div class="left"><div class="pairtag">${after?'重排后':'重排前'} · ${p.n} 人　${date?date.slice(5):detail}</div>`)
 }finally{
  plans[state.p]=original;dep.bad=prevBad;indices.forEach((i,j)=>linkStatus[i][state.p]=prior[j])
 }
}
function pairTools(){
 const {added,deleted}=result().diff;
 return added.length+deleted.length?btn('liveLinks',ic('link')+'搭接变化 · '+(added.length+deleted.length),'tinted sm'):
 btn('liveCsv',ic('down')+'工序变化 CSV','tinted sm')
}
function linkReport(){
 const {diff,graph,originalGraph}=result();
 const desc=x=>x.state==='off'?'后置未排':tm(x.finish)+' → '+tm(x.begin)+'　'+(x.gap<0?'提前 '+(-x.gap)+' 分钟开工':x.gap===0?'紧接':'间隔 '+x.gap+' 分钟');
 let items=[...diff.added.map(l=>({l,add:true})),...diff.deleted.map(l=>({l,add:false}))];
 const card=({l,add})=>`<div class="diffrow">${tag(add?'新增':'移除',add?'good':'')} <b>${l.from}/${l.end} → ${l.to}/${l.start}</b><p>${esc(describe(l))}</p>
 原班表　${desc(originalGraph.impact(l,0))}<br>新班表　${desc(graph.impact(l,0))}
 <div class="actions">${btn('liveEnds','前后并排','sm',`data-o="${l.to}" data-from="${l.from}"`)}
 ${add&&isCross(l)?btn('liveGroup','查看新搭接连线','tinted sm',`data-o="${l.to}" data-from="${l.from}"`):''}</div></div>`;
 panel('搭接变化',`新增 ${diff.added.length} · 移除 ${diff.deleted.length} · 相对初始底表`,`<p>按前置结束 → 后置开始核对。移除关系仅供对照，不再限制施工。</p>
 ${items.slice(0,100).map(card).join('')}${items.length>100?'仅预览前 100 条，完整关系见试算 JSON。':''}`,{type:'changes'})
}
function openPair(){
 go('pair',null,{filter:result().diff.changed.size?'changed':'all',at:null})
}
const signed=n=>n>0?'+'+n:String(n);
function drawControls(){
 const x=result(),active=x&&x.next===plan(),c=settings.calendar;
 const actionBtn=btn('liveRun',busy?'正在求解…':'重新排程','primary',busy||expired?'disabled':'');
 let message=`<div class="livebase">${tag('基线 '+baseline[state.p].n+' 人')}<span>关系 R${rev}　·　${fmt(links.length)} 条</span></div>`;
 if(x){
  const {before:a,after:b,calendar}=x.data;
  message=`<div class="sides">${btn('liveBefore','重排前',!active?'sideon':'')}${btn('liveAfter','重排后',active?'sideon':'')}</div>
  <div class="livefacts">${[['投入',a.people,b.people,'人'],['峰值',a.peak,b.peak,'人'],['停机',a.finish,b.finish,'分']].map(([k,u,v,s])=>`<span>${k} <b>${u} → ${v}</b> ${s}</span>`).join('')}
  <span>变动 <b>${x.diff.changed.size}</b> 单</span>${calendar.selected?tag(calendar.selected+' '+(calendar.selected_rest?'休息日':'工作日'),calendar.selected_rest?'':'good'):''}</div>
  ${btn('liveReport','变化明细','tinted sm')}`;
  if(active&&!storageIssue)$('#notice').hidden=true;
 }else{
  message+=`<span class="livemsg">${dirty?'新搭接已纳入本次试算输入':'保存搭接后，可按新关系试算'}　·　${c.date?esc(c.date)+' '+(c.enabled?'避开休息日':'不计休息日'):'未设停机日，暂不评价休息日'}</span>${!dirty?btn('liveDemo','试一条跨单搭接','tinted sm'):''}`
 }
 const warn=expired?'其他页面已更新关系。请先刷新页面。':problem;
 $('#live').innerHTML=`<div class="livebar">${message}<div class="grow"></div>${btn('liveSetup',ic('edit')+goals[settings.goal]+' · 排程设置','sm',busy?'disabled':'')}${actionBtn}</div>
 ${warn?`<div class="livewarn">${esc(warn)} ${btn('manage','核对搭接','sm')}</div>`:''}`;
 if(x&&active)$('#metrics').firstElementChild.querySelector('small').textContent='重排后已排入';
 $('.mastClock').innerHTML=`<b>08:00 — ${x&&active?tm(x.data.after.finish):'16:00'}</b> ${x&&active?'预计停机':'停机窗口'} ${x&&active?x.data.after.finish/60:8} 小时 <span class="sep">/</span> 交付、试车各 30 分钟`;
}
async function replan(){
 if(busy||expired)return;
 const i=state.p,r=rev,config=settings,request={plan:i,links,...config};
 try{
  G.check(links);busy=true;problem='';drawControls();
  const response=await fetch('/api/replan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  const data=await response.json();
  if(r!==rev||expired||settings!==config){toast('试算期间输入有变，请重新排程。');return}
  if(!response.ok||data.status!=='feasible'){
   const kind=data.status==='infeasible'?'固定窗口不可行':data.status==='unknown'?'暂未找到可验收方案':'未完成试算';
   throw Error(kind+' · '+data.message)
  }
  const next=makePlan({version:'8.3',label:'重排后',n:data.after.people,rows:data.rows});
  const graph=LinkGraph.init({...D,plans:[next]});
  if(links.some(l=>['missing','conflict'].includes(graph.impact(l,0).state)))throw Error('页面复核发现搭接冲突');
  const diff=compareRows(baseline[i],next);
  trials[i]={data,config,next,diff,graph,originalGraph:LinkGraph.init({...D,plans:[baseline[i]]}),extra:layoutChanges(next)};
  plans[i]=next;indexPlans();
  if(i===state.p){
   closePanel();openPair();
   toast(`复核通过 · ${data.elapsed} 秒 · ${data.calendar.message}`)
  }else{render();toast('已完成 '+baseline[i].n+' 人基线的试算，请切回查看。')}
 }catch(e){
  if(r===rev)problem=baseline[i].n+' 人基线 · '+(e instanceof TypeError?'请检查本机调度服务是否启动。':e.message)+'　原有结果保持不变。'
 }finally{busy=false;drawControls()}
}
window.addEventListener('storage',e=>{
 if(e.key===localKey||e.key===null){expired=true;drawControls()}
});

function setup(){
 const {goal,seconds,calendar:c}=settings;
 const field=(id,name,n,max=30,min=0)=>`<label>${name}<input id="${id}" type="number" value="${esc(n)}" min="${min}" max="${max}" required></label>`;
 panel('排程设置','T04 · 对三套基线使用相同的试算规则',`
 <div class="livegrid"><label>优化目标<select id="goal">${opt(Object.entries(goals),goal)}</select></label>${field('budget','求解预算（秒）',seconds,60,1)}</div>
 <small>少改动优先保留原时刻和人员。少用人会尝试复用并修复 318 人班表。早复机按含试车的停机时长比较。求解预算不含数据读取、结果复核。</small>
 <h3>停机日期与休息日</h3>
 <div class="actions"><label><input type="checkbox" id="prefer" ${c.enabled?'checked':''}> 尽量避开休息日</label><div class="grow"></div>${btn('liveExample','试填周末示例','tinted sm')}</div>
 <div class="livegrid">
 <label>原停机日<input type="date" id="day" value="${esc(c.date)}"></label>${field('penalty','休息日罚分',c.weight,100)}
 ${field('earlier','可提前（天）',c.before)}${field('later','可顺延（天）',c.after)}
 </div>
 <p>默认周六、日休息。每移动一天计 1 分，休息日另加罚分。选总分最低的日期，同分先少移动。窗口为 0 时保留原日期。原样例没有日期，留空则不评估。</p>
 <div class="livegrid single">
 <label>额外休息日<input id="offDates" placeholder="如 2027-01-11, 2027-01-12" value="${esc(c.rest.join(', '))}"></label>
 <label>调休上班日<input id="workDates" placeholder="YYYY-MM-DD，多个日期可用逗号分隔" value="${esc(c.work.join(', '))}"></label>
 </div>
 <div class="note">整次停机按天平移，假定各候选日人员、班次和可用性相同。仅提出建议，不调整生产计划，不放松工时和休息硬约束。</div>
 <div id="setupError" role="alert"></div>
 <div class="actions">${btn('liveSaveRun','保存并重新排程','primary')}${btn('liveSave','保存设置','tinted')}${btn('close','取消')}</div>
 <p class="muted">改变设置会清除本页先前的试算。可先从变化明细导出。</p>`,{type:'setup'})
}
function saveSettings(run){
 const dates=s=>$(s).value.trim().split(/[,\s，、;；]+/).filter(Boolean);
 try{
  for(const el of $$('.livegrid input'))if(!el.reportValidity())return;
  const c={date:$('#day').value,before:+$('#earlier').value,after:+$('#later').value,enabled:$('#prefer').checked,weight:+$('#penalty').value,work:dates('#workDates'),rest:dates('#offDates')};
  for(const d of [...c.work,...c.rest]){
   if(!/^\d{4}-\d\d-\d\d$/.test(d)||d.startsWith('0000')||isNaN(Date.parse(d))||new Date(d).toISOString().slice(0,10)!==d)throw Error('日期无效 '+d);
   if(c.work.includes(d)&&c.rest.includes(d))throw Error(d+' 同时是休息日和工作日，请更正。')
  }
  if(!c.date&&(c.before||c.after||c.work.length||c.rest.length))throw Error('请填原停机日，才能比较这些日期。');
  const value={goal:$('#goal').value,seconds:+$('#budget').value,calendar:c};
  if(JSON.stringify(settings)!==JSON.stringify(value)){settings=value;invalidate();reindex()}
  closePanel();render();
  try{localStorage.setItem(configKey,JSON.stringify(settings))}catch{toast('本次设置只在当前页面生效。')}
  if(run)replan()
 }catch(e){$('#setupError').textContent=e.message}
}
function report(){
 const x=result(),d=x.diff,{before:a,after:b,calendar:c,elapsed,message}=x.data;
 const line=(title,u,v,unit='')=>`<tr><td>${title}</td><td>${u}</td><td>${v}</td><td>${signed(v-u)}${unit}</td></tr>`;
 const people=(title,ids,side)=>`<details><summary>${title} · ${ids.length} 人</summary><div class="actions">${ids.map(w=>btn('livePerson',w+' '+W[w].name,'sm',`data-w="${w}" data-after="${side}"`)).join('')||'无'}</div></details>`;
 panel('重排变化明细',`${baseline[state.p].n} 人基线　·　关系 R${rev}　·　${goals[x.config.goal]}　·　${elapsed} 秒`,`
 <div class="liveok">${ic('chart')} 独立复核通过　${b.orders} 张单 · ${fmt(b.steps)} 道工序 · ${fmt(b.active_edges)} 对生效依赖</div>
 <p>${esc(message)}</p>
 <div class="scroll"><table><thead><tr><th>指标</th><th>原班表</th><th>新班表</th><th>变化</th></tr></thead><tbody>
 ${line('施工去重人数',a.people,b.people,' 人')}${line('同时施工峰值',a.peak,b.peak,' 人')}${line('直接施工人时',a.minutes/60,b.minutes/60)}
 ${line('停机时长（分）',a.finish,b.finish)}<tr><td>复机时刻</td><td>${tm(a.finish)}</td><td>${tm(b.finish)}</td><td>${signed(b.finish-a.finish)} 分</td></tr></tbody></table></div>
 <p>停机从 08:00 算到最后一道工序完成并试车 30 分钟。固定 16:00 截止。时间变动 ${d.rows.filter(r=>r.time).length} 道，岗位人员变动 ${d.rows.filter(r=>r.people).length} 道。</p>
 <div class="actions">${btn('livePair','看前后甘特图','primary')}${btn('liveCsv','工序变化 CSV','tinted')}${btn('liveExport','完整试算 JSON')}</div>
 <h3>人员进出</h3>${people('退出本批施工',d.drop,0)}${people('新加入施工',d.add,1)}
 <small>点编号看对应班表的日程。退出不代表可立即调往其他机组。</small>
 <h3>停机日期建议</h3><p>${esc(c.message)}</p>
 ${c.original?`<div class="note">${c.original} → ${c.selected}　·　${c.selected_rest?'休息日':'工作日'}　·　总分 ${c.score}<br>假定各日人员和班次条件相同，仅供协调。</div>
 <details><summary>候选日评分 · ${c.candidates.length} 天</summary><div class="scroll"><table><thead><tr><th>候选日</th><th>日历</th><th>移动</th><th>休息日罚分</th><th>合计</th></tr></thead><tbody>${c.candidates.map(t=>`<tr><td>${t.date}</td><td>${t.rest?'休息':'上班'}</td><td>${signed(t.shift)} 天</td><td>${t.penalty}</td><td>${t.score}</td></tr>`).join('')}</tbody></table></div></details>`:''}
 <h3>分时投入</h3><div class="scroll"><table><thead><tr><th>时段</th><th>原人数</th><th>新人数</th><th>变化</th></tr></thead><tbody>${x.next.curve.map((t,i)=>line(tm(t.t)+' – '+tm(t.t+30),baseline[state.p].curve[i].all,t.all)).join('')}</tbody></table></div>
 <h3>工序变化 · ${d.rows.length} 道</h3>
 ${d.rows.slice(0,30).map(({a,b,old,now})=>`<div class="diffrow">${btn('liveLocate',O[a.order].standard+' / '+a.order+' · '+a.step,'txt',`data-o="${a.order}"`)}<br>前　${period(a)}　${esc(old)}<br>后　${period(b)}　${esc(now)}</div>`).join('')||'原排程满足本次关系，工序与派工相同。'}
 ${d.rows.length>30?'仅预览前 30 条，请查看前后甘特图或导出全部变化。':''}
 <p class="muted">限时搜索返回已复核可行方案，未保证全局最优。重排前一栏同样按最新关系标冲突。试算只保留在本页，刷新前可导出。</p>`,{type:'report'})
}
function exportChanges(){
 const rows=[['标准项目','委托单','工序','原开始','原结束','新开始','新结束','原人员','新人员'],...result().diff.rows.map(({a,b,old,now})=>[O[a.order].standard,a.order,a.step,tm(a.begin),tm(a.finish),tm(b.begin),tm(b.finish),old,now])];
 fileDownload('\uFEFF'+rows.map(line=>line.map(t=>'"'+t.replaceAll('"','""')+'"').join(',')).join('\r\n'),`T04-${baseline[state.p].n}人-R${rev}-工序变化.csv`,'text/csv;charset=utf-8')
}
function liveAction(k,el){
 switch(k){
  case 'liveSetup':setup();break;
  case 'liveDemo':editRelation({from:'O0004',end:'s3',to:'O0001',start:'s2'});break;
  case 'liveLinks':linkReport();break;
  case 'liveEnds':go('pair',null,{filter:'ends',endSet:new Set([el.dataset.from,el.dataset.o]),at:null});break;
  case 'liveGroup':showSide(true);go('project',el.dataset.from,{group:el.dataset.o,sel:el.dataset.o,at:null});break;
  case 'liveRun':replan();break;
  case 'liveSave':case 'liveSaveRun':saveSettings(k==='liveSaveRun');break;
  case 'liveExample':
   $('#day').value='2027-01-09';$('#earlier').value=0;$('#later').value=2;$('#penalty').value=3;
   $('#offDates').value=$('#workDates').value='';$('#prefer').checked=true;break;
  case 'liveBefore':case 'liveAfter':
   if(paired()){
    const target=vrows[Math.floor(ui.scrollTop/unitH)];
    cleanView('project');plans[state.p]=k==='liveAfter'?result().next:baseline[state.p];indexPlans();render(false,target)
   }else showSide(k==='liveAfter');
   break;
  case 'livePerson':showSide(el.dataset.after==='1');worker(el.dataset.w);break;
  case 'liveReport':report();break;
  case 'livePair':openPair();break;
  case 'liveCsv':exportChanges();break;
  case 'liveLocate':go('pair',el.dataset.o,{query:el.dataset.o,at:null});break;
  case 'liveExport':
   fileDownload(JSON.stringify({format:'T04-trial-v1',relations:getPayload(),config:result().config,original:D.plans[state.p],result:result().data},null,2),`T04-${baseline[state.p].n}人-R${rev}-试算.json`,'application/json');break
 }
}
initLinks();render(false);
