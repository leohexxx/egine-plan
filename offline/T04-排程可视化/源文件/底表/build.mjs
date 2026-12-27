/* Run the builder beside a node_modules junction with bundled Node.js.
   node build.mjs <底表 directory> [temporary preview directory] */
import fs from 'node:fs/promises'
import {fileURLToPath} from 'node:url'
import path from 'node:path'
import assert from 'node:assert/strict'
import {FileBlob, SpreadsheetFile, Workbook} from '@oai/artifact-tool'
const home=path.resolve(process.argv[2]||path.dirname(fileURLToPath(import.meta.url)))
const work=path.resolve(process.argv[3]||path.dirname(fileURLToPath(import.meta.url)))
const output=path.join(work,'outputs','T04-01a2b0eb')
await fs.mkdir(output,{recursive:true})
const filename='T04三方案数据底表.xlsx'
const dest=path.join(output,filename)
const data=JSON.parse(await fs.readFile(path.join(home,'../data.json'),'utf8'))
const {orders,workers,plans}=data
const O=new Map(orders.map(o=>[o.id,o])), W=new Map(workers.map(w=>[w.id,w]))
const S=new Map(orders.map(o=>[o.standard,o]))
const steps=new Map(orders.flatMap(o=>o.steps.map(s=>[o.id+s.id,s])))
const t=x=>(data.start_minute+x)/1440
const priority={P0:'必须实施',P1:'优先实施',P2:'允许延期'}
const sort=(a,b)=>a.localeCompare(b,'en')
assert.equal(O.size,400);assert.equal(W.size,700);assert.equal(S.size,400)
const atom=plans[0].rows
const selected=new Set(atom.map(r=>r.order))
const role=(s,tr)=>s.crew[tr]||0
const all=Object.values
const tasks=orders.flatMap(o=>o.steps.map(s=>[o.standard,o.id,s.id,s.name,s.start,s.end,s.minutes,role(s,'钳工'),role(s,'电工'),role(s,'焊工'),
 s.grades?Object.entries(s.grades).map(([tr,[level,n]])=>tr+' '+n+' 人至少 '+level+' 级').join('，'):'无额外要求']))
