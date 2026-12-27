'use strict';
// node qa-data.cjs [offline directory] [snapshot directory]
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib');
const assert=require('node:assert/strict');
const sha = bytes => require('node:crypto').createHash('sha256').update(bytes).digest('hex');
const offline = process.argv[2] || path.resolve(__dirname,'../egine-plan-hybrid/offline');
const home = process.argv[3] || __dirname;
const fixture = path.join(offline,'调度引擎V8.2/班表示例/T04');
function read(file) {
  const bytes=fs.readFileSync(file);
  return JSON.parse(file.endsWith('.gz') ? zlib.gunzipSync(bytes) : bytes);
}
const input = read(path.join(fixture,'原输入.json'));
const release = read(path.join(fixture,'诊断.json.gz'));
const v81 = read(path.join(offline,'调度引擎V8.1/runs/day/T04-v81.json.gz'));
const {fixed,retimed}=release.choices.primary.release;
const original=[v81.primary,fixed.result,retimed.result];
const snap=path.join(home,'data.json');
const D=read(snap);
const sorted = obj => Array.isArray(obj) ? obj.map(sorted) :
    obj && typeof obj==='object' ? Object.fromEntries(Object.keys(obj).sort().map(k=>[k,sorted(obj[k])])) : obj;
const sourceSha=sha(JSON.stringify(sorted(input)));
assert.equal(sourceSha,D.signature);
assert.equal(sourceSha,v81.input);
assert.equal(sourceSha,release.input);
assert.equal(D.plans.length,3);
assert.equal(D.orders.length,400);
assert.equal(D.workers.length,700);
const byId = list=>new Map(list.map(x=>[x.id,x]));
const O=byId(D.orders), W=byId(D.workers);
assert.equal(O.size,400);
assert.equal(W.size,700);
for (const [field,list,total] of [['name',D.orders,400],['standard',D.orders,400],['name',D.workers,700]]) {
  assert.equal(new Set(list.map(x=>x[field])).size,total,field);
}
const {plans,mock,signature,...source}=D;
const clean=structuredClone(source);
for (const a of [...clean.orders,...clean.workers]){
  assert.ok(a.name.trim() && a.team.trim());
  delete a.name;
  delete a.team;
  for (const s of a.steps || []) {
    assert.ok(s.name.trim());
    delete s.name;
  }
}
clean.orders=input.orders.map(o=>byId(clean.orders).get(o.id));
clean.workers=input.workers.map(w=>byId(clean.workers).get(w.id));
assert.deepEqual(clean,input);
assert.equal(D.orders.flatMap(o=>o.steps).length,2000);
assert.deepEqual([D.plan,D.start_minute,D.window,D.delivery,D.restart],['T04',480,480,30,30]);
const trades=['钳工','电工','焊工'];
const report={sourceSha,snapshotSha:sha(fs.readFileSync(snap)),orders:O.size,standards:400,steps:2000,workers:W.size,
  mock,profiles:[],clockOrigin:'08:00',timeUnit:'分钟',scope:'T04 合成班表比对，不代表现场签收'};
