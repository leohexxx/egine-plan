// Run after server.py. Playwright uses an isolated Chrome context.
const pw=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const browser=await pw.chromium.launch({channel:'chrome',headless:true});
 const p=await browser.newPage({viewport:{width:1440,height:940},acceptDownloads:true});
 p.setDefaultTimeout(5800);
 const errors=[];
 p.on('pageerror',err=>{errors.push(err.message);console.error('page error',err.message)});
 const ev=fn=>p.evaluate(fn),ck=s=>p.locator(s).first().click(),act=k=>ck('[data-do="'+k+'"]');
 const shot=async name=>{await p.mouse.move(1,1);await p.waitForTimeout(230);await p.screenshot({path:'outputs/'+name+'.png'})};
 const close=()=>p.keyboard.press('Escape');
 const run=async(k='liveRun',ok=true)=>{
   const data=p.waitForResponse(r=>r.url().endsWith('/api/replan'),{timeout:40000});
   await act(k);
   const res=await (await data).json();
   console.log(res.status,res.before?.people,'=>',res.after?.people,res.after?.finish,res.elapsed,res.message);
   await p.waitForFunction(()=>!busy);
   if(ok){
    assert.equal(res.status,'feasible');
    assert.equal(res.after.steps,1795);assert.equal(res.after.orders,359);
    assert.equal(await ev(()=>plan().n),res.after.people);
    assert.equal(await ev(()=>errors[state.p].length),0);
    assert.equal(await ev(()=>state.view),'pair');
    assert.equal(await ev(()=>plan().steps['O0004-s3'].finish<=plan().steps['O0001-s2'].begin),true)
   }
   return res
 };
 const load=async()=>{await p.goto('http://127.0.0.1:18743/',{timeout:10000});await p.waitForSelector('.packet')};
 fs.mkdirSync('outputs',{recursive:true});
 try{
  await load();await shot('initial');
  await act('liveDemo');assert.equal(await ev(()=>$('#src').value.startsWith('O0004')),true);await close();
  assert.equal(await ev(()=>links.length),2160);
  await ck('.plan[data-i="1"]');await act('pick');
  for(const [o,s] of [['O0004','s3'],['O0001','s2']]){
   await p.fill('#search',o);
   await ck(`.packet[data-o="${o}"][data-s="${s}"] .opname`)
  }
  await p.check('#ack');await p.fill('#reason','跨单联调测试');await shot('edit');
  await ck('#apply');
  assert.equal(await ev(()=>links.length),2161);assert.deepEqual(await ev(()=>errors.map(a=>a.length)),[1,1,1]);
  await p.reload();await p.waitForSelector('.packet');
  assert.equal(await ev(()=>links.length),2161);
  await ck('.plan[data-i="1"]');
  await act('liveSetup');await act('liveExample');await shot('settings');
  const test=await run('liveSaveRun');
  assert.equal(test.calendar.selected,'2027-01-11');
  assert.equal(await ev(()=>result().diff.timed.size),1);
  await p.locator('.packet.marked').first().waitFor();await shot('compare');
  await ck('[data-side="0"] .packet.marked .crew button');
  assert.equal(await ev(()=>dialog.type),'worker');assert.equal(await ev(()=>plan().n),622);
  await close();await ck('[data-side="1"] .packet.marked .crew button');
  assert.equal(await ev(()=>dialog.type),'worker');assert.equal(await ev(()=>plan().n),test.after.people);
  await close();await act('liveReport');await shot('report');
  for(let k of ['liveCsv','liveExport']){
   const wait=p.waitForEvent('download');await act(k);const file=await wait;
   const content=fs.readFileSync(await file.path(),'utf8');
   if(k==='liveExport')assert.equal(JSON.parse(content).result.rows.length,1795);
   else assert(content.includes('O0001'))
  }
  await close();await act('liveLinks');
  assert.match(await p.locator('#drawer').innerText(),/O0004\/s3/);await act('liveEnds');assert.equal(await ev(()=>vrows.length),4);
  await act('liveLinks');await act('liveGroup');assert.equal(await ev(()=>state.group),'O0001');
  await shot('group');await ck('[data-view="pair"]');
  await act('liveBefore');assert.equal(await ev(()=>plan().n),622);
  await act('liveAfter');assert.equal(await ev(()=>plan().n),test.after.people);
  for(const key of ['person','chart','table','project'])await ck('[data-view="'+key+'"]');
  for(const i of [2,0]){await ck('.plan[data-i="'+i+'"]');await run()}
  await act('liveSetup');await p.selectOption('#goal','people');await p.fill('#penalty','1');
  const few=await run('liveSaveRun');assert.equal(few.calendar.selected,'2027-01-09');assert(few.after.people<689);
  await shot('staff');await p.selectOption('#filter','all');
  await ev(()=>{ui.scrollTop=ui.scrollHeight});await p.waitForTimeout(240);
  assert.equal(await ev(()=>document.querySelectorAll('[data-side]').length>0),true);
  await act('manage');await act('newLink');await p.fill('#src','O0017');await p.fill('#dst','O0001');
  await p.selectOption('#endpoint','s1');await p.selectOption('#startpoint','s2');await p.check('#ack');await ck('#apply');
  assert.equal(await ev(()=>trials.every(x=>!x)),true);
  const fail=await run('liveRun',false);assert.match(fail.message,/未排入/);await shot('blocked');
  assert.equal(await ev(()=>plan().n),689);
  const payload=await ev(()=>{
    const ids=new Set(D.mutex.flat());
    return getPayload(G.base.filter(l=>!(ids.has(l.from)&&l.from===l.to&&l.end==='s4'&&l.start==='s5')),[],0)
  });
  await p.setInputFiles('#loadfile',{name:'test-only.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(payload))});
  await act('confirmChange');await close();await act('liveSetup');await p.selectOption('#goal','time');await p.fill('#later','0');
  const faster=await run('liveSaveRun',false);
  assert.equal(faster.status,'feasible');assert(faster.after.finish<480);assert.equal(faster.calendar.shift,0);
  assert.equal(await ev(()=>getTable('plan')[1][0][4]),await ev(()=>tm(result().data.after.finish)));
  assert.equal(await ev(()=>getTable('plan')[1][0][12]),faster.after.finish);
  assert.equal(await ev(()=>errors[state.p].length),0);
  await shot('earlier');await act('liveReport');await shot('earlierReport');await close();
  await p.setViewportSize({width:1280,height:720});await shot('laptop');
  await act('manage');await act('reset');await act('confirmChange');await close();
  assert.equal(await ev(()=>links.length),2160);assert.equal(await ev(()=>plan().n),689);
  assert.deepEqual(errors,[]);console.log('PASS Chrome / T04');
 }catch(e){
  console.log(await ev(()=>[document.body.innerText.slice(0,430),document.querySelector('#formErr')?.innerText]).catch(()=>null));
  await shot('failure').catch(()=>{});throw e
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
