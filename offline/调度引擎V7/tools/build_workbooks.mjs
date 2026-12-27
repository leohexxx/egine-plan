// From the V7 root, use the Codex spreadsheet runtime or a Node environment with @oai/artifact-tool.
import fs from "node:fs/promises";
import path from "node:path";
import { Workbook, SpreadsheetFile, FileBlob } from "@oai/artifact-tool";
import { strict as assert } from "node:assert";

const read = async f => JSON.parse((await fs.readFile(f, "utf8")).replace(/^\uFEFF/, ""));
const single = await read("planner/workbook_schema.json");
const jointFields = await read("planner/dispatch_schema.json");
const joint = Object.fromEntries(Object.entries(jointFields).map(([k,v])=>{
  if (v) return [k,v];
  const [title,note,fields]=single.core[k];
  const rename = s => s.replaceAll("维标工序","联合工序").replaceAll("人员名册","联合人员");
  return [k,[title,rename(note),fields.map(([label,type,desc])=>[label,type,rename(desc)])]];
}));
const jointSample = await read("examples/dispatch.json");
const sample = await read("examples/T01.json");
const out = path.resolve("outputs", process.env.V7_WORKBOOK_RUN || "01a2b0eb-be10-78a1-8be8-f5aa1b562099");
const preview = path.join(out, "checks");
const sampleFile = "T01填写示例.xlsx", blankFile = "定年修数据底表.xlsx";
await fs.mkdir(preview,{recursive:true});
await fs.mkdir("data",{recursive:true});
const controls = new Set(["联合参数","排程参数"]);
const letter = i => String.fromCharCode(66+i);
const face = (color, bold=false, size=10) => ({name:"Helvetica Neue",size,bold,color});
const navy="#143949", teal="#00665F", clay="#80421D", muted="#456074", white="#FFFFFF";
const ink="#153646", paper="#FFFAE9", rule="#C8DBE0";
const first = 8, last = 5007;