const expectedJobs=new Set(), expectedTimes=new Map();
const toMinutes=n=>Math.round(1440*Number(n))-D.start_minute;
const key=x=>JSON.stringify(x);
const fixedTimes=new Map();
for (let i=0;i<3;i++) {
  const p=plans[i],q=original[i],n=[689,622,318][i];
  assert.equal(p.n,n);
  assert.equal(p.rows.length,1795);
  assert.equal(q.people,n);
  assert.equal(q.resume,480);
  assert.equal(q.transfer,0);
  assert.equal(q.overtime,0);
  assert.equal(q.briefings.length,0);
  assert.deepEqual(p.rows,q.rows);
  const selected=[...new Set(p.rows.map(x=>x.order))].sort();
  assert.equal(selected.length,359);
  assert.deepEqual(selected,[...original[0].selected].sort());
  assert.deepEqual(selected,[...q.selected].sort());
  const timeline=new Map(), seen=new Set();
  const slots=Array.from({length:16},()=>new Map());
  let positions=0,minutes=0,experience=0,secondary=0,retimedSteps=0;
  for (const r of p.rows) {
    const stepKey=r.order+'-'+r.step;
    assert.ok(!seen.has(stepKey),stepKey);
    seen.add(stepKey);
    const order=O.get(r.order), s=order.steps.find(x=>x.id===r.step);
    assert.ok(s && r.begin>=30 && r.finish<=450);
    assert.equal(r.finish-r.begin,s.minutes);
    assert.equal(r.begin%30+r.finish%30,0);
    if (i===0) fixedTimes.set(stepKey,r.begin);
    if (fixedTimes.get(stepKey)!==r.begin) retimedSteps++;
    assert.deepEqual(Object.keys(r.crew).sort(),Object.keys(s.crew).sort());
    for (const [tr,crew] of Object.entries(r.crew)) {
      assert.ok(trades.includes(tr));
      assert.equal(crew.length,s.crew[tr]);
      const [level,count]=s.grades?.[tr] || [0,0];
      assert.ok(crew.filter(id=>W.get(id).trades[tr]>=level).length>=count);
      for (const id of crew) {
        const w=W.get(id);
        assert.ok(w?.trades[tr],id);
        if (!timeline.has(id)) timeline.set(id,[]);
        timeline.get(id).push([r.begin,r.finish]);
        const match=w.history.includes(order.standard);
        positions++;
        minutes+=r.finish-r.begin;
        experience+=Number(match);
        secondary+=(tr!==w.main) ? s.minutes : 0;
        expectedJobs.add(key([p.label,order.standard,r.order,r.step,s.name,r.begin,r.finish,s.minutes,id,w.name,tr,
          tr===w.main?'主岗':'兼岗',match?'有':'无']));
        for (let j=r.begin/30;j<r.finish/30;j++){
          assert.ok(!slots[j].has(id),id+' 同一时段重复占用');
          slots[j].set(id,tr);
        }
      }
    }
  }
  assert.equal(retimedSteps,[0,0,1094][i]);
  assert.equal(timeline.size,n);
  assert.equal(positions,2513);
  assert.equal(minutes,132300);
  assert.equal(experience,[1985,610,564][i]);
  assert.equal(secondary,[150,7170,40830][i]);
  assert.equal(seen.size,selected.reduce((t,k)=>t+O.get(k).steps.length,0));
  for (const [w,events] of timeline) {
    events.sort((u,v)=>u[0]-v[0]);
    for (let j=1;j<events.length;j++)assert.ok(events[j-1][1]<=events[j][0],w);
  }
  const demand=slots.map((slot,j)=>{
    const counts=trades.map(t=>[...slot.values()].filter(v=>v===t).length);
    assert.equal(counts.reduce((a,b)=>a+b,0),slot.size);
    expectedTimes.set(key([p.label,j*30]),[(j+1)*30,...counts,slot.size,700-slot.size]);
    return [j*30,(j+1)*30,...counts,slot.size];
  });
  const tradePeaks=trades.map((t,j)=>Math.max(...demand.map(row=>row[j+2])));
  const tradeMinutes=trades.map((t,j)=>demand.reduce((a,row)=>a+30*row[j+2],0));
  const peak=Math.max(...demand.map(row=>row[5]));
  assert.equal(peak,[622,622,318][i]);
  assert.deepEqual(tradePeaks,i===2?[315,73,69]:[410,137,115]);
  assert.deepEqual(tradeMinutes,[90390,23820,18090]);
  assert.equal(demand.reduce((a,row)=>a+30*row[5],0),minutes);
  report.profiles.push({label:p.label,version:p.version,orders:selected.length,steps:seen.size,positions,
    employees:timeline.size,withoutWork:W.size-timeline.size,minutes,peak,experience,secondary,retimedSteps,
    trades,tradePeaks,tradeMinutes,overlapCount:0,sourceRowsEqual:true,demandColumns:['起始相对分钟','结束相对分钟',...trades,'施工总人数'],demand});
}
assert.equal(expectedJobs.size,7539);

