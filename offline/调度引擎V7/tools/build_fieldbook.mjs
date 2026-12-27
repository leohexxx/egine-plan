// From the V7 root, use the Codex spreadsheet runtime or a Node environment with @oai/artifact-tool.
import fs from "node:fs/promises";
import path from "node:path";
import { Workbook, SpreadsheetFile, FileBlob } from "@oai/artifact-tool";
import { strict as assert } from "node:assert";

const read = async f => JSON.parse((await fs.readFile(f, "utf8")).replace(/^\uFEFF/, ""));
import {execFileSync} from "node:child_process";
const raw = JSON.parse(execFileSync(process.env.PYTHON || "python",
  ["-B","-X","utf8","-m","planner.fieldbook","--schema"],{encoding:"utf8",timeout:20000}));
const notes={
  回放范围:["仅一行","先选公司名单或已扣除外部占用的机组净名单。"],
  停机计划:["仅一行","核实实际停机窗口、另计交付与试车时间、夜间许可。"],
  工时规则:["仅一行","提交现场确认的连续、休息、滚动上限与转场参数。"],
  夜间定义:["必填","按每天零点划分，跨午夜分两段。"],
  本次委托:["必填","每张委托指向一个标准项目，派工班组与设备按实际填报。"],
  标准版本:["必填","核实机组、设备、生效日及失效日，逐版本登记。"],
  版本工序:["必填","按维标记录起止节点和持续分钟数，区分施工与无人等待。"],
  版本定员:["按工序","每道施工工序所需的工种、人数和特殊等级。"],
  标准搭接:["按需","对应前置标准项目号，填结束节点或末节点。"],
  搭接确认:["按需","只使用有权确认者的实际意见，修订申请不会自动解除。"],
  人员档案:["必填","以脱敏编号关联班组、主工种与专门保驾属性。"],
  工种等级:["按资格","没有合格工种记录时，不能从主工种推定资格。"],
  资格时段:["按资格","核实个人工种与证件的有效区间，以停机为零点。"],
  个人时间:["按需","在先工作、班次、休息时段相对停机填写，可为负。"],
  外部占用:["仅公司","逐项确认是否计工时。计时任务缺地点要另核转场。"],
  历史委托:["按履历","将历史委托单关联到原计划与标准项目。"],
  扫码记录:["按履历","按人员号或扫码关联码比对，只统计参与记录。"],
  抢修查询:["至多一行","与本次试排分开查询。时间按计划日零点算起。"],
  抢修定员:["随查询","每个工种填写需求人数，另列最低等级和达标人数。"],
  抢修证件:["按资格","额外要求的专项证件逐条填报。"],
  待核事项:["仅归档","此页有记录时暂停导入，现场确认后另存测算副本。"]
};
const historical = process.argv.includes("--history");
if (historical) {
  raw.历史班组=["按人员号逐段填写，生效日计入，截止日不计入。历史扫码日期需有唯一归属。",[
    ["人员号","编号","对应人员档案中的脱敏编号"],["所属班组","编号","该时段正式归属，临时借调不改归属"],
    ["生效日期","日期","含当日"],["截止日期","日期","不含当日，下一段可从此日生效"]]];
  notes.历史班组=["按履历","同人各段日期不能重叠。人次归首次开工班组，人天归当日班组。"];
}
assert.deepEqual(Object.keys(raw), Object.keys(notes));
const schema=Object.fromEntries(Object.entries(raw).map(([k,[note,fields]],i)=>
  [k,[String(i+1).padStart(2,"0")+"   "+k,note,fields]]));
const sample = await read("examples/source.json");
const collect={待核事项:true};
const out = path.resolve("outputs", process.env.V7_WORKBOOK_RUN || "01a2b0eb-be10-78a1-8be8-f5aa1b562099");
const preview = path.join(out, "checks");
const suffix = historical ? "含历史班组.xlsx" : ".xlsx";
const sampleFile = "现场回放填写示例"+suffix, blankFile = "现场回放采集表"+suffix;
await fs.mkdir(preview,{recursive:true});
await fs.mkdir("data",{recursive:true});
const controls = new Set(["回放范围","停机计划","工时规则","抢修查询"]);
const letter = i => String.fromCharCode(66+i);
const face = (color, bold=false, size=10) => ({name:"Helvetica Neue",size,bold,color});
const navy="#143949", teal="#00665F", clay="#80421D", muted="#456074", white="#FFFFFF";
const ink="#153646", paper="#FFFAE9", rule="#C8DBE0";
const first = 8, last = 5007;

