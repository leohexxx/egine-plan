const pw=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
(async()=>{
 const br=await pw.chromium.launch({channel:'chrome',headless:true});
 const p=await br.newPage({viewport:{width:1420,height:940},acceptDownloads:true});
 p.setDefaultTimeout(7000);fs.mkdirSync('outputs',{recursive:true});
 const errors=[];p.on('pageerror',e=>{errors.push(e.message);console.log(e.message)});
 p.on('dialog',d=>{console.log(d.message());d.accept()});
 const shot=async name=>{await p.mouse.move(0,0);await p.waitForTimeout(180);await p.screenshot({path:'outputs/'+name+'.png'})};
 try{
  await p.goto(pathToFileURL(path.join(__dirname,'借调人数与收益.html')).href);
  await p.waitForSelector('#table tr');assert.equal(await p.locator('#table tr').count(),10);await shot('result');
  await p.click('#show');const frame=p.frameLocator('iframe');
  await frame.locator('.win').first().waitFor();assert.equal(await frame.locator('.win').count(),8);
  assert.match(await frame.locator('#cards').innerText(),/155/);await shot('joint');
  await frame.locator('[data-act="nav"][data-id="loans"]').click();await shot('loans');
  await frame.locator('[data-act="nav"][data-id="orders"]').click();await frame.locator('.packet').first().waitFor();
  await p.click('#back');await p.click('[data-tab="2"]');assert.equal(await p.locator('#table tr').count(),19);
  await p.click('[data-tab="3"]');assert.equal(await p.locator('#table tr').count(),57);
  await p.click('[data-tab="4"]');assert.equal(await p.locator('#table tr').count(),128);
  await p.click('[data-tab="1"]');assert.equal(await p.locator('#table tr').count(),4);
  const [file]=await Promise.all([p.waitForEvent('download'),p.click('#download')]);
  assert.equal(fs.readFileSync(await file.path(),'utf8').split('\n').length,5);
  await p.click('[data-open="balanced"]');await frame.locator('.win').first().waitFor();
  assert.match(await frame.locator('#notice').innerText(),/24 人/);await p.click('#back');
  await p.click('#cost summary');await p.click('#calc');assert.match(await p.innerText('#estimate'),/正单价/);
  for(let n=0;n<4;n++)await p.fill('#r'+n,'100');
  await p.fill('#r7','10');await p.click('#calc');assert.match(await p.innerText('#estimate'),/2,550/);
  await p.fill('#limit','6');await p.click('#calc');assert.match(await p.innerText('#estimate'),/2,610/);
  await p.selectOption('#hours','24');await p.click('#calc');assert.match(await p.innerText('#estimate'),/未找到/);
  await p.click('#reset');await p.click('#cost summary');await p.setViewportSize({width:1280,height:720});
  await p.click('[data-tab="0"]');await p.waitForTimeout(100);await p.evaluate(()=>window.scrollTo(0,0));await shot('laptop');
  assert.deepEqual(errors,[]);
  console.log('PASS offline, Gantt, orders, lending, 19/57/128 rows, frozen schedule, CSV, price and cap checks');
 } catch(e){await shot('error');throw e}finally{await br.close()}
})().catch(e=>{console.log(e);process.exitCode=1})
