const pw=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
(async()=>{
 const br=await pw.chromium.launch({channel:'chrome',headless:true});
 const p=await br.newPage({viewport:{width:1440,height:940},acceptDownloads:true});
 p.setDefaultTimeout(16000);fs.mkdirSync('outputs',{recursive:true});
 const errors=[],done=[];p.on('pageerror',e=>{errors.push(e.message);console.log(e.message)});
 p.on('dialog',d=>{errors.push(d.message());console.log(d.message());d.accept()});
 const shot=async name=>{await p.mouse.move(0,0);await p.waitForTimeout(200);await p.screenshot({path:'outputs/'+name+'.png'})};
 const tick=s=>{done.push(s);console.log(s)},click=s=>p.locator(s).first().click(),txt=s=>p.innerText(s);
 const ev=f=>p.evaluate(f), pick=(field,v)=>p.selectOption('#'+field,v);
 const frame=p.frameLocator('iframe');
 async function open(){await click('#gantt');await frame.locator('.win').first().waitFor();assert.equal(await frame.locator('.win').count(),8)}
 try{
  await p.goto(pathToFileURL(path.join(__dirname,'V8.5借调调度.html')).href);
  await p.waitForSelector('#tbody tr');await shot('overview');
  assert.match(await txt('#cards'),/1551/);assert.match(await txt('#selection'),/无需/);tick('千单离线核对 1551 人 0 借调');
  assert.match(await txt('#plan'),/少用 11 人/);await click('[data-pick="S27"]');assert.match(await txt('#selection'),/1440/);await open();
  assert.match(await frame.locator('#notice').innerText(),/1000 单/);await shot('gantt');tick('千单八行前后甘特图');
  await frame.locator('[data-act="nav"][data-id="loans"]').click();await shot('loans');
  await frame.locator('[data-act="nav"][data-id="orders"]').click();await frame.locator('.packet').first().waitFor();
  await frame.locator('.packet [data-act="worker"]').first().click();
  assert.match(await frame.locator('#panel').innerText(),/施工/);await shot('worker');tick('工序派工及人员轨迹');
  await click('#back');await click('[data-size="500"]');assert.match(await txt('#cards'),/864/);
  await click('[data-tab="2"]');assert.equal(await p.locator('#tbody tr').count(),34);tick('五百单整批与候选数');
  await click('[data-tab="1"]');assert.ok((await p.locator('#tbody tr').count())>2);
  const [csv]=await Promise.all([p.waitForEvent('download'),click('#csv')]);assert.match(fs.readFileSync(await csv.path(),'utf8'),/实借/);
  const [data]=await Promise.all([p.waitForEvent('download'),click('#save')]);assert.equal(JSON.parse(fs.readFileSync(await data.path(),'utf8')).roster.rows.length,2500);tick('导出借调分档与完整工序');
  await click('#pricing summary');await p.fill('#f6','1');await click('#rank');assert.match(await txt('#result'),/742/);
  await p.fill('#maxloan','0');await click('#rank');assert.match(await txt('#result'),/751/);tick('费用筛选尊重借调上限');
  await click('#clear');await click('#pricing summary');
  await click('[data-size="100"]');assert.match(await txt('#selection'),/实借 15 人/);await click('[data-tab="3"]');assert.match(await txt('#tbody'),/借调专题复核/);tick('小样历史班表复核');
  await click('#start');await p.waitForSelector('#dialog');assert.match(await txt('#status'),/启动自适应/);await click('#cancel');
  await p.goto('http://127.0.0.1:18745/');await p.waitForSelector('#tbody tr');
  await p.setViewportSize({width:1280,height:720});await shot('laptop');await click('[data-size="500"]');
  await click('#start');await pick('worker','W002');await p.fill('#begin','06:00');await p.fill('#finish','07:00');await click('#block');await click('#submit');
  await p.waitForFunction(()=>!active);assert.match(await txt('#status'),/锁定/);tick('锁定日修覆盖拦截');
  await click('[data-remove="0"]');await pick('worker','W001');await p.fill('#begin','13:00');await p.fill('#finish','14:00');await click('#block');await shot('change');
  await p.fill('#seconds','14');await p.fill('#cap','0');await click('#submit');
  await p.waitForFunction(()=>!active,undefined,{timeout:32000});
  if(await p.locator('#dialog').isVisible())throw Error(await txt('#status'));
  assert.match(await txt('#label'),/重算/);
  assert(await ev(()=>run.options.length>0&&run.options.every(r=>!r.m.loans&&r.rows.every(t=>t.finish<=780||t.begin>=840||!Object.values(t.crew).flat().includes('W001')))));tick('五百单真实重排与禁用时段');
  await open();assert.match(await frame.locator('#notice').innerText(),/500 单/);await click('#back');tick('新班表经接口核对并展示');
  await click('#reset');assert.match(await txt('#label'),/已复验/);
  await click('[data-size="100"]');await click('#start');await p.fill('#seconds','5');await p.fill('#cap','');await click('#submit');await p.waitForFunction(()=>!active);
  assert(await ev(()=>run.options.some(x=>x.phase==='历史复核')));tick('历史记忆复验后入选');
  assert.deepEqual(errors,[]);fs.writeFileSync('evidence/浏览器验收.json',JSON.stringify({version:br.version(),done,errors},null,2))
 } catch(e){await shot('error');throw e}finally{await br.close()}
})().catch(e=>{console.log(e);process.exitCode=1})