const yn = x=>x==null?null:x?"是":"否";
const day = x=>x?new Date(x+"T00:00:00Z"):null;
const link = l=>[l.at,l.standard,l.node==="final"?"末节点":l.node];
function records(d){
  const t=Object.fromEntries(Object.keys(raw).map(k=>[k,[]]));
  if(!d)return t;
  if(historical) t.历史班组=[["W2","乙",day("2026-01-01"),day("2026-05-10")],
                           ["W2","甲",day("2026-05-10"),day("2027-01-01")]];
  const p=d.plan,r=p.rules;
  t.回放范围.push([day(d.as_of),d.scope==="company"?"公司":"机组净名单",d.description??null]);
  t.停机计划.push([p.plan,day(p.date),p.unit,p.plant,p.start_minute,p.tick,p.window,p.delivery,p.restart,yn(p.allow_night)]);
  t.工时规则.push([r.max_work,r.rest,r.rolling,...r.transfer,r.handover??null]);
  t.夜间定义=r.night;
  for (const o of p.orders)
    t.本次委托.push([o.id,o.standard,o.version??null,o.equipment,o.priority,o.team,day(o.standard_as_of)]);
  for (const v of d.catalog){
    const k=[v.id,v.version];
    t.标准版本.push([...k,v.unit,v.equipment,day(v.valid_from),day(v.valid_until)]);
    for(const s of v.steps){
      t.版本工序.push([...k,s.id,s.start,s.end,s.minutes,s.kind==="wait"?"无人等待":"施工"]);
      for(const [role,n] of Object.entries(s.crew))
        t.版本定员.push([...k,s.id,role,n,...(s.grades?.[role]??[null,null])]);
    }
    for(const a of v.requires??[]) t.标准搭接.push([...k,...link(a)]);
  }
  for(const x of d.decisions)t.搭接确认.push([x.plan,x.target,x.standard,x.version,...link(x.link),
    {keep:"保留",exclude_once:"本次解除",request_revision:"申请修订"}[x.action],x.confirmed_by,x.reason]);
  for(const w of p.workers){
    t.人员档案.push([w.id,w.team,w.main,w.phone??null,yn(w.reserve)]);
    for(const [trade,grade] of Object.entries(w.trades)) t.工种等级.push([w.id,trade,grade]);
    for(const [key,label] of Object.entries({validity:"工种",certificates:"证件"}))
      for(const [id,spans] of Object.entries(w[key]??{})) for(const span of spans)t.资格时段.push([w.id,label,id,...span]);
    for(const [key,label] of Object.entries({available:"可用",busy:"已有工作",unavailable:"不可用",normal:"正常班",overtime:"许可加班",rest_periods:"有效休息"}))
      for(const span of w[key]??[]) t.个人时间.push([w.id,label,...span]);
  }
  for(const x of d.occupancies)t.外部占用.push([x.worker,x.begin,x.finish,x.kind,yn(x.counts_as_work),x.plant??null,x.unit??null,x.equipment??null]);
  for(const h of d.scan_orders)t.历史委托.push([h.id,h.plan,h.standard]);
  for(const s of d.scans)t.扫码记录.push([s.order,day(s.date),
    {start:"开工",day_end:"当日完工",project_end:"项目完工"}[s.event],s.worker??null,s.phone??null]);
  if(d.rescue){
    assert.deepEqual(d.rescue.events,[]);
    const q=d.rescue.request;
    t.抢修查询.push([d.rescue.now,q.begin,q.minutes??null,q.standard,q.plant,q.unit,q.equipment]);
    for(const [trade,n] of Object.entries(q.crew))t.抢修定员.push([trade,n,...(q.grades?.[trade]??[null,null])]);
    for(const [trade,certs] of Object.entries(q.certificates??{}))for(const c of certs)t.抢修证件.push([trade,c]);
  }
  return t;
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
function input(s,rows,idx,example){
  const [title,note,cols]=schema[s.name], extra=s.name in collect;
  const color=extra?clay:teal;
  const n=controls.has(s.name)?1:Math.max(16,rows.length);
  let widths=cols.map(([label,type],i)=>i===0?30:Math.max(18,label.length*2.3+6,
    type.startsWith("文本")?26:19));
  if(cols.length===2)widths=[38,40];
  if(cols.length===3)widths=[32,32,40];
  if(cols.length===4)widths=[32,26,30,24];
  if(s.name==="回放范围")widths[2]=83;
  if(s.name==="搭接确认")widths[9]=46;
  base(s,title,widths,n+7);
  textLine(s,5,extra?"仅归档   有记录时暂停导入。":example?"合成示例   取自 examples/source.json。":"填写区   从第 8 行填值，编号请用文本。",color);
  textLine(s,6,note);
  if(s.name==="历史班组" && example)
    textLine(s,5,"合成示例　W2 于 5 月 10 日转入甲组。5 月 9 日计入乙组，5 月 10 日计入甲组。",teal);
  const r=s.getRangeByIndexes(7,1,n,cols.length);
  if(rows.length)s.getRangeByIndexes(7,1,rows.length,cols.length).values=rows;
  const labels=cols.map(c=>c[0]);
  s.getRangeByIndexes(6,1,1,cols.length).values=[labels];
  sheetTable(s,cols.length,n,"V7Records"+(idx+1));
  headers(s,7,labels,color);
  r.format.font=face("#133F70");
  r.format.fill=extra?"#FFF4E8":paper;
  r.format.borders={insideHorizontal:{style:"thin",color:"#E9E4D5"}};
  if(s.name==="回放范围"){
    r.format.rowHeight=40;
    r.format.wrapText=true;
  }
  cols.forEach(([label,shape],i)=>{
    const type=shape.replace("?","");
    const col=letter(i);
    const range=col+first+":"+col+(controls.has(s.name)?8:last);
    const body=s.getRangeByIndexes(7,i+1,n,1);
    if(type.includes("|")) {
      s.dataValidations.add({range,rule:{type:"list",values:type.split("|")}});
      body.format.horizontalAlignment="center";
    } else if(type.includes("整数")){
      body.setNumberFormat("0");
      body.format.horizontalAlignment="right";
      s.dataValidations.add({range,rule:{type:"whole",operator:"between",
        formula1:type==="正整数"?1:type==="整数"?-2147483647:0,
        formula2:label==="连续上限（分）"?1439:2147483647}});
    } else if(type.startsWith("日期")){
      body.setNumberFormat("yyyy-mm-dd");
      body.format.horizontalAlignment="center";
    } else {
      body.setNumberFormat("@");
      if (i > 0 && type === "编号") body.format.horizontalAlignment="center";
    }
  });
  if(!controls.has(s.name))s.freezePanes.freezeRows(7);
}
function overview(s,example){
  base(s,example?"现场回放填写示例":"现场回放采集表",[30,13,18,76],31);
  s.tabColor=teal;
  textLine(s,5,example?"合成数据   取自 examples/source.json。示例中的工时制度和转场参数仅用于测试。":"每份表对应一次停机计划。请先另存，按第 8 行起的黄色区域填写脱敏数据。",navy);
  textLine(s,6,"行数按各页 B 列第 8 至 5007 行统计。先核对必填项，字段解释见「字段字典」。");
  headers(s,7,["数据页","记录数","填写要求","管理人员核对内容"]);
  Object.entries(notes).forEach(([name,[need,note]],i)=>{
    const j=i+8;
    const r=s.getRange("B"+j+":E"+j);
    r.values=[[name,null,need,note]];
    if(i%2===0)r.format.fill="#EEF6F6";
    s.getRange("B"+j).format.font=face(name==="待核事项"?clay:navy,true);
    s.getRange("C"+j).formulas=[["=COUNTA('"+name+"'!$B$8:$B$"+last+")"]];
    s.getRange("C"+j).setNumberFormat("#,##0");
    s.getRange("D"+j).format.horizontalAlignment="center";
  });
  textLine(s,30,"个人时间、资格时段和外部占用均以停机为零点。抢修查询按计划日零点起算，夜间定义按每天零点起算。",navy);
  textLine(s,31,"总览只核对记录数。另运行现场回放预检，查看版本、缺项、转场地点和人工确认提示。",clay);
  s.freezePanes.freezeRows(7);
}
function glossary(s){
  const rows=[];
  Object.entries(schema).forEach(([name,[,,cols]])=>cols.forEach(([field,type,meaning],i)=>{
    rows.push([name,letter(i),field,type.replace("?","").replaceAll("|","、"),name in collect?"仅归档":type.endsWith("?")?"可空":"行内必填",meaning]);
  }));
  base(s,"字段与填写规则",[29,10,23,34,19,56],rows.length+7);
  textLine(s,5,"只在有记录时填写对应行。带前导零的编号请按文本填写，避免转换成数字。");
  textLine(s,6,"时间区间含起点，不含终点。个人时间、资格时段和外部占用相对停机填写。日期按当地日历。");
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
function guide(s){
  base(s,"Start here | For your agent (and you)",[51,54,47],14);
  textLine(s,5,"另存工作副本，保留中文列名、字段顺序与页签名。多行数据从 B8 开始，最多填到第 5007 行。",teal);
  headers(s,6,["更新位置","用途","确认事项"]);
  const rows=[
    ["回放范围 B8:D8、停机计划 B8:K8","选定数据截止日、名单口径和本次停机窗口。","核实交付、试车未重复计算。"],
    ["工时规则 B8:H8、夜间定义 B:C","确定工作、休息和转场参数。","未给夜间许可时先与现场核实。"],
    ["本次委托 B:H、标准版本 B:G","按标准项目号、版本和基准日绑定。","每个委托核对设备与机组。"],
    ["版本工序 B:H、版本定员 B:H","计算工序顺序、时长和工种定员。","无人等待不填人工，等级要求成对填。"],
    ["标准搭接 B:F、搭接确认 B:K","保留、仅本次解除或提出修订申请。","确认仅限当前版本和计划。"],
    ["人员档案、工种等级、资格时段、个人时间、外部占用","汇总个人资质和可用时间，计算已工作分钟。","同一工作请勿重复登记。计时占用须核地点。"],
    ["历史委托 B:D、扫码记录 B:F、抢修查询与定员、证件","统计履历，可附带一条抢修推荐查询。","人员代码须脱敏，扫码不推断工序或工时。"],
    ["待核事项 B:E、另存文件后运行现场回放预检","待核事项单独归档，确认未接入的约束。","检查预检错误和待确认清单，管理人员决策。"]
  ];
  if(historical) rows.push(["历史班组 B:E","核对人员调组日期与扫码日。","缺少历史归属时先核实，不能用借调代替调组。"]);
  const r=s.getRange(historical?"B7:D15":"B7:D14");
  r.values=rows;
  r.format.wrapText=true;
  r.format.rowHeight=37;
  for(let j=7;j<=14;j+=2)s.getRange("B"+j+":D"+j).format.fill="#EEF6F6";
}

async function generate(d,file) {
  console.log("生成",file);
  const names=["回放总览",...Object.keys(schema),"字段字典","START.HERE"];
  const rows=records(d);
  const wb=Workbook.create({defaultFont:"Helvetica Neue"});
  const sheets=Object.fromEntries(names.map(name=>[name,wb.worksheets.add(name)]));
  Object.keys(schema).forEach((name,i)=>input(sheets[name],rows[name],i,!!d));
  overview(sheets.回放总览,!!d);
  glossary(sheets.字段字典);
  guide(sheets["START.HERE"]);
  wb.recalculate();
  console.log("导出",file);
  const saved=path.join(out,file);
  await (await SpreadsheetFile.exportXlsx(wb)).save(saved);
  const reopened=await SpreadsheetFile.importXlsx(await FileBlob.load(saved));
  const inspected=await reopened.inspect({kind:"region",sheetId:"回放总览",range:"B7:E29",maxChars:1500});
  const errors=await reopened.inspect({kind:"match",searchTerm:"#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",options:{useRegex:true,maxResults:300}});
  const tag="field-"+(d?"example":"template");
  console.log(file,errors.ndjson);
  await fs.writeFile(path.join(preview,tag+".txt"),inspected.ndjson+"\n"+errors.ndjson);
  const tab=name=>reopened.worksheets.getItem(name);
  for (const [i,name] of Object.keys(schema).entries()) {
    const j=8+i;
    assert.equal(tab("回放总览").getRange("C"+j).values[0][0],rows[name].length,name);
  }
  for(const name of names) {
    const area=name==="回放总览"?"A1:E31":name==="字段字典"?"A1:G19":name==="START.HERE"?"A1:D14":"A1:"+letter(schema[name][2].length-1)+(controls.has(name)?8:d?Math.max(12,rows[name].length+7):10);
    const blob=await reopened.render({sheetName:name,range:historical&&name==="START.HERE"?"A1:D15":area,format:"png",scale:name==="回放总览"?0.88:0.72});
    await fs.writeFile(path.join(preview,tag+"-"+name+".png"),new Uint8Array(await blob.arrayBuffer()));
  }
  // Mutate only the verification copy. The saved files stay unchanged.
  tab("本次委托").getRange("B22").values=[["预检测试"]];
  reopened.recalculate();
  assert.equal(tab("回放总览").getRange("C12").values[0][0],rows.本次委托.length+1);
  if (!historical || process.argv.includes("--install")) await fs.copyFile(saved,path.join("data",file),fs.constants.COPYFILE_EXCL);
}
await generate(sample,sampleFile);
await generate(null,blankFile);