function records(d,schema) {
  const rows=Object.fromEntries(Object.keys(schema).map(k=>[k,[]]));
  if(!d)return rows;
  rows.排程参数.push([d.plan,d.tick,d.window,d.delivery,d.restart,d.tolerance,d.weights.secondary,d.weights.unfamiliar]);
  for(const o of d.orders) {
    rows.委托清单.push([o.id,o.standard,o.name,o.priority]);
    for(const s of o.steps) {
      rows.维标工序.push([o.id,s.id,s.name,s.start,s.end,s.minutes,s.kind==="wait"?"无人等待":"施工"]);
      for(const [trade,n] of Object.entries(s.crew))
        rows.工种定员.push([o.id,s.id,trade,n,...(s.grades?.[trade]??[null,null])]);
    }
    for(const r of o.requires??[]) rows.前置搭接.push([o.id,r.at,r.order,r.node]);
  }
  rows.施工互斥=d.mutex;
  for (const p of d.workers){
    rows.人员名册.push([p.id,p.main,p.reserve?"是":"否"]);
    for (const [trade,level] of Object.entries(p.trades)) rows.持证工种.push([p.id,trade,level]);
    if (!p.available.length) rows.可用时段.push([p.id,0,d.window,"不可用"]);
    for (const span of p.available) rows.可用时段.push([p.id,...span,"可用"]);
    for (const std of p.history) rows.个人履历.push([p.id,std]);
  }
  return rows;
}
const yes = b => b===undefined?null:b?"是":"否";
function jointRows(d){
  const rows=Object.fromEntries(Object.keys(joint).map(k=>[k,[]]));
  if(!d) return rows;
  const r=d.rules;
  rows.联合参数.push([d.tick,d.min_segment,r.max_work,r.rest,r.rolling,...r.transfer,r.handover]);
  rows.夜间定义=r.night;
  for(const p of d.plans){
    rows.停机计划.push([p.plan,p.unit,p.plant,p.begin,p.delivery,p.restart,p.window,yes(p.allow_night)]);
    for(const span of p.overtime??[])rows.计划加班.push([p.plan,...span]);
    for(const o of p.orders) {
      rows.联合委托.push([o.id,p.plan,o.standard,o.priority,o.company,o.team,o.equipment,o.briefing]);
      for(const s of o.steps) {
        rows.联合工序.push([o.id,s.id,s.start,s.end,s.minutes,s.kind==="wait"?"无人等待":"施工",yes(s.split),yes(s.change)]);
        for(const [trade,n] of Object.entries(s.crew))
          rows.工种定员.push([o.id,s.id,trade,n,...(s.grades?.[trade]??[null,null])]);
      }
      for(const l of o.requires??[])rows.前置搭接.push([o.id,l.at,l.order,l.node]);
    }
    rows.施工互斥.push(...(p.mutex??[]));
  }
  for(const p of d.workers){
    rows.联合人员.push([p.id,p.company,p.main,yes(p.reserve),p.shift??null]);
    for(const [trade,n] of Object.entries(p.trades))rows.持证工种.push([p.id,trade,n]);
    for(const [k,v] of Object.entries({normal:"正常班",overtime:"允许加班",unavailable:"不可用",available:"可用限制",busy:"已有工作",rest_periods:"有效休息"}))
      for(const span of p[k]??[])rows.人员日历.push([p.id,v,...span,null]);
    for(const [id,spans] of Object.entries(p.shifts??{}))
      for(const span of spans)rows.人员日历.push([p.id,"正常班",...span,id]);
    for(const std of p.history??[])rows.个人履历.push([p.id,std]);
  }
  for(const e of d.events??[]) rows.在先任务.push([e.worker,({work:"施工",briefing:"交底",wait:"待命",busy:"已有工作"})[e.kind],e.begin,e.finish,e.order,e.plant,e.unit,e.equipment,yes(e.allow_night)]);
  return rows;
}
function mark(s,row){
  const x=s.getRange("A"+row);
  x.values=[["x"]];
  x.format.font=face("#A8BCC3",false,8);
}
function base(s,title,widths,nrows) {
  s.showGridLines=false;
  s.printLayout={...s.printLayout,orientation:"landscape",fitToPage:true,fitToWidth:1,fitToHeight:0};
  const area=s.getRangeByIndexes(0,0,nrows,widths.length+1);
  area.format.font=face(ink);
  area.format.rowHeight=21;
  area.format.verticalAlignment="center";
  [2,...widths].forEach((w,i)=>{s.getCell(0,i).format.columnWidth=w});
  s.getRange("A1").format.rowHeight=8;
  s.getRange("A4").format.rowHeight=8;
  s.getRange("B2").values=[[title]];
  const r=s.getRangeByIndexes(1,1,1,widths.length);
  r.format.rowHeight=30;
  r.format.font=face(navy,true,14);
  r.format.borders={bottom:{style:"thin",color:teal}};
  s.getRange("B3").values=[[s.name]];
  s.getRange("B3").format.font=face(muted);
  mark(s,2);
}
function headers(s,row,texts,color=teal){
  const r=s.getRangeByIndexes(row-1,1,1,texts.length);
  r.values=[texts];
  r.format.font=face(white,true);
  r.format.fill=color;
  r.format.rowHeight=25;
  r.format.horizontalAlignment="center";
  mark(s,row);
}
function textLine(s,row,text,color=muted){
  const r=s.getRange("B"+row);
  r.values=[[text]];
  r.format.font=face(color);
  r.format.rowHeight=22;
}
function sheetTable(s,cols,n,name){
  const t=s.tables.add(s.getRangeByIndexes(6,1,n+1,cols),true,name);
  t.style="TableStyleLight1";
  t.showFilterButton=true;
}
function input(s,rows,idx,example,schema,collect,unified){
  const [title,note,cols]=schema[s.name], extra=s.name in collect;
  const color=extra?clay:teal;
  const n=controls.has(s.name)?1:Math.max(16,rows.length);
  let widths=cols.map(([label,type],i)=>i===0?30:Math.max(18,label.length*2.3+6,
    type==="日期时间"?25:type==="文字"?26:19));
  if(cols.length===2)widths=[32,34];
  if(cols.length===3)widths=[32,28,28];
  if(cols.length===4)widths=[32,26,30,24];
  base(s,title,widths,n+7);
  textLine(s,5,extra?"只采集   有记录时暂停导入，另存现场资料。":example?unified?"联合调度   模拟数据来自 examples/dispatch.json。":"可导入   T01 模拟数据，来源为 examples/T01.json。":"可导入   从第 8 行填写，编号请用文本。",color);
  textLine(s,6,note);
  const r=s.getRangeByIndexes(7,1,n,cols.length);
  if(rows.length)s.getRangeByIndexes(7,1,rows.length,cols.length).values=rows;
  const labels=cols.map(c=>c[0]);
  s.getRangeByIndexes(6,1,1,cols.length).values=[labels];
  sheetTable(s,cols.length,n,"V7Records"+(idx+1));
  headers(s,7,labels,color);
  r.format.font=face("#133F70");
  r.format.fill=extra?"#FFF4E8":paper;
  r.format.borders={insideHorizontal:{style:"thin",color:"#E9E4D5"}};
  cols.forEach(([label,type],i)=>{
    const col=letter(i);
    const range=col+first+":"+col+(controls.has(s.name)?8:last);
    const body=s.getRangeByIndexes(7,i+1,n,1);
    if(type.includes("|")) {
      s.dataValidations.add({range,rule:{type:"list",values:type.split("|")}});
      body.format.horizontalAlignment="center";
    } else if(type.includes("整数")||type==="权重"){
      body.setNumberFormat("0");
      body.format.horizontalAlignment="right";
      s.dataValidations.add({range,rule:{type:"whole",operator:"between",
        formula1:type==="正整数"?1:type==="整数"?-2147483647:0,
        formula2:type==="权重"?10000:label==="连续上限（分）"?1439:2147483647}});
    } else if(type.startsWith("日期")){
      body.setNumberFormat(type==="日期"?"yyyy-mm-dd":"yyyy-mm-dd hh:mm");
    } else {
      body.setNumberFormat("@");
      if (i > 0 && type === "编号") body.format.horizontalAlignment="center";
    }
  });
  if(!controls.has(s.name))s.freezePanes.freezeRows(7);
}
function jointOverview(s,example){
  base(s,example?"多机组联合调度示例":"多机组联合调度底表",[31,14,18,71],25);
  s.tabColor=teal;
  textLine(s,5,example?"模拟数据   在同一批人员与停机计划上，分别检查各单位自平衡和公司统筹结果。":"各计划共用同一批人员。先填联合参数、夜间定义和停机计划，再关联委托单与人员日历。",navy);
  textLine(s,6,"所有时间均从同一基准日零点算起。例如当天 8 时记 480，次日 8 时记 1920。按各表第 8 至 5007 行的 B 列计数。");
  headers(s,7,["可导入表","记录数","填写要求","本次核对内容"]);
  const tips=[
    ["仅一行","核实连续上限、有效休息、滚动上限以及三档转场分钟数。"],
    ["必填","跨午夜的夜间拆为两段，按每天重复。"],
    ["必填","计划号唯一，窗内交付、检修、试车各计一次。"],
    ["按需","可进一步限制个人加班窗口。"],
    ["必填","单号全局唯一，同计划同班组可集中交底。"],
    ["必填","交底已单列，工序不重复填。中断和换人分别控制。"],
    ["施工必填","每道施工工序逐工种维护定员和特殊技能要求。"],
    ["按需","仅填写同计划的跨单依赖，多个前置须全部完成。"],
    ["按需","仅填写同计划内互相干涉的委托单。"],
    ["必填","单位所属关系决定默认支援范围，专门保驾不参与常规派工。"],
    ["按资格","一个工种一行，只包含在本次作业期间有效的资格。"],
    ["必填","每人须有正常班或班次模板，其他占用、休息与加班分行填。"],
    ["按履历","以人员号和标准项目号匹配。"],
    ["按需","用于补充已发生或已排工作的工时和位置，避免重复登记。"]
  ];
  Object.keys(joint).forEach((name,i)=>{
    const j=i+8;
    const r=s.getRange("B"+j+":E"+j);
    r.values=[[name,null,...tips[i]]];
    if(i%2===0)r.format.fill="#EEF6F6";
    s.getRange("B"+j).format.font=face(navy,true);
    s.getRange("C"+j).formulas=[["=COUNTA('"+name+"'!$B$8:$B$"+last+")"]];
    s.getRange("C"+j).setNumberFormat("#,##0");
    s.getRange("D"+j).format.horizontalAlignment="center";
  });
  textLine(s,23,"记录数只供核对。结果为未判定时，不可认定排不出。借人、调整工期或延期由管理人员确认。",clay);
  textLine(s,24,"工作表名称、字段和单位见「字段字典」。更新方式见「START.HERE」。");
}
function overview(s,example){
  const {core,collect}=single, schema={...core,...collect};
  base(s,example?"T01 短班示例":"定年修数据底表",[30,15,18,68],31);
  s.tabColor=teal;
  textLine(s,5,example?"T01 是单机组短班模拟数据。请用空白底表录入现场计划。":"单机组短班试排   每个计划另存一份。先填排程参数，再填委托和人员资料。",navy);
  textLine(s,6,"从各表第 8 行录入。下表按 B 列非空记录计数，最多显示 5000 行。记录数不能代替排程校验。");
  headers(s,7,["可导入表","记录数","填写要求","本次核对内容"]);
  const req=["仅一行","必填","必填","施工必填","按需","按需","必填","按资格","按可用性","按履历"];
  const hints=["交付和试车仅补充维标未包含的分钟数。","核对单号、标准项目号和点检员选择的优先级。","同一单内按开始与结束节点连接工序。","定员按工种分行，达标人数已含在总人数内。","确认每个跨单前置的来源节点和受影响的开始节点。","只填写确实存在施工干涉的委托单对。","每人一个脱敏编号，专门保驾不参与常规排程。","核对有效工种及技能等级，主工种也要登记。","无记录时默认全窗可用，扣除已知不可用区间。","登记人员实际参与过的标准项目。"];
  const section=(group,row,extra)=>{
    Object.keys(group).forEach((name,i)=>{
      const j=row+i;
      const r=s.getRange("B"+j+":E"+j);
      r.values=[[name,null,extra?"单独留档":req[i],extra?schema[name][0]:hints[i]]];
      if(i%2===0)r.format.fill=extra?"#FCF4EA":"#EEF6F6";
      s.getRange("B"+j).format.font=face(extra?clay:navy,true);
      const n=s.getRange("C"+j);
      n.formulas=[["=COUNTA('"+name+"'!$B$8:$B$"+last+")"]];
      n.setNumberFormat("#,##0");
      n.format.font=face(extra?clay:teal,true);
      s.getRange("D"+j).format.horizontalAlignment="center";
    });
  };
  section(core,8,false);
  textLine(s,18,"只采集页填入任何数据都会阻止短班导入。请保留完整原件，确认适用范围后另建短班副本。",clay);
  headers(s,19,["只采集表","记录数","填写要求","后续业务用途"],clay);
  section(collect,20,true);
  s.getRange("C20:C28").conditionalFormats.add("cellIs",{operator:"greaterThan",formula:0,format:{fill:"#FFD8CD",font:{color:"#812410",bold:true}}});
  textLine(s,30,"字段含义见「字段字典」。换计划、更新人员和复核结果的步骤见「START.HERE」。");
}
function glossary(s,schema,collect,unified){
  const rows=[];
  Object.entries(schema).forEach(([name,[,,cols]])=>cols.forEach(([field,type,meaning],i)=>{
    rows.push([name,letter(i),field,type.replaceAll("|","、"),name in collect?"只采集":meaning.startsWith("选填")?"选填":"有记录必填",meaning]);
  }));
  base(s,"字段与填写规则",[29,10,23,34,19,56],rows.length+7);
  textLine(s,5,"只在有记录时填写对应行。带前导零的编号请按文本填写，避免转换成数字。");
  textLine(s,6,unified?"分表示分钟。除每日夜间定义外，时刻均以同一基准日零点为起点。区间含起点，不含终点。":"分表示分钟。日期时间按现场当地时间填写，停机前准备工作不占停机窗口。");
  const labels=["工作表","列","字段","类型或可选值","填写要求","含义与关联"];
  s.getRange("B7:G7").values=[labels];
  sheetTable(s,6,rows.length,"FieldDefinitions");
  headers(s,7,labels);
  s.getRangeByIndexes(7,1,rows.length,6).values=rows;
  rows.forEach((v,i)=>{
    const r=s.getRangeByIndexes(i+7,1,1,6);
    if(i%2===0)r.format.fill="#F1F7F6";
    r.format.wrapText=true;
    r.format.rowHeight=Math.max(23,Math.ceil(v[3].length/14)*18,Math.ceil(v[5].length/24)*18);
  });
  s.freezePanes.freezeRows(7);
}
function guide(s,unified){
  base(s,"Start here | For your agent (and you)",[49,55,48],14);
  textLine(s,5,"更新计划时，先另存副本。请在工作表内粘贴值，保留中文表头和工作表名。",teal);
  headers(s,6,["更新来源与位置","影响","复核方法"]);
  const rows=unified?[
    ["工时制度 → 联合参数、夜间定义","控制工作上限、休息、夜间和转场。","夜间按每日零点起算，跨午夜拆成两行。"],
    ["最新计划 → 停机计划、计划加班","每个机组独立停机窗口，共享一个基准日。","核对停机起点、总长、交付与试车。"],
    ["委托单 → 联合委托","确定派工单位、班组、设备与交底时间。","核对交底是否在维标列出，避免重复。"],
    ["维修作业标准 → 联合工序、工种定员","控制持续时间、人数、分段、换人和等级。","确认无人等待不占人。"],
    ["现场条件 → 前置搭接、施工互斥","只有同一计划内的委托单可以建立关联。","核对所有前置，检查重复和循环。"],
    ["人员资质 → 联合人员、持证工种、个人履历","用于判断资格、归属和熟悉程度。","人员号全局唯一，不录入真实联系方式。"],
    ["可用时间 → 人员日历、在先任务","按全局分钟登记班次、加班、休息和已排工作。","同一段工作不能同时出现在两个表里。"],
    ["保存副本 → 对比单位与公司测算结果","检查覆盖、转场、借调、交底及复机时间。","未判定不等于无解，管理人员确认后再实施。"]
  ]:[
    ["停机计划 → 排程参数 B8:I8","确定总停机窗口和综合方案的容差。","复机不超过窗口，交付和试车均只计一次。"],
    ["实际委托单 → 委托清单 B8:E5007","按 P0、P1、P2 逐级比较。","委托单和引用的标准项目逐一对应。"],
    ["维修作业标准 → 维标工序与工种定员","决定先后、并行、施工时间和岗位。","核对节点和人数，无人等待不列定员。"],
    ["现场条件 → 前置搭接与施工互斥","多个前置须全部完成，互斥双方不能同时施工。","检查漏开前置、循环和反向重复。"],
    ["可用人员 → 名册、持证工种与可用时段","按人员号汇总资格，扣除重叠的占用时段。","未填时段按全窗可用，须核实已知占用和休息。"],
    ["历史记录 → 个人履历","影响匹配评分，不能据此推算工时。","按人和标准项目去重。"],
    ["只采集页 → 另存归档","短班入口不使用这些扩展数据。","核实这些条件不影响本次试排后再用副本。"],
    ["保存副本 → 运行底表说明中的预检","输出异常单、受阻单和必做缺项。","核对总览行数与源数据，异常先处理再试排。"]
  ];
  const r=s.getRange("B7:D14");
  r.values=rows;
  r.format.wrapText=true;
  r.format.rowHeight=37;
  for(let j=7;j<=14;j+=2)s.getRange("B"+j+":D"+j).format.fill="#EEF6F6";
}

