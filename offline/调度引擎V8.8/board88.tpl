<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>V8.8 定年修 · 人数与动态调度</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f7;color:#16354b;font:14px/1.6 "Microsoft YaHei",system-ui;font-variant-numeric:tabular-nums}
header{background:#102e40;color:#fff}main,nav{max-width:1194px;margin:auto;padding:0 24px}nav,.row,footer{display:flex;align-items:center;gap:13px;flex-wrap:wrap}
nav{min-height:59px}nav span{color:#7ee1d5}a{color:#006c63;text-underline-offset:4px}nav a{color:white}.push{margin-left:auto}
h1{font-size:25px;margin:0}h2{font-size:17px;margin:0}h2 em{font-size:12px;font-style:normal;color:#03867d;margin-right:10px}
p{margin:6px 0;color:#466174}.top{padding-top:22px}button,select{font:inherit;border:1px solid #c4d4e0;background:white;padding:7px 15px;color:#234359;cursor:pointer;border-radius:6px}button[aria-pressed=true]{color:white;background:#096d66;border-color:#096d66}
button:hover,select:hover{border-color:#118379}button:focus-visible,select:focus-visible{outline:3px solid #ecac50}
article{margin-top:15px;border:1px solid #d9e3ea;border-radius:11px;padding:19px 23px;background:white}
#tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:16px}
#tiles div{border-radius:9px;padding:13px 18px;background:#fff;border:1px solid #d6e0e7}
#tiles strong{font-size:27px;display:block}#tiles div:last-child{background:#0c625c;color:white;border-color:transparent}
#tiles div:last-child small{color:#d3fbf2}small{color:#537085;font-size:13px}
.callout{margin-top:12px;padding:10px 16px;background:#fff2df;color:#844512;border-left:4px solid #d58126}
.note{margin-top:11px;padding:10px 14px;background:#e9f6f3;color:#155e59;border-radius:5px}
.scroll{overflow:auto;margin-top:9px}table{border-collapse:collapse;width:100%;white-space:nowrap}
th,td{padding:8px 13px;border-bottom:1px solid #dce5ea;text-align:right}
th{font-weight:500;font-size:13px;color:#456580;background:#f5f8fa}td:first-child,th:first-child{text-align:left}
tr:last-child td{border-bottom:0}tbody tr.pick{background:#eaf7f3;color:#075e54;font-weight:bold}td button{padding:3px 10px;font-size:13px}
.up{color:#a44c16}.down{color:#086f62}
.strip{display:flex;margin:13px 0 8px;gap:3px;border-radius:7px;overflow:hidden}
.strip div{padding:11px 4px;text-align:center;font-size:13px;min-width:0;overflow:hidden;line-height:1.4}
.strip b{display:block;font-size:18px}.core{background:#284d69;color:white}.maybe{background:repeating-linear-gradient(130deg,#fbe2b6 0px,#fbe2b6 6px,#f8d9a4 6px,#f8d9a4 9px);color:#774107}.saved{background:#0e8074;color:white}
.lanes{min-width:850px}.lane{display:grid;grid-template-columns:143px 1fr 201px;align-items:center;gap:12px;border-bottom:1px solid #e4ebf0}
.lane:last-child{border-bottom:0}.axis{font-size:12px;color:#5a7484}.track{height:49px;position:relative;background:linear-gradient(to right,#dbe6ee 1px,transparent 1px);background-size:8.33333% 100%}
.axis .track{height:26px;background:none}.axis .link{padding-left:19px}.axis i{font-style:normal;position:absolute;transform:translateX(-50%);top:2px}
.bar{position:absolute;top:7px;height:26px;border:1px solid white;border-radius:4px;display:grid;place-content:center;overflow:hidden;white-space:nowrap;font-size:12px}
.hist{background:#b5c4d0;height:5px;border:0;top:37px}.reserve{background:#fcc978;color:#713f0d}.urgent{background:#ae5126;color:white}
.link{font-size:12px;line-height:1.4;padding-left:5px}.legend{font-size:12px;color:#4f6579}.legend i{display:inline-block;width:10px;height:10px;margin:0 4px 0 8px;border-radius:2px}
footer{padding:18px 0 38px}summary{cursor:pointer;color:#04665c;margin-top:9px}#active{scroll-margin-top:12px}
@media(max-width:840px){nav,main{padding:10px 13px}h1{font-size:20px}.push{margin-left:0}.top{padding:5px 0}#tiles{grid-template-columns:1fr 1fr;gap:7px}#tiles div,article{padding:12px}#tiles strong{font-size:22px}.strip div{font-size:11px}.strip b{font-size:15px}select{max-width:100%;font-size:13px}.row,nav{gap:9px}nav b{width:100%}}
</style>
<header><nav><b>定年修　/　人效与调度</b><span>V8.8　合成试算</span><a class="push" href="#active">在施抢修</a><a href="#priority">优先级选单</a><a href="V8.8业务验收.html">逐项验收 ↗</a></nav></header>
<main>
<div class="row top"><h1>同一批委托单，最少需要多少人？</h1><div id="picks" class="row push"><button onclick="show(0)">500 单</button><button onclick="show(1)">1000 单</button></div></div>
<p id="summary"></p><div id="tiles"></div>
<article><div class="row"><h2><em>01</em>距离最少人数还有多远</h2>
<select class="push" id="scope" aria-label="人数比较口径"></select></div>
<div class="scroll"><div style="min-width:565px"><div id="strip" class="strip"></div></div></div><p id="difference"></p>
<div id="explain" class="callout"></div>
<details><summary>下界和上界怎么算</summary><p>先按前置工序、交底、转场、连续工作及滚动工时，计算一个人在较宽松条件下最多能承担的工作量。用整数核对人数下界。固定施工时刻后，还能数出一批因时间重叠或转场不足，任何人都无法兼任的岗位。</p>
<p>上界来自经过完整派工复核的班表。区间两端相等时，才能证明已达最少人数。下界计算适当放宽部分约束，因此区间可能较宽。固定时刻的下界只能用于同一份时间表。</p><a href="evidence/下界/说明.md">算法与证明条件</a>　<a href="evidence/对照/最优人数区间.csv">全部区间</a></details>
</article>
<article><div class="row"><h2><em>02</em>减少投入的代价</h2><small class="push">与原 S27 比较　·　时间变化按全批人时统计</small></div>
<div class="scroll" id="compare"></div><div id="trade" class="note"></div>
<p id="roster"></p>
<div class="row"><a id="workers">本方案施工明细</a><a href="evidence/对照/人员变化.csv">调入与退出人员</a><a href="evidence/对照/人数与代价.csv">各台复机与人时</a><a href="evidence/上界/上界对照.csv">22 套候选</a></div></article>
<article id="active"><div class="row"><h2><em>03</em>三人正在施工，突然需要抽人抢修</h2><select class="push" id="scene" aria-label="动态场景"></select></div>
<p>两名钳工和一名焊工共同施工。09:30 核实进度，已完成的部分保持原样。切换场景查看接替人员和下游工序怎样改变。</p>
<div class="legend"><i style="background:#b5c4d0"></i>原计划<i class="core"></i>实绩<i class="saved"></i>续作或后续工序<i class="reserve"></i>接班转场<i class="urgent"></i>抢修</div>
<div class="scroll"><div id="lanes" class="lanes"></div></div><div class="note" id="dynamic"></div>
<div class="row" style="margin-top:10px"><a href="evidence/动态/日修工序明细.csv">日修工序明细</a><a id="livefile">本场景输入与输出</a><a href="evidence/动态/说明.md">规则和边界</a></div>
</article>
<article id="priority"><div class="row"><h2><em>04</em>资源不足时先做哪些项目</h2><a class="push" href="evidence/分层/逐级选单.csv">选单底表</a></div>
<p>原数据所有项目均能完成。压力样例另在 12:30、15:30 两个验收时段限制专门岗位数量，检验必做、优先、允许延期的逐级取舍。</p>
<div class="scroll" id="counts"></div>
<p>每项显示完成单数 / 该级总单数。四种输入都核对了完整派工与数量上限。这项证明只针对完成单数。未自动延期或写回业务系统。</p></article>
<footer><a href="V8.8业务验收.html">116 条核查</a><a href="evidence/3条逐项处置.csv">3 条处置表</a><a href="evidence/V8.8专项验收.csv">专项测试</a><a href="README.md" class="push">使用与复测说明</a></footer>
</main>
<script>
const {series,cases,tiers}=@@DATA@@;
const $=id=>document.getElementById(id),tm=m=>[Math.floor(m/60),m%60].map(x=>String(x).padStart(2,'0')).join(':'),range=(a,b)=>tm(a)+'–'+tm(b);
let data;
const table=(labels,rows,pick=-1)=>'<table><thead><tr>'+labels.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map((r,i)=>'<tr class="'+(i===pick?'pick':'')+'">'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
const modes=['S27','balanced','frozen','cap','open'],labels=['原班表 S27','三项不增','保留工序时刻','借调不增，可调时刻','放开借调'];
function show(index){
 data=series[index];let current=$('scope').value||'1';
 $('scope').innerHTML=data.ranges.map((z,i)=>`<option value="${i}">${z.label}</option>`).join('');$('scope').value=current;
 document.querySelectorAll('#picks button').forEach((el,j)=>el.setAttribute('aria-pressed',index===j));
 let b=data.schedule.S27;
 $('summary').textContent=`四机组 · ${data.n} 张委托单，施工 ${b.work/60} 人时。以下所有方案逐台复机时间相同。${Object.keys(data.plans).map(k=>data.plans[k]+' '+tm(b.resume[k])).join('　')}。`;
 refresh()
}
function refresh(){
 const i=+$('scope').value,r=data.ranges[i],all=data.schedule,b=all.S27,k=['cap','cap','frozen','balanced','open','cap'][i],u=all[k],d=k=='balanced'?'三项不增':'借调不增';
 const tabs=[['原班表施工去重',b.people+' 人','原方案 '+b.loans+' 人借调'],['已验证可行人数',u.people+' 人','净减 '+(b.people-u.people)+' 人 · '+((b.people-u.people)*100/b.people).toFixed(1)+'%'],['最少人数区间',r.lower+'–'+r.upper,'下界至可行上界'],['尚未排除的差距','0–'+r.remaining+' 人','仍需验证，可能为零']];
 $('tiles').innerHTML=tabs.map(x=>`<div>${x[0]}<strong>${x[1]}</strong><small>${x[2]}</small></div>`).join('');
 const parts=[[r.lower,'已证明至少需要','core'],[r.remaining,'尚未确定','maybe'],[b.people-u.people,'已排出的净减','saved']];
 $('strip').innerHTML=parts.map(([v,t,c])=>`<div style="flex:${v}" class="${c}">${t}<b>${v} 人</b></div>`).join('');
 $('difference').textContent=`在所选条件下，已排出 ${r.upper} 人的完整班表，证明至少需要 ${r.lower} 人。区间宽度为 ${r.remaining} 人，占当前可行人数的 ${r.remaining_share}%。`;
 $('explain').textContent=i===5?'仅限新排程的每一道工序时刻都固定。若允许重新安排时刻，需要回到逐台复机不晚于 S27 的口径。':(i===2||i===3)?'仅限原班表每道工序起止时间不动。冻结时刻的下界不能用于可以调整时刻的方案。':i===0?'这里允许用完原始停机窗口。切换至逐台复机截止口径，可以缩小区间。':'下界按单人最多能承担的工作量计算，已放宽部分约束。尚未证明全局最优，不能把黄色部分当作可直接释放的人数。';
 const delta=v=>`<span class="${v>0?'up':'down'}">${v>0?'+':''}${v/60}</span>`;
 $('compare').innerHTML=table(['方案','施工人数','净减','借调','施工峰值','调时工序','转场变化','加班变化'],modes.map((key,j)=>{let z=all[key];return [j?`<button onclick="mode(${[0,3,2,1,4][j]})">${labels[j]}</button>`:labels[0],z.people,b.people-z.people,z.loans,z.peak,z.changed,delta(z.travel-b.travel),delta(z.overtime-b.overtime)]}),modes.indexOf(k));
 $('trade').textContent=`优先试排「三项不增」。在工序时刻、借调人数和转场总人时不变时，净减 ${b.people-all.balanced.people} 人，加班减少 ${(b.overtime-all.balanced.overtime)/60} 人时。放开借调相比「借调不增，可调时刻」仅再少用 ${all.cap.people-all.open.people} 人，借调增加 ${all.open.loans-all.cap.loans} 人。`;
 $('roster').textContent=`所选方案有 ${u.out} 人退出本批，另调入 ${u.enter} 人，净减 ${u.out-u.enter} 人。工号变化只指这一批委托单，不保证整天有空。`;
 $('workers').hidden=k==='frozen'||k==='open';$('workers').href=`evidence/对照/${data.n}-${d}-派工.csv`;
}
function mode(i){$('scope').value=i;refresh()}
$('scope').onchange=refresh;

$('scene').innerHTML=Object.keys(cases).map(x=>'<option>'+x+'</option>').join('');
function daily(){
 const label=$('scene').value,z=cases[label],t=z.daily_summary;
 $('livefile').href=`evidence/动态/${label}.json`;
 if(z.status!='proposal'){
   $('lanes').innerHTML='';$('dynamic').className='callout';$('dynamic').textContent='后继工序被锁定。给定范围内未找到满足锁定与抢修的班表，保留原安排并请管理人员确认。';return
 }
 const pc=m=>(m-480)*100/360,bar=(a,b,text,c)=>`<div class="bar ${c}" title="${range(a,b)} ${text}" style="left:${pc(a)}%;width:${pc(b)-pc(a)}%">${text}</div>`;
 const lane=(title,blocks,last,style='')=>`<div class="lane ${style}"><span>${title}</span><div class="track">${blocks}</div><span class="link">${last}</span></div>`;
 let marks='';for(let i=480;i<=840;i+=30)marks+=`<i style="left:${pc(i)}%">${tm(i)}</i>`;
 let text=lane('委托 / 工序',marks,'依赖与交接','axis');
 for(let x of z.daily_steps){
   let blocks=bar(...x.before,'','hist');
   x.planned.forEach(([a,b],idx)=>{const staff=idx?x.after:x.crew;
    blocks+=bar(a,b,staff.join(' '),b<=z.now?'core':'saved')});
   let info=x.depends.map(d=>d.order+' '+d.step+(d.lag?' +'+d.lag+' 分':'')).join('<br>')|| (x.replaced?'接替 '+x.crew[0]+' → '+x.after[0]:'原班续作');
   text+=lane(x.order+'　'+x.step,blocks,info)
 }
 for(let x of z.transfer)text+=lane(x.worker+'　转场',bar(x.begin,x.finish,'到岗','reserve'),range(x.begin,x.finish));
 for(let x of z.assignment)text+=lane(x.worker+'　抢修',bar(x.begin,x.finish,x.trade,'urgent'),range(x.begin,x.finish));
 $('lanes').innerHTML=text;$('dynamic').className='note';$('dynamic').textContent=`日修完工 ${tm(t.original_finish)} → ${tm(t.finish)}，延后 ${t.finish-t.original_finish} 分钟。共 ${t.labor} 人分，已确认 ${t.confirmed} 人分，剩余 ${t.remaining} 人分。交验须等尺寸复测完成，且焊缝检查完工满 30 分钟。定修复机没有推迟。`
}
$('scene').onchange=daily;
$('counts').innerHTML=table(['规模','场景','必做 P0','优先 P1','允许延期 P2','建议暂缓','完成数'],tiers.map(t=>[t.单数+' 单',t.场景,t.必做完成+' / '+t.原P0,t.优先完成+' / '+t.原P1,t.允许延期中完成+' / '+t.原P2,t.暂缓建议,t.数量证明==='counts_proven'?'已证最优':'未闭合']));
show(0);daily();
</script></html>