const jobs=orders.map(o=>[o.standard,o.id,o.name,o.team,priority[o.priority],selected.has(o.id)?'已排':'未排',o.steps.length,o.requires?.length||0])
const relations=[],parents=[]
for(const o of orders) {
  for (const s of o.steps) for(const z of o.steps) if(s.end===z.start)relations.push([o.standard,o.id,s.id,o.standard,o.id,z.id,'单内工序'])
  for(const p of o.requires||[]) {
    relations.push([O.get(p.order).standard,p.order,'n'+p.node,o.standard,o.id,'n'+p.at,'跨单节点'])
    parents.push([o.id,p.at,p.order,p.node])
  }
}
const exclusion=data.mutex.map(([a,b])=>[O.get(a).standard,a,O.get(a).name,O.get(b).standard,b,O.get(b).name,selected.has(a)&&selected.has(b)?'均已排':'有未排单'])
const history=workers.flatMap(w=>w.history.map(id=>[w.id,w.name,id,S.get(id)?.name||'本清单外']))
const assignments=[],usage=[]
const people=workers.map(w=>[w.id,w.name,w.team,w.main,...['钳工','电工','焊工'].map(tr=>w.trades[tr]||null),t(w.normal[0][0]),t(w.normal[0][1])])
const stages=[]
for (const [i,p] of plans.entries()){
  const active=new Set, distinct=new Set, seen=new Set, clock=Array.from({length:16},()=>({钳工:0,电工:0,焊工:0}))
  let workMinutes=0
  for (const r of [...p.rows].sort((a,b)=>sort(O.get(a.order).standard,O.get(b.order).standard)||sort(a.step,b.step))) {
    const o=O.get(r.order),s=steps.get(r.order+r.step)
    assert.equal(s.minutes,r.finish-r.begin)
    assert.ok(selected.has(r.order)); distinct.add(r.order)
    for(const [trade,ids]of Object.entries(r.crew)) {
      assert.equal(ids.length,s.crew[trade])
      for(const id of ids) {
        const w=W.get(id); assert.ok(trade in w.trades)
        active.add(id); workMinutes+=s.minutes
        for(let j=r.begin;j<r.finish;j+=30){
          assert.ok(!seen.has(id+'_'+j));seen.add(id+'_'+j); clock[j/30][trade]++
        }
        assignments.push([p.label,o.standard,r.order,r.step,s.name,t(r.begin),t(r.finish),s.minutes,id,w.name,trade,trade===w.main?'主岗':'兼岗',w.history.includes(o.standard)?'有':'无'])
      }
    }
  }
  assert.equal(distinct.size,359);assert.equal(active.size,p.n);assert.equal(workMinutes,132300);assert.equal(p.rows.length,1795)
  stages.push(active)
  for(let j=0;j<clock.length;j++){
    const q=clock[j]
    usage.push([p.label,t(30*j),t(30*(j+1)),q.钳工,q.电工,q.焊工,null,null,j===0?'停机交付':j===15?'试车复机':'施工时段'])
  }
}
people.forEach(a=>a.push(...stages.map(s=>s.has(a[0])?'已派工':'未派工')))
assert.equal(assignments.length,7539);assert.equal(parents.length,160);assert.equal(relations.length,2160)
console.log('Source verified',assignments.length,history.length)
const wb=Workbook.create({defaultFont:'Helvetica Neue'})
const index=wb.worksheets.add('计划与方案')
const styles={navy:'#163E52',teal:'#086B68',light:'#DFEEEF',muted:'#536975',ink:'#163448'}
const font=(bold=false,color=styles.ink,size=10)=>({name:'Helvetica Neue',size,color,bold})
const ch=n=>String.fromCharCode(n+64)
const checks=[]
function sheet(name,tab,head,rows,widths,opts={}){
  const sh=wb.worksheets.add(name)
  const n=rows.length+1, end=ch(head.length), ref='A1:'+end+n
  assert.equal(widths.length,head.length)
  assert.ok(rows.every(r=>r.length===head.length))
  sh.getRange(ref).values=[head,...rows]
  sh.tabColor=opts.color||styles.teal
  const f=sh.getRange(ref).format
  f.font=font();f.verticalAlignment='center';f.rowHeight=18
  const table=sh.tables.add(ref,true,tab)
  table.style='TableStyleLight9'
  table.showFilterButton=true
  table.showBandedColumns=false
  for(const [i,width]of widths.entries()) sh.getRange(ch(i+1)+'1').format.columnWidth=width
  const hdr=sh.getRange('A1:'+end+'1')
  hdr.format.fill=styles.navy;hdr.format.font=font(true,'#FFFFFF');hdr.format.rowHeight=29;hdr.format.horizontalAlignment='center'
  for (const letter of opts.time||[]) sh.getRange(letter+'2:'+letter+n).setNumberFormat('hh:mm')
  for (const letter of opts.ints||[]) sh.getRange(letter+'2:'+letter+n).setNumberFormat('#,##0')
  for (const letter of opts.mid||[]) sh.getRange(letter+'2:'+letter+n).format.horizontalAlignment='center'
  sh.freezePanes.freezeRows(1)
  checks.push({name,head,rows,end,tab})
  console.log(name,rows.length)
  return sh
}
const records=sheet('逐人排程','Allocations',['排程方案','标准项目号','委托单号','工序编号','工序名称（模拟）','开工时刻','结束时刻','分钟','人员编号','姓名（模拟）','本次工种','主兼岗','项目履历'],assignments,[17,17,16,15,22,15,15,12,16,18,15,13,15],{time:'FG',ints:'H',mid:'KL M'.replace(' ','')})
const time=sheet('时段需求','HalfHours',['排程方案','时段开始','时段结束','钳工人数','电工人数','焊工人数','施工人数','未施工人数','时段用途'],usage,[17,15,15,15,15,15,16,17,19],{time:'BC',ints:'DEFGH'})
const ss=sheet('标准项目与委托','Orders',['标准项目号','委托单号','项目名称（模拟）','班组（模拟）','优先级','三案选单','工序数','跨单前置数'],jobs,[17,17,32,20,16,16,14,18],{ints:'GH',mid:'EF'})
const reg=sheet('工序标准','WorkSteps',['标准项目号','委托单号','工序编号','工序名称（模拟）','开始节点','结束节点','标准分钟','钳工人数','电工人数','焊工人数','工种等级要求'],tasks,[17,16,15,23,15,15,15,15,15,15,30],{ints:'EFGHIJ'})
const rel=sheet('关系底表','Dependencies',['前置标准项目号','前置委托单','前置端点','后置标准项目号','后置委托单','后置端点','搭接类型'],relations,[21,18,15,21,18,15,17],{color:'#916534',mid:'CFG'})
const crm=sheet('前置搭接','CrossLinks',['本单号','本单开始节点','前置单号','前置结束节点'],parents,[19,22,19,22],{ints:'BD',color:'#916534'})
const mutex=sheet('项目互斥','ExclusivePairs',['甲标准项目号','甲委托单号','甲项目名（模拟）','乙标准项目号','乙委托单号','乙项目名（模拟）','选单情况'],exclusion,[19,18,29,19,18,29,18],{color:'#916534'})
const staff=sheet('人员名册','Staff',['人员编号','姓名（模拟）','班组（模拟）','主工种','钳工等级','电工等级','焊工等级','正常开班','正常收班',...plans.map(p=>p.label)],people,[17,18,20,14,15,15,15,15,15,16,16,16],{ints:'EFG',time:'HI',mid:'DJKL'})
const historyTab=sheet('项目履历','ProjectHistory',['人员编号','姓名（模拟）','标准项目号','项目名称（模拟）'],history,[18,21,19,36])
time.getRange('G2:H49').formulas=usage.map((q,i)=>['=SUM(D'+(i+2)+':F'+(i+2)+')',"='计划与方案'!$B$8-G"+(i+2)])
index.showGridLines=false
index.tabColor=styles.navy
index.getRange('A1:A28').format.columnWidth=2
index.getRange('B2:I28').format.font=font()
index.getRange('A1:I28').format.verticalAlignment='center'
index.getRange('B2:I28').format.rowHeight=22
index.getRange('A2:A28').format.font=font(false,'#C4D4DE')
for(const [i,width]of [20,15,16,16,16,17,17,19].entries())index.getRange(ch(i+2)+'1').format.columnWidth=width
index.getRange('B2').values=[['T04 定修三方案数据底表']]
index.getRange('B2:I2').format.borders={bottom:{style:'thin',color:'#9EC6CB'}}
index.getRange('B2').format.font=font(true,styles.navy,14)
index.getRange('B2').format.rowHeight=27
index.getRange('B3').values=[[index.name]]
index.getRange('B3').format.font=font(false,styles.muted)
index.getRange('B4').format.rowHeight=8
function band(i,s){
 index.getRange('A'+i).values=[['x']]
 const area=index.getRange('B'+i+':I'+i)
 area.format.fill=styles.light;area.format.font=font(true,styles.navy)
 index.getRange('B'+i).values=[[s]]
 index.getRange('B'+(i+1)).format.rowHeight=6
}
function head(i,fields){
 const r=index.getRange('B'+i+':I'+i)
 r.values=[fields];r.format.fill=styles.navy;r.format.font=font(true,'#FFFFFF')
 r.format.horizontalAlignment='center'
}
band(5,'停机计划和投入名册')
head(7,['名册人数','委托单数','停机','复机','交付分钟','试车分钟','净窗分钟','分段分钟'])
index.getRange('D8').values=[[t(0)]]
index.getRange('E8').values=[[t(data.window)]]
index.getRange('F8:G8').values=[[data.delivery,data.restart]]
index.getRange('I8').values=[[data.tick]]
index.getRange('B8:C8').formulas=[["=COUNTA('人员名册'!A2:A701)","=COUNTA('标准项目与委托'!A2:A401)"]]
index.getRange('H8').formulas=[['=ROUND((E8-D8)*1440,0)-F8-G8']]
index.getRange('B8:I8').setNumberFormat('#,##0')
index.getRange('D8:E8').setNumberFormat('hh:mm')
index.getRange('B8:I8').format.horizontalAlignment='right'
band(10,'同一批已排委托单的人力对照')
head(12,['方案','已排单数','已排工序','岗位派次','去重人数','峰值人数','施工人分钟','有履历派次'])
for(let i=0;i<3;i++){
 const row=13+i,col=ch(10+i)
 index.getRange('B'+row).values=[[plans[i].label]]
 index.getRange('C'+row+':I'+row).formulas=[[
   i===0?"=COUNTIF('标准项目与委托'!F2:F401,\"已排\")":"=$C$13",
   i===0?"=SUMIF('标准项目与委托'!F2:F401,\"已排\",'标准项目与委托'!G2:G401)":"=$D$13",
   "=COUNTIF('逐人排程'!$A$2:$A$7540,B"+row+")",
   "=COUNTIF('人员名册'!"+col+"2:"+col+"701,\"已派工\")",
   "=MAX('时段需求'!G"+(2+16*i)+":G"+(17+16*i)+")",
   "=SUMIF('逐人排程'!$A$2:$A$7540,B"+row+",'逐人排程'!$H$2:$H$7540)",
   "=COUNTIFS('逐人排程'!$A$2:$A$7540,B"+row+",'逐人排程'!$M$2:$M$7540,\"有\")"
 ]]
}
index.getRange('C13:I15').format.horizontalAlignment='right'
index.getRange('C13:I15').setNumberFormat('#,##0')
index.getRange('F13:F15').format.fill='#E4F4F0'
index.getRange('F13:F15').format.font=font(true,styles.teal)
band(17,'底表范围与核对方法')
for(const [k,note]of [
 ['数据版本','T04 合成样例。原始排程来自 V8.1，固定时刻和窗口调时来自 V8.2。'],
 ['模拟字段','姓名、班组、项目名称和工序名称仅供辨认。请按原始编号核对，班组不用于推断履历。'],
 ['时间口径','逐人排程每行是一项工序中的一个人岗。时段需求按实际岗位统计，未施工不代表可调出。'],
 ['项目履历','人员参加过同一标准项目即记为有履历，不判断此前负责的工序。没有履历记录不代表未做过。'],
 ['关系端点','s 指具体工序，n 指节点。节点需等待所有到达该节点的工序完成，后续工序才能开始。'],
 ['关系维护','本表为原始关系快照。单内关系按工序展开，跨单关系保留节点。网页中的维护结果请另行导出。'],
 ['人员资格','等级空白表示样例未提供该工种资格。没有个人证书到期日，不能据此判定现场证书有效。'],
 ['现场限制','原样例按共用作业区排程。没有逐单设备、现场转场、交底和实际休息记录。']
].entries()){
 const i=19+k
 index.getRange('B'+i+':C'+i).values=[note]
 index.getRange('B'+i).format.font=font(true,styles.teal)
 index.getRange('C'+i).format.font=font(false,styles.muted)
}
index.getRange('B9').format.rowHeight=9;index.getRange('B16').format.rowHeight=9
wb.recalculate()
const snapshot=await wb.inspect({kind:'table',range:'计划与方案!B12:I15',include:'values,formulas',tableMaxRows:4,tableMaxCols:8,maxChars:700})
console.log(snapshot.ndjson)
for(const [i,n]of [689,622,318].entries()){
 const row=index.getRange('C'+(13+i)+':I'+(13+i)).values[0]
 assert.deepEqual(row,[359,1795,2513,n,[622,622,318][i],132300,[1985,610,564][i]])
}
const res=await SpreadsheetFile.exportXlsx(wb)
await res.save(dest)
console.log('Exported',dest)
const previews=[['计划与方案','A1:I26'],...checks.map(({name,end})=>[name,'A1:'+end+'5'])]
for(const [i,[sheetName,range]]of previews.entries()){
 const file=await wb.render({sheetName,range,scale:i===0?1:0.85,format:'png'})
 await fs.writeFile(path.join(work,'v'+i+'.png'),new Uint8Array(await file.arrayBuffer()))
}
const opened=await SpreadsheetFile.importXlsx(await FileBlob.load(dest))
console.log('Reopened')
assert.equal(opened.worksheets.getItemAt(0).name,index.name)
for (const [i,{name,head,rows,end,tab}] of checks.entries()){
 const sh=opened.worksheets.getItemAt(i+1)
 assert.equal(sh.name,name)
 assert.equal(sh.tables.items[0].name,tab)
 assert.deepEqual(sh.getRange('A1:'+end+'1').values[0],head)
 for (const j of [0,Math.floor(rows.length/2),rows.length-1]) {
  const r=sh.getRange('A'+(j+2)+':'+end+(j+2)).values[0]
  for (const [col,v] of rows[j].entries()){
   if(v===null)continue
   if(typeof v==='number')assert.ok(Math.abs(r[col]-v)<1e-9,name+' number '+r[col]+' '+v)
   else assert.equal(r[col],v)
  }
 }
}
const summary=opened.worksheets.getItemAt(0)
console.log('saved',summary.getRange('C13:I15').values)
const errors=await opened.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:20},maxChars:260})
console.log(errors.ndjson)
for(const [i,n] of [689,622,318].entries()){
 assert.deepEqual(summary.getRange('C'+(13+i)+':I'+(13+i)).values[0],[359,1795,2513,n,[622,622,318][i],132300,[1985,610,564][i]])
}
const original=opened.worksheets.getItem('人员名册')
const saved=original.getRange('J2').values[0][0]
original.getRange('J2').values=[[saved==='已派工'?'未派工':'已派工']]
opened.recalculate()
assert.equal(summary.getRange('F13').values[0][0],689+(saved==='已派工'?-1:1))
original.getRange('J2').values=[[saved]]
opened.recalculate()
assert.equal(summary.getRange('F13').values[0][0],689)
await fs.copyFile(dest,path.join(home,filename))
console.log('PASS 10 tabs verified, restored sensitivity, '+filename)

