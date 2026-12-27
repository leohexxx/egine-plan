const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});
 const p=await br.newPage({viewport:{width:1440,height:900}});
 p.setDefaultTimeout(6000);
 const done=[],errors=[];p.on('pageerror',e=>errors.push(e.message));
 const msg=s=>{console.log(s);done.push(s)},txt=s=>p.innerText(s),click=s=>p.locator(s).first().click();
 try{
  await p.goto(pathToFileURL(path.join(__dirname,'V8.6年修甘特图.html')).href);
  await p.waitForSelector('.bar');assert.match(await txt('#stats'),/405/);assert.match(await txt('#count'),/103/);msg('大型年修共103单、去重405人');
  assert.equal(await p.locator('.chip.move').count(),20);await click('.chip.move');assert.match(await txt('#events'),/提前接班/);msg('20次接班提前占用可查');
  await click('[data-day="7"]');assert.match(await txt('#chart'),/第7日检修/);msg('第7天独立查看');
  await p.fill('#q','机架033');assert.match(await txt('#count'),/^1 /);await click('.bar [data-person="G033-4"]');assert.match(await txt('#summary'),/G033-4/);assert.equal(await p.locator('#events .item').count(),7);msg('筛选标准项目并查看4人班组成员7天排班');
  await click('[data-sample="annual"]');await click('[data-idx="2"]');assert.match(await txt('#explain'),/前置 B/);msg('跨单前置节点展示');
  await click('[data-sample="pause"]');assert.match(await txt('#segments'),/保温/);assert.match(await txt('#segments'),/工艺等待/);msg('拆分及非人工工艺等待');
  await click('[data-sample="relief"]');await click('.chip.move');assert.match(await txt('#summary'),/W03/);assert.match(await txt('#events'),/30 分钟/);msg('换班人员提前30分钟');
  await p.selectOption('#worker','W01');assert.match(await txt('#summary'),/施工 8 小时/);msg('连续施工人员工时');
  assert.deepEqual(errors,[]);fs.writeFileSync('evidence/甘特验收.json',JSON.stringify({version:br.version(),done,errors},null,2)+'\n')
 }finally{await br.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
