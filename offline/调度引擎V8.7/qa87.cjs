const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const {pathToFileURL,fileURLToPath}=require('node:url');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});
 try{
 const p=await b.newPage({viewport:{width:1360,height:940}});
 p.setDefaultTimeout(4000);
 const errors=[];p.on('pageerror',e=>errors.push(e.message));
 const checkfiles=async()=>{for(const url of await p.locator('a[href]').evaluateAll(nodes=>nodes.map(n=>n.href))){
    assert(fs.existsSync(fileURLToPath(url)),url)
 }}
 fs.mkdirSync('outputs',{recursive:true});
 await p.goto(pathToFileURL(path.join(__dirname,'V8.7联合调度.html')).href);
 await p.screenshot({path:'outputs/board.png'});
 await checkfiles();
 const plots=await p.locator('#picks button').count();assert(plots>=3,JSON.stringify(errors));
 const schedules=new Set();
 for(let i=0;i<plots;i++){
   await p.locator('#picks button').nth(i).click();
   schedules.add(await p.locator('#lanes').innerText());
   assert((await p.locator('#kpis').innerText()).includes('13 人'));
   for(const tr of ['焊工','钳工']){
     await p.locator('#tools button',{hasText:tr}).click();
     assert.equal(await p.locator('#detail button').count(),tr=='焊工'?1:3);
   }
   await p.locator('#tools button').first().click();
   await p.locator('#plot rect[onclick]').first().click();
   await p.selectOption('#times','0'); await p.locator('#detail button',{hasText:'H01'}).click();
   assert.equal(await p.locator('#day tbody tr').count(),7);
   await p.selectOption('#who','Q11');assert.equal(await p.locator('#day tbody tr').count(),4);
 }
 assert.equal(schedules.size,plots);
 assert((await p.locator('#live').innerText()).includes('推迟 60 分'));
 assert.equal(await p.locator('#benchmark tbody tr').count(),3);
 await p.setViewportSize({width:390,height:844});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await p.setViewportSize({width:1360,height:940});
 await p.locator('nav a').last().click();await p.waitForURL(/.*html$/);
 const check=async n=>assert.equal(await p.locator('details:visible').count(),n);
 await check(11);await checkfiles();
 await p.click('#all');await check(116);
 await p.selectOption('#status','仍部分覆盖');await check(3);
 await p.selectOption('#status','待外部联调');await check(2);
 await p.click('#focus11');await p.fill('#q','99');await check(1);
 await p.fill('#q','23b');await check(1);await p.click('#focus11');
 await p.click('#openall');assert.equal(await p.locator('details[open]').count(),11);
 await p.click('#openall');await p.screenshot({path:'outputs/report.png'});
 await p.setViewportSize({width:390,height:844});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await p.locator('nav a').click();await p.waitForSelector('#picks button');
 assert.deepEqual(errors,[]);
 const log={browser:b.version(),board:plots,details:116,focus:11,profiles:'三套方案逐一核对焊工与钳工峰值、时段与 H01、Q11 日程',links:'本地证据路径存在',screen:['1360×940','390×844'],errors};
 fs.writeFileSync('evidence/浏览器验收.json',JSON.stringify(log,null,2)+'\n');
 console.log(log)
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
