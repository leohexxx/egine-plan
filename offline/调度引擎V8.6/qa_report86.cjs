const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const {pathToFileURL}=require('node:url');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});
 try{
 const p=await b.newPage({viewport:{width:1360,height:826}});
 p.setDefaultTimeout(6500);
 const errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.goto(pathToFileURL(path.join(__dirname,'V8.6业务验收.html')).href);
 const check=async n=>assert.equal(await p.locator('details:visible').count(),n);
 await check(87);await p.selectOption('#old','已有逻辑，缺专项样例');await check(11);
 await p.selectOption('#old','');await p.selectOption('#now','仍部分覆盖');await check(11);
 await p.selectOption('#now','');await p.fill('#q','35');await check(1);await p.click('#more');
 assert.match(await p.innerText('details:visible article'),/中断/);
 for(const a of await p.locator('a').evaluateAll(els=>els.map(x=>x.getAttribute('href'))))assert(fs.existsSync(a),a);
 await p.setViewportSize({width:390,height:780});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await p.setViewportSize({width:1360,height:826});await p.click('a[href="V8.6年修甘特图.html"]');await p.waitForSelector('.bar');
 assert(await p.locator('.bar.four').first().evaluate(e=>[...e.querySelectorAll('button')].length===4&&e.scrollWidth<=e.clientWidth&&e.scrollHeight<=e.clientHeight));
 fs.mkdirSync('outputs',{recursive:true});await p.screenshot({path:'outputs/chart.png'});
 assert.deepEqual(errors,[]);console.log('通过 87 条，缺样例 11 条，部分 11 条，题号、展开、证据路径、窄屏与甘特图导航');
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
