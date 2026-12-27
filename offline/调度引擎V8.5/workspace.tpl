<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>智慧检修 · V8.5 自适应借调</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f1f5f8;color:#172f47;font:14px/1.55 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
header{background:#132f44;color:white}header>div,main{max-width:1560px;padding:14px 2.4%;margin:auto}
.flex,nav,.tabs{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.grow{flex:1}
h1,h2,p,h3{margin:0}h1{font-size:21px}h2{font-size:16px}h3{font-size:15px}small,.sub{font-size:12px;color:#526b83}header small{color:#b4d0dd}.logo{border-radius:10px;padding:7px;background:#0da689}
button,select,input{font:inherit;color:inherit;background:white;border:1px solid #c9d7e2;border-radius:7px;padding:7px 12px;outline-offset:2px}input{max-width:130px}button,select{cursor:pointer}button:hover,.on{background:#e7f8f5;color:#006659;border-color:#54b7a8}button:disabled{opacity:.45;cursor:default}button.accent{background:#007f71;color:white;border-color:#007f71}button.accent:hover{background:#006659}.tag{font-size:12px;background:#e7f6f3;color:#00665d;border-radius:6px;padding:4px 8px}header .tag{background:#204759;color:#a9eedc}
nav{gap:4px;background:#0d2336;padding:4px;border-radius:9px}nav button{background:none;color:#cadfea;border:0;font-weight:600;padding:6px 17px}nav button.on{background:#f3fffe;color:#006a64}
.box,.tile{border:1px solid #dae5eb;border-radius:11px;background:white;padding:16px;margin-bottom:13px}
#cards{display:grid;grid-template-columns:repeat(6,1fr);gap:10px}.tile{padding:12px 14px;margin:12px 0}.tile strong{font-size:23px;display:inline-block;letter-spacing:-.5px}.tile .value{color:#7990a2;font-size:15px}.tile em{font-size:12px;font-style:normal;display:block}
.win{color:#007a68}.loss{color:#b25a20}.muted{color:#637d92}
.board{display:grid;grid-template-columns:1.1fr 1fr;gap:13px}.banner{padding:13px 14px;background:#ebf8f6;color:#15594f;border-radius:9px;margin:12px 0 8px}.banner b{color:#006b5e;font-size:17px}#tags{margin-top:12px;gap:6px}.tabs button{font-size:13px;padding:6px 11px}.tabs{gap:5px}select{max-width:260px}.sm{padding:5px 10px;font-size:13px}.view{color:#087566;font-size:12px;padding:4px 9px;border-color:#a0d6cc}
.wrap{max-height:466px;overflow:auto;margin:11px -16px -6px}table{border-collapse:separate;border-spacing:0;font-size:13px;width:100%;white-space:nowrap}
td,th{text-align:right;border-bottom:1px solid #e6edf1;padding:8px 10px}th{font-size:12px;color:#526c83;position:sticky;top:0;background:#eef4f8;z-index:2}td:first-child,th:first-child{padding-left:16px;text-align:left}td:last-child{padding-right:16px}tr:hover td{background:#f5fafc}tbody tr{cursor:pointer}.selected td{background:#e5f6f2}td b{color:#007a6b}
#bars{margin:12px 0}.barrow{display:grid;grid-template-columns:50px 1fr 117px;gap:9px;align-items:center;font-size:13px;margin:12px 0}.track{background:repeating-linear-gradient(to right,#f3f7fa 0,#f3f7fa calc(10% - 1px),#dce6ee calc(10% - 1px),#dce6ee 10%);height:22px;border-radius:3px;overflow:hidden}.track i{display:block;height:9px;background:#95a7b9;border-radius:3px}.track i:last-child{margin-top:3px;background:#008d7f}.barrow b{text-align:right;font-weight:600}
#foot{margin-top:10px;line-height:1.8}.slab{margin:10px 0;color:#47627a;font-size:13px}#plan{font-size:13px}.fail{color:#a13926;background:#fff3ec;padding:10px;border-radius:8px}
details p{margin:9px 0}summary{cursor:pointer;font-weight:600}.price label,.field{display:flex;flex-direction:column;gap:5px;font-size:12px;color:#485f74}.price input{font-size:14px;max-width:118px}dialog{border:0;border-radius:13px;padding:22px;width:720px;max-width:95vw;color:inherit;box-shadow:0 20px 80px #051e4245}dialog::backdrop{background:#0a263969}dialog .flex{margin:13px 0}dialog h3{margin-top:20px}dialog p{color:#47617a;margin:8px 0;font-size:13px}dialog input,dialog select{font-size:14px}dialog select{max-width:170px}.edit{display:flex;justify-content:space-between;padding:5px 0;align-items:center}#status{white-space:pre-wrap;line-height:1.8}
#layer{position:fixed;inset:0;background:white;z-index:10}#layer .flex{height:46px;padding:5px 14px;background:#0b2436;color:white;white-space:nowrap;overflow:auto;flex-wrap:nowrap}#layer button{color:#193646}iframe{height:calc(100% - 46px);width:100%;border:none;display:block}
@media(max-width:1140px){#cards{grid-template-columns:repeat(3,1fr);gap:7px;margin:12px 0}.tile{margin:0;padding:7px 12px}.tile strong{font-size:19px}.board{grid-template-columns:1fr}.box{padding:14px}.wrap{margin:8px -14px 0}}
@media(max-width:700px){#cards{grid-template-columns:repeat(2,1fr)}header>div,main{padding:10px}.flex{gap:6px}.barrow{grid-template-columns:40px 1fr 107px}.tile span{font-size:12px}nav button{padding:5px 11px}select{max-width:200px}h1{font-size:18px}}
</style></head>
<body><header><div class="flex">
<svg class="logo" width="43" height="43" viewBox="0 0 32 32"><path d="M3 5h17M10 15h18M3 25h12" stroke="white" stroke-width="5" stroke-linecap="round"/><circle cx="25" cy="25" r="3" fill="#93f5ce"/></svg>
<div><h1>多机组自适应调度</h1><small>智慧检修　/　V8.5　·　跨单位人员借调</small></div><div class="grow"></div>
<nav id="sizes"></nav><div class="grow"></div><span class="tag" id="source"></span><button id="start" class="accent">重新测算 ↗</button></div></header>
<main>
<div class="flex"><h2 id="title"></h2><span class="tag" id="label"></span><span class="sub" id="stats"></span><div class="grow"></div><label>对照　<select id="baseline"></select></label><button class="accent" id="gantt">打开前后甘特图</button></div>
<section id="cards"></section>
<div class="board"><section class="box">
<div class="flex"><h2>方案建议</h2><span class="tag" id="objective"></span><div class="grow"></div><small id="low"></small></div><div class="tabs" id="tags"></div>
<div id="selection" class="banner"></div><div id="plan"></div><div class="sub" id="foot"></div>
</section>
<section class="box"><div class="flex"><h2>各机组复机时刻</h2><div class="grow"></div><small>上排为对照　<span class="win">下排为当前方案</span></small></div><div id="bars"></div><div id="peak" class="sub"></div></section></div>
<section class="box">
<div class="flex"><h2>候选班表</h2><div class="tabs" id="tabs"></div><div class="grow"></div><button class="sm" id="reset">恢复归档</button><button class="sm" id="csv">导出本表 CSV</button><button class="sm" id="save">导出当前班表</button></div>
<div id="how" class="sub" style="margin-top:9px"></div><div class="wrap"><table><thead id="thead"></thead><tbody id="tbody"></tbody></table></div></section>
<details class="box" id="pricing"><summary>按现场价格择优　·　分机组设置停机价值、人员投入、加班、转场和借调费用</summary>
<p class="sub">填写比较所需的增量成本，空白视为零。按实际施工工号和跨单位工号分别去重。加班只填额外溢价，转场填额外损失，避免重复计算。</p>
<div class="flex price" id="fees"></div><div class="flex" style="margin-top:14px"><label>借调不超过 <input type="number" id="maxloan" min="0" placeholder="不限"> 人</label><label>累计停机上限 <input id="maxhours" type="number" min="0" placeholder="不限"> 台时</label><button id="rank" class="accent">筛选费用最低班表</button><button id="clear">清空</button></div><div class="slab" id="result"></div></details>
<details class="box"><summary>求解和验收口径</summary>
<p>先按同一单位调配，受阻时尝试班组交底错峰。开放合格人员后，根据首次借调规模试排不同上限，在工期改善附近缩小范围。固定工序时刻后再尝试换人，候选须通过原始数据全表复核。没有使用统一的固定借调人数。</p>
<p>工期优先按累计停机、最晚复机、借调去重人数依次筛选，同档用加班与转场合计加每人 30 分钟的比较权重。该权重用于择优，不计入实际工时。精简投入和减少加班转场都先保留最短工期。少量支援看停机收益占比与借调人数占比的最大差值。达到路径下界表示本例工期无法再缩短，不代表人力或费用全局最优。</p>
<p>工作量按同批完整委托单核算。累计台时是各台从停机到预计复机的时长之和。日修锁定仍占用人员，但定修指标扣除锁定日修本身。所有数据为合成样例，人员按工号去重。测算不向业务系统写入。</p>
<p>100 单可对照 V8.4 归档。500、1000 单的 V8.4 直接入口在预算内未找到整表，数值对照使用 V8.4 原压力测试调用的 V8.1 引擎重新运行。千单单位自排采用单独的稀缺工种保护补测。原始未找到结果不能视为不可行。</p>
</details>
</main>
<dialog id="dialog"><div class="flex"><h2>重新测算当前样例</h2><div class="grow"></div><button class="sm" id="cancel">关闭 ×</button></div>
<div id="settings">
<div class="flex"><label class="field">求解上限（秒）<input id="seconds" type="number" min="1" max="300" value="60"></label><label class="field">跨单位去重上限（人）<input id="cap" min="0" type="number" placeholder="自动探索"></label></div>
<p>不填人数时由引擎决定试排档位。填 0 仅在单位内排程。短时间预算可能只返回部分候选。</p>
<h3>人员不可用时段</h3><div class="flex"><select id="worker" aria-label="工号"></select><input type="time" id="begin" value="10:00"> 至 <input type="time" id="finish" value="11:00"><button id="block">添加时段</button></div>
<h3>追加工序搭接</h3><div class="flex"><select id="from"></select><select id="end"></select> → <select id="to"></select><select id="beginStep"></select><button id="edge">添加搭接</button></div>
<div id="edits"></div>
<p>只有已添加的条件参与测算。每次以原样例重新计算，变更仅保存在本页，刷新前可导出班表。</p>
<button id="submit" class="accent">开始联合求解</button></div><div id="status" class="slab"></div>
</dialog>
<div id="layer" hidden><div class="flex"><button id="back" class="sm">← 返回方案选择</button><strong id="which"></strong></div><iframe title="机组 对照甘特图"></iframe></div>
<script>
'use strict';
const samples=@@DB@@,template='@@FRAME@@';
const $=k=>document.getElementById(k),opt=(id,s)=>`<option value="${id}">${s}</option>`,btn=(id,s,act,cls='')=>`<button class="${cls}" data-${act}="${id}">${s}</button>`,
H=n=>+(n/60).toFixed(2),T=n=>(n>=1440?'次日 ':'')+String(Math.floor(n/60)%24).padStart(2,'0')+':'+String(n%60).padStart(2,'0'),
keys=['J1','J2','J3','J4'],names=['酸轧','镀锌','精轧','卷取'],labels={fast:'工期优先',bend:'少量支援',unit:'单位自排',staff:'精简投入',hours:'少加班转场',cost:'费用最低'},
live=location.protocol==='http:'&&location.hostname==='127.0.0.1', bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
async function expand(s){return new Response(new Blob([bytes(s)]).stream().pipeThrough(new DecompressionStream('gzip'))).json()}
const speed=(a,b)=>a.m.stop-b.m.stop||a.m.finish-b.m.finish||a.m.loans-b.m.loans||(a.m.travel+a.m.overtime+30*a.m.people)-(b.m.travel+b.m.overtime+30*b.m.people)||a.m.people-b.m.people;
let slimLocal,memoryBest,size=1000,run,stored,refs,used,option,before,tab=0,visible=[],ex,changes,active=false,rate=null,prices={},generation=0;
const rowTitle=r=>r.id==='B'?'V8.4 公司':r.id==='U'?'V8.4 单位':r.id+' '+(Object.keys(run.choices).filter(k=>run.choices[k]===r.id).map(k=>labels[k])[0]||r.phase);
const label=r=>rowTitle(r)+' · 借 '+r.m.loans+' 人';
function setup(n,trial=null){
 size=n;stored=samples[n];run=trial||stored;generation++;rate=null;prices={};$('result').textContent='';
 let old=stored.options.filter(x=>['U','B'].includes(x.id));
 refs=Object.fromEntries([...old,...run.options].map(r=>[r.id,r]));
 used=run.options.filter(x=>!['U','B'].includes(x.id));option=run.choices.fast||used[0].id;tab=0;before='B';
 const ref=refs[run.choices.fast]||used[0];
 slimLocal=used.filter(r=>!r.m.loans&&r.m.stop===ref.m.stop&&r.m.finish===ref.m.finish).sort((a,b)=>a.m.people-b.m.people||speed(a,b))[0];
 memoryBest=used.filter(r=>r.id.startsWith('H')).sort(speed)[0];
 if(memoryBest&&speed(memoryBest,ref)<0)option=memoryBest.id;
 $('source').textContent=live?'本机引擎 · 合成样例':'离线查看 · 合成样例';
 $('sizes').innerHTML=Object.keys(samples).map(k=>btn(k,k+' 单','size',+k===size?'on':'')).join('');
 $('title').textContent='四机组联合定修';$('label').textContent=trial?'本次重算':'已复验';
 $('stats').textContent=run.orders+' 张单　'+run.steps+' 道工序　'+run.roster+' 人名册';
 $('baseline').innerHTML=Object.values(refs).map(r=>opt(r.id,label(r))).join('');$('baseline').value=before;
 $('reset').disabled=!trial;
 paint()
}
function paint(){
 const x=refs[option],m=x.m,prev=refs[before],a=prev.m;
 $('cards').innerHTML=[['累计停机','stop','台时'],['最晚复机','finish',''],['跨单位实借','loans','人'],['施工去重','people','人'],['转场','travel','人时'],['定修加班','overtime','人时']].map(([t,k,u])=>{
 const f=u==='人时'||u==='台时'?H:k==='finish'?T:n=>n,delta=m[k]-a[k],d=k==='finish'?delta:f(delta);
 return `<div class="tile"><small>${t}${u?' · '+u:''}</small><div><span class="value">${f(a[k])} → </span><strong>${f(m[k])}</strong></div><em class="${d>0?'loss':d<0?'win':'muted'}">${d?(d>0?'+':'')+d+' '+(u||'分钟'):'持平'}</em></div>`
 }).join('');
 $('tags').innerHTML=Object.entries(run.choices).map(([k,id])=>btn(id,labels[k],'pick',id===option?'on':'')).join('');
 for(const [r,title] of [[slimLocal,'零借调精简'],[memoryBest,'历史优选']]){
  if(r&&!Object.values(run.choices).includes(r.id))$('tags').innerHTML+=btn(r.id,title,'pick',r.id===option?'on':'')
 }
 $('objective').textContent=rowTitle(x);$('low').textContent='工期下界 '+H(run.lower)+' 台时';
 $('selection').innerHTML=`<b>${m.loans?'实借 '+m.loans+' 人':'无需跨单位借人'}</b>　${m.stop===run.lower?'达到工序路径下界':'比工期下界多 '+H(m.stop-run.lower)+' 台时'}<br>施工投入 ${m.people} 人，跨单位同时支援最多 ${m.loanPeak} 人。${x.cap!=null?'本轮试排上限 '+x.cap+' 人。':''}`;
 const fast=refs[run.choices.fast],slim=refs[run.choices.staff];
 const diff=fast.m.people-slim.m.people;
 $('plan').textContent=diff>0?'同样最快工期下，精简方案还可少投入 '+diff+' 人，实借 '+slim.m.loans+' 人。可切换方案核对转场和加班。':'同一候选可能同时满足多个目标。可切换查看不同上限下的人员和工时变化。';
 if(slimLocal&&slimLocal.m.people>slim.m.people){
  const z=slimLocal.m,y=slim.m,sign=n=>n>0?'增加 '+H(n):n<0?'减少 '+H(-n):'持平';
  $('plan').textContent='工期相同时，不借人最少用 '+z.people+' 人，借 '+y.loans+' 人后少用 '+(z.people-y.people)+' 人。转场'+sign(y.travel-z.travel)+' 人时，加班'+sign(y.overtime-z.overtime)+' 人时。'
 }else if(memoryBest&&speed(memoryBest,fast)<0){
  $('plan').textContent='同一输入的历史优选已重新核验，借 '+memoryBest.m.loans+' 人。工期优先按钮保留本次独立求解结果，借 '+fast.m.loans+' 人。'
 }
 $('foot').textContent=`搜索 ${run.options.filter(x=>x.id.startsWith('S')).length} 条已验记录 · 首次通过 ${run.first} 秒 · 总求解 ${run.elapsed} 秒 · 预算 ${run.budget} 秒。${run===stored?'':'当前为临时试算，对照旧版时请留意新增条件。'}`;
 $('bars').innerHTML=keys.map((p,i)=>`<div class="barrow"><span>${names[i]}</span><div class="track"><i style="width:${(a.resume[p]-run.begins[p])/6}%"></i><i style="width:${(m.resume[p]-run.begins[p])/6}%"></i></div><b>${T(a.resume[p])} → ${T(m.resume[p])}</b></div>`).join('');
 $('peak').textContent='各机组窗口均为 10 小时　·　施工峰值 '+a.peak+' → '+m.peak+' 人　·　总施工 '+H(m.work)+' 人时';
 table()
}

const cols=['班表','实借','同时借调','施工人数','施工峰值','累计台时','最晚复机','转场人时','加班人时','估算费用','操作'];
const cells=r=>{let m=r.m;return [rowTitle(r),m.loans,m.loanPeak,m.people,m.peak,H(m.stop),T(m.finish),H(m.travel),H(m.overtime),prices[r.id]??'—']};
function table(){
 const menus=['推荐对比','按实借分档','全部候选','原版对照'];
 $('tabs').innerHTML=menus.map((t,i)=>btn(i,t,'tab',i===tab?'on':'')).join('');
 let ids=new Set(['B','U',...Object.values(run.choices)]);
 if(memoryBest)ids.add(memoryBest.id);
 if(slimLocal)ids.add(slimLocal.id);
 if(tab===0)ids.add(option);
 visible=Array.from(ids,id=>refs[id]).filter(Boolean);
 if(tab===2)visible=used.slice().sort((a,b)=>a.m.loans-b.m.loans||a.m.stop-b.m.stop);
 if(tab===1){
  const groups=new Map();
  for(let x of used.slice().sort((a,b)=>a.m.loans-b.m.loans||a.m.stop-b.m.stop||a.m.finish-b.m.finish||
     (a.m.travel+a.m.overtime+30*a.m.people)-(b.m.travel+b.m.overtime+30*b.m.people))){
    if(!groups.has(x.m.loans))groups.set(x.m.loans,x)
  }visible=Array.from(groups.values())
 }
 if(tab===3)visible=[refs.B,refs.U,refs[run.choices.fast],...used.filter(x=>x.id.startsWith('H'))];
 $('how').textContent=['相同方案合并展示。点行查看指标，点甘特图对比所选两套班表。','按不同实借人数分组，优先保留各组中累计停机最短的方案。','只展示完整通过复核的班表。因搜索路径不同，同样人数可有不同安排。',size===100?'H 为借调专题复核，S 为本次求解，分开对照。':'旧版数值采用 V8.4 原压力入口复跑。千单旧版单位结果来自补充试排。'][tab]+'　共 '+visible.length+' 条';
 $('thead').innerHTML='<tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr>';
 $('tbody').innerHTML=visible.map(r=>`<tr data-pick="${r.id}" class="${r.id===option?'selected':''}">${cells(r).map((c,i)=>'<td>'+(i===1?'<b>'+c+'</b>':c)+'</td>').join('')}<td>${btn(r.id,'甘特图','show','view')}</td></tr>`).join('');
}
async function api(path,data){
 const reply=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
 const result=await reply.json();
 if(!reply.ok)throw new Error(result.message||'未完成');return result
}
const escapeJSON=data=>JSON.stringify(data).replaceAll('<','\\u003c');
async function variant(id){
 if(run===stored||['B','U'].includes(id))return expand(stored.blob[id]);
 const {rows,briefings}=refs[id],{edges,blocked}=ex;
 return (await api('/view',{size,edges,blocked,options:[{rows,briefings}]})).variants[0]
}
async function show(){
 const a=before,b=option,gen=generation;
 $('gantt').disabled=true;$('gantt').textContent='正在整理班表…';
 try{
  const c=await expand(stored.fixture),labels={};
  for(const k of new Set([a,b])){
    c.variants[k]=await variant(k);
    if(gen!==generation||option!==b||before!==a)return;
    labels[k]=label(refs[k])
  }
  const src=new TextDecoder().decode(bytes(template)).replace('"PAYLOAD"',()=>escapeJSON({cases:[c],labels,left:a,right:b}));
  $('which').textContent=labels[a]+'　→　'+labels[b]+(a===b?'　（两边为同一方案）':'');
  document.querySelector('iframe').srcdoc=src;$('layer').hidden=false;document.body.style.overflow='hidden'
 }catch(err){alert('无法打开对比，请用新版 Edge 或 Chrome。'+err.message)}
 finally{$('gantt').disabled=false;$('gantt').textContent='打开前后甘特图'}
}
$('back').onclick=()=>{$('layer').hidden=true;document.querySelector('iframe').srcdoc='';document.body.style.overflow=''};
$('gantt').onclick=show;
function download(content,filename,type){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([content],{type}));a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
$('csv').onclick=()=>download('\uFEFF'+[cols.slice(0,-1).concat(['编号','试排上限','阶段','完成单量','施工人时',...names]),...visible.map(r=>[...cells(r),r.id,r.cap??'',r.phase,r.m.count,H(r.m.work),...keys.map(p=>T(r.m.resume[p]))])].map(r=>r.join(',')).join('\r\n'),'V85-'+size+'单对比.csv','text/csv');
$('save').onclick=async()=>{
 const id=option,x=await variant(id);
 download(JSON.stringify({sample:size,id,summary:refs[id].m,changes:run!==stored&&!['B','U'].includes(id)?ex:null,roster:x}), 'V85-'+size+'-'+id+'.json','application/json')
};
$('baseline').onchange=e=>{before=e.target.value;paint()};
$('reset').onclick=()=>{setup(size)};
document.addEventListener('click',e=>{
 for(const key of ['show','pick','tab','size','remove']){
  const el=e.target.closest('[data-'+key+']');if(!el)continue;
  const v=el.dataset[key];
  if(key==='show'){option=v;paint();show()}
  if(key==='pick'){option=v;paint()}
  if(key==='tab'){tab=+v;table();document.querySelector('.wrap').scrollTop=0}
  if(key==='size'&&!active)setup(+v);
  if(key==='remove'){changes.splice(+v,1);drawEdits()}
  return
 }
});
$('fees').innerHTML=[...names.map(s=>s+'/台时'),'转场/人时','加班/人时','投入/人','借调/人'].map((s,i)=>`<label>${s}<input type="number" min="0" id="f${i}" step="any" placeholder="未填"></label>`).join('');
function clearCost(){prices={};rate=null;$('result').textContent='';table()}
$('pricing').oninput=clearCost;
$('clear').onclick=()=>{for(const i of $('pricing').querySelectorAll('input'))i.value='';clearCost()};
$('rank').onclick=()=>{
 const q=Array.from({length:8},(_,i)=>Number($('f'+i).value)),max=Number($('maxloan').value||run.roster),hrs=Number($('maxhours').value||40);
 if(!Number.isInteger(max)||max<0||hrs<0||q.some(n=>!Number.isFinite(n)||n<0)||!q.some(Boolean)){$('result').textContent='请输入有效的限制和至少一项正单价。';return}
 const eligible=used.filter(x=>x.m.loans<=max&&x.m.stop<=60*hrs);
 if(!eligible.length){$('result').textContent='现有候选没有满足限制的班表。';return}
 for(const r of Object.values(refs)){
  const m=r.m;prices[r.id]=+[...keys.map(p=>(m.resume[p]-run.begins[p])/60),m.travel/60,m.overtime/60,m.people,m.loans].reduce((total,n,i)=>total+n*q[i],0).toFixed(2)
 }
 const win=eligible.sort((a,b)=>prices[a.id]-prices[b.id]||speed(a,b))[0];option=win.id;tab=0;paint();
 $('result').textContent='当前 '+eligible.length+' 条可选记录中，'+label(win)+' 费用最低，估算 '+prices[win.id].toLocaleString('zh-CN')+' 元。已在上方选中。'
};
function drawEdits(){
 $('edits').innerHTML=changes.map((x,i)=>`<div class="edit">${x.worker?x.worker+' '+T(x.begin)+'–'+T(x.finish):x.from+' '+x.end+' → '+x.to+' '+x.start}${btn(i,'移除','remove','sm')}</div>`).join('')
}
$('cancel').onclick=()=>{if(!active)$('dialog').close()};
$('dialog').oncancel=e=>{if(active)e.preventDefault()};
$('start').onclick=async()=>{
 const c=await expand(stored.fixture);$('dialog').showModal();
 $('status').textContent=live?'':'离线页面可直接查看全部预计算班表。要调用本机引擎请双击同目录“启动自适应调度.cmd”。';
 $('settings').hidden=!live;changes=run===stored?[]:[...ex.edges,...ex.blocked];drawEdits();
 $('worker').innerHTML=c.workers.map(w=>opt(w.id,w.id+' '+w.main)).join('');
 for(let [k,step] of [['from','end'],['to','beginStep']]){
  const el=$(k);el.innerHTML=c.orders.map(o=>opt(o.id,o.id)).join('');
  el.onchange=()=>{$(step).innerHTML=c.orders.find(o=>o.id===el.value).steps.map(s=>opt(s.id,s.id)).join('')};
  el.selectedIndex=k==='from'?0:1;el.onchange()
 }
};
function parse(s){const z=s.split(':').map(Number);return z[0]*60+z[1]}
$('block').onclick=()=>{
 const a=parse($('begin').value),b=parse($('finish').value);
 if(!(b>a)){$('status').textContent='结束时刻须晚于开始。';return}
 changes.push({worker:$('worker').value,begin:a,finish:b});drawEdits()
};
$('edge').onclick=()=>{changes.push({from:$('from').value,end:$('end').value,to:$('to').value,start:$('beginStep').value});drawEdits()};
$('submit').onclick=async()=>{
 const cap=$('cap').value===''?null:+$('cap').value,seconds=+$('seconds').value;
 if(!Number.isInteger(seconds)||seconds<1||seconds>300||cap!==null&&(!Number.isInteger(cap)||cap<0)){$('status').textContent='输入范围不正确。';return}
 const args={size,seconds,cap,edges:changes.filter(x=>x.from),blocked:changes.filter(x=>x.worker)};
 const controls=Array.from($('dialog').querySelectorAll('button,select,input'));controls.forEach(i=>i.disabled=true);active=true;
 const start=Date.now(),tick=()=>$('status').textContent='正在搜索并复验班表，已用 '+Math.floor((Date.now()-start)/1000)+' 秒。若未找到完整方案，将保留原结果。';tick();const it=setInterval(tick,500);
 try{
  const result=await api('/solve',args);
  if(result.status!=='feasible')throw new Error('预算内未得到通过复核的班表，原案保留。可增加时间或调整条件。');
  ex=args;setup(size,result);$('dialog').close()
 }catch(err){$('status').textContent=err.message}
 finally{clearInterval(it);active=false;controls.forEach(i=>i.disabled=false)}
};
setup(1000)
</script></body></html>