// Read local OOXML as ZIP, using the layout generated by 底表/build.mjs.
// This validation is specific to the supplied workbook, not a general Excel importer.
const filename='T04三方案数据底表.xlsx';
const book=fs.readFileSync(path.join(home,'底表',filename));
const eocd=book.lastIndexOf(Buffer.from([80,75,5,6]));
assert.ok(eocd>=0);
const index=new Map();
for (let at=book.readUInt32LE(eocd+16), n=book.readUInt16LE(eocd+10);n>0;n--){
  assert.equal(book.readUInt32LE(at),0x02014b50);
  const len=book.readUInt16LE(at+28);
  index.set(book.toString('utf8',at+46,at+46+len),at);
  at+=46+len+book.readUInt16LE(at+30)+book.readUInt16LE(at+32);
}
function xml(name){
  const off=index.get('xl/'+name+'.xml');
  assert.notEqual(off,undefined,name);
  const local=book.readUInt32LE(off+42);
  const start=local+30+book.readUInt16LE(local+26)+book.readUInt16LE(local+28);
  const bytes=book.subarray(start,start+book.readUInt32LE(off+20));
  const raw=book.readUInt16LE(off+10)===8 ? zlib.inflateRawSync(bytes) : bytes;
  assert.equal(raw.length,book.readUInt32LE(off+24));
  if (zlib.crc32) assert.equal(zlib.crc32(raw),book.readUInt32LE(off+16));
  return raw.toString('utf8');
}
const tabs=[...xml('workbook').matchAll(/<x:sheet name="([^"]+)"/g)].map(m=>m[1]);
assert.equal(tabs.length,10);
assert.deepEqual(tabs.slice(0,3),['计划与方案','逐人排程','时段需求']);
function cells(line){return [...line.matchAll(/<x:v>(.*?)<\/x:v>/g)].map(m=>m[1]);}
const rowCounts={};
for (const [i,tab] of tabs.entries()){
  const sheet=xml('worksheets/sheet'+(i+1));
  const records=[...sheet.matchAll(/<x:row\s[^>]*>(.*?)<\/x:row>/gs)].map(m=>m[1]);
  rowCounts[tab]=records.length;
  if (i===1){
    assert.equal(records.length,7540);
    for (const record of records.slice(1)){
      const row=cells(record);
      row[5]=toMinutes(row[5]);row[6]=toMinutes(row[6]);row[7]=Number(row[7]);
      assert.ok(expectedJobs.delete(key(row)),key(row));
    }
  }
  if (i===2){
    assert.equal(records.length,49);
    for (const record of records.slice(1)){
      const row=cells(record);
      const k=key([row[0],toMinutes(row[1])]);
      assert.deepEqual([toMinutes(row[2]),...row.slice(3,8).map(Number)],expectedTimes.get(k),k);
      expectedTimes.delete(k);
    }
  }
}
assert.equal(expectedJobs.size+expectedTimes.size,0);
report.workbook={filename,sha:sha(book),bytes:book.length,rowsIncludingHeader:rowCounts,
  verifiedAssignments:7539,verifiedIntervals:48};
report.status='PASS';
fs.writeFileSync(path.join(home,'数据核验.json'),JSON.stringify(report,null,2)+'\n');
console.log('PASS 400 单、700 人、3 套同单方案。Excel 逐人岗位 7539 行、时段需求 48 行与原始输入和班表一致。');
console.log(report.profiles.map(p=>[p.label,p.employees,p.steps,p.minutes,p.peak,p.tradePeaks]));
console.log(rowCounts);