async function generate(d,file,unified=false) {
  const collect=unified?{}:single.collect;
  const core=unified?joint:single.core;
  const schema={...core,...collect};
  const names=["填报总览",...Object.keys(schema),"字段字典","START.HERE"];
  const rows=unified?jointRows(d):records(d,schema);
  const wb=Workbook.create({defaultFont:"Helvetica Neue"});
  const sheets=Object.fromEntries(names.map(name=>[name,wb.worksheets.add(name)]));
  Object.keys(schema).forEach((name,i)=>input(sheets[name],rows[name],i,!!d,schema,collect,unified));
  (unified?jointOverview:overview)(sheets.填报总览,!!d);
  glossary(sheets.字段字典,schema,collect,unified);
  guide(sheets["START.HERE"],unified);
  wb.recalculate();
  const saved=path.join(out,file);
  await (await SpreadsheetFile.exportXlsx(wb)).save(saved);
  const reopened=await SpreadsheetFile.importXlsx(await FileBlob.load(saved));
  const inspected=await reopened.inspect({kind:"region",sheetId:"填报总览",range:"B7:E17",maxChars:1500});
  const errors=await reopened.inspect({kind:"match",searchTerm:"#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",options:{useRegex:true,maxResults:300}});
  const tag=(unified?"joint-":"")+(d?"example":"template");
  console.log(file,errors.ndjson);
  await fs.writeFile(path.join(preview,tag+".txt"),inspected.ndjson+"\n"+errors.ndjson);
  const tab=name=>reopened.worksheets.getItem(name);
  for (const [i,name] of Object.keys(schema).entries()) {
    const j=(name in core?8:20-Object.keys(core).length)+i;
    assert.equal(tab("填报总览").getRange("C"+j).values[0][0],rows[name].length,name);
  }
  for(const name of names) {
    const area=name==="填报总览"?(unified?"A1:E24":"A1:E30"):name==="字段字典"?"A1:G19":name==="START.HERE"?"A1:D14":"A1:"+letter(schema[name][2].length-1)+(controls.has(name)?8:d?Math.max(12,rows[name].length+7):10);
    const blob=await reopened.render({sheetName:name,range:area,format:"png",scale:name==="填报总览"?0.88:0.72});
    await fs.writeFile(path.join(preview,tag+"-"+name+".png"),new Uint8Array(await blob.arrayBuffer()));
  }
  // Mutate only the verification copy. The saved files stay unchanged.
  const orderTab=unified?"联合委托":"委托清单";
  tab(orderTab).getRange("B22").values=[["测算校核"]];
  if(!unified)tab("人员组织").getRange("B9").values=[["测试"]];
  reopened.recalculate();
  assert.equal(tab("填报总览").getRange(unified?"C12":"C9").values[0][0],rows[orderTab].length+1);
  if(!unified)assert.equal(tab("填报总览").getRange("C22").values[0][0],1);
  await fs.copyFile(saved,path.join("data",file));
}
await generate(sample,sampleFile);
await generate(null,blankFile);
await generate(jointSample,"联合调度填写示例.xlsx",true);
await generate(null,"联合调度数据底表.xlsx",true);
