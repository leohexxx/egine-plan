const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const {pathToFileURL,fileURLToPath}=require('node:url');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});
 try {
 const p=await b.newPage({viewport:{width:1360,height:980},acceptDownloads:true});
 p.setDefaultTimeout(6000);
 const errors=[];p.on('pageerror',e=>errors.push(e.message));
 const links=new Set();
 async function checkLinks(){
   for(const url of await p.locator('a[href]').evaluateAll(ns=>ns.map(n=>n.href))){
     assert(fs.existsSync(fileURLToPath(url)),url);links.add(url)
   }
   assert.deepEqual(errors,[])
 }
 fs.mkdirSync('outputs',{recursive:true});
 await p.goto(pathToFileURL(path.join(__dirname,'V8.9成本测算.html')).href);
 await checkLinks();
 await p.screenshot({path:'outputs/board.png'});
 const csv=file=>fs.readFileSync('evidence/经济/'+file,'utf8').trim().split(/\r?\n/).slice(1).map(s=>s.split(','));
 const get=()=>p.evaluate(()=>[state.best?.id,state.best?.m.people,state.best?.cost/6000,state.pool.length]);
 const profiles=csv('费率情景.csv');
 for(const r of profiles){
   await p.click('#n'+r[0]); await p.selectOption('#scope',r[1]); await p.selectOption('#profile',r[2]);
   assert.deepEqual(await get(),[r[9],+r[10],+r[15],+r[8]],r.join(','))
 }
 const edges=csv('单价切换区间.csv').filter(r=>r[1]==='保限');
 for(const [n,s,k,lo,hi,id] of edges){
   await p.evaluate(([n,s,k,lo,hi,id])=>{
     $('n'+n).click();$('scope').value=s;preset('示例基准');
     for(const value of [lo,hi]){
       $(k).value=value;refresh();
       if(state.best.id!==id)throw Error([n,k,value,id,state.best.id].join(','));
     }
   },[n,s,k,lo,hi,id])
 }
 await p.click('#reset');
 await p.click('#n500');await p.selectOption('#mode','all');
 assert.equal(await p.locator('#rows tr').count(),57);
 await p.click('#rows tr[data-ref="R00"]');assert.match(await p.locator('#detail').innerText(),/465 人/);
 await p.locator('#chart circle[data-ref="Q2"]').first().click();
 assert.match(await p.locator('#detail').innerText(),/521 人/);
 for(const value of ['','-1','0.001','10e90','1000001']){
  await p.fill('#overtime',value);assert.equal((await get())[0],undefined);
  assert.equal(await p.locator('#params').isDisabled(),true)
 }
 await p.selectOption('#profile','未提供单价');assert.match(await p.innerText('#summary'),/暂不推荐/);
 await p.click('#reset');await p.fill('#person','121.61');
 assert.equal((await get())[0],'Q2');
 for(const id of ['params','download']){
   const download=p.waitForEvent('download');await p.click('#'+id);
   const d=await download,content=fs.readFileSync(await d.path(),'utf8');
   if(id==='params')assert.equal(JSON.parse(content).person,121.61);else assert.equal(content.trim().split('\n').length,58);
 }
 await p.setInputFiles('#file','示例单价.json');
 await p.waitForFunction(()=>state.best.id==='P3');
 await p.setInputFiles('#file',{name:'invalid.json',mimeType:'application/json',buffer:Buffer.from('{"loan":-1}')});
 await p.waitForFunction(()=>$('help').textContent.includes('未导入'));
 assert.equal((await get())[0],'P3');
 await p.setViewportSize({width:390,height:844});
 await p.click('#n1000');await p.click('#reset');
 await p.screenshot({path:'outputs/mobile.png'});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await p.click('nav a');await checkLinks();
 assert.equal(await p.locator('details:visible').count(),6);
 await p.click('#all');assert.equal(await p.locator('details:visible').count(),116);
 await p.fill('#q','50');assert.equal(await p.locator('details[open]').count(),1);
 assert.match(await p.locator('details[open]').innerText(),/268/);
 await p.fill('#q','2');assert.equal(await p.locator('details[open]').count(),2);
 await p.fill('#q','');await p.click('#openall');assert.equal(await p.locator('details[open]').count(),116);
 assert.deepEqual(errors,[]);
 const msg='PASS Chromium 500/1000, '+profiles.length+' price/scope combinations, '+2*edges.length+' price endpoints, links '+links.size+', 116 rows, export, missing prices, narrow screen';
 console.log(msg);fs.writeFileSync('evidence/页面验收.txt',msg+'\n');
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
