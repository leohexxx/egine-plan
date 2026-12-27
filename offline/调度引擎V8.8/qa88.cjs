const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const {pathToFileURL,fileURLToPath}=require('node:url');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});
 try{
 const p=await b.newPage({viewport:{width:1360,height:980}});
 p.setDefaultTimeout(5000);
 const errors=[];p.on('pageerror',e=>errors.push(e.message));
 const links=new Set();
 async function files(){
   for(const url of await p.locator('a[href]').evaluateAll(nodes=>nodes.map(n=>n.href))){
    assert(fs.existsSync(fileURLToPath(url)),url);links.add(url)
   }
 }
 fs.mkdirSync('outputs',{recursive:true});
 await p.goto(pathToFileURL(path.join(__dirname,'V8.8人数与调度.html')).href);
 await p.screenshot({path:'outputs/board.png'});await files();
 assert.deepEqual(errors,[]);
 const sets=[['219–536','257–536','414–626','414–674','257–525','411–536'],['436–1026','480–1026','799–1195','799–1290','480–1008','789–1026']];
 for(let i=0;i<2;i++){
    await p.locator('#picks button').nth(i).click();
    assert.equal(await p.locator('#compare tbody tr').count(),5);
    for(let j=0;j<6;j++){
       await p.selectOption('#scope',String(j));
       assert((await p.locator('#tiles').innerText()).includes(sets[i][j]));
       assert.equal(await p.locator('tr.pick').count(),1);await files()
    }
    await p.locator('#compare button').first().click();assert.equal(await p.inputValue('#scope'),'3');
 }
 await p.locator('#active').screenshot({path:'outputs/live.png'});
 for(let i=0;i<5;i++){
   await p.selectOption('#scene',{index:i});await files();
   if(i==4){assert.equal(await p.locator('#lanes .bar').count(),0);assert.match(await p.locator('#dynamic').innerText(),/锁定/)}
   else {assert((await p.locator('#lanes .lane').count())>=6);assert.match(await p.locator('#dynamic').innerText(),/660/)}
 }
 assert.equal(await p.locator('#counts tbody tr').count(),4);
 await p.setViewportSize({width:390,height:844});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await p.setViewportSize({width:1360,height:980});await p.locator('nav a').last().click();
 const check=async n=>assert.equal(await p.locator('details:visible').count(),n);
 await check(3);await files();
 await p.click('#all');await check(116);
 await p.selectOption('#status','仍部分覆盖');await check(1);
 await p.selectOption('#status','待外部联调');await check(2);
 await p.click('#focus11');await p.fill('#q','67');await check(1);
 await p.fill('#q','23b');await check(1);await p.click('#focus11');await p.click('#openall');
 assert.equal(await p.locator('details[open]').count(),3);
 await p.screenshot({path:'outputs/report.png'});
 await p.setViewportSize({width:390,height:844});assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await p.locator('nav a').click();await p.waitForSelector('#tiles strong');assert.deepEqual(errors,[]);
 const log={browser:b.version(),scope:12,live:5,priority:4,requirements:116,focus:3,links:links.size,screen:['1360×980','390×844'],errors};
 fs.writeFileSync('evidence/浏览器验收.json',JSON.stringify(log,null,2)+'\n');console.log(log)
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
