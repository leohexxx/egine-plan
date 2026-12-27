const pw=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
(async()=>{
 const br=await pw.chromium.launch({channel:'chrome',headless:true});
 const p=await br.newPage({viewport:{width:1440,height:940},acceptDownloads:true});
 p.setDefaultTimeout(7000);
 const errors=[],done=[];
 p.on('pageerror',e=>{errors.push(e.message);console.warn(e.message)});
 const check=label=>{console.log(label);done.push(label)};
 const ev=fn=>p.evaluate(fn),ck=s=>p.locator(s).first().click(),act=(k,id)=>ck('[data-act="'+k+'"]'+(id?'[data-id="'+id+'"]':'')),close=()=>p.keyboard.press('Escape');
 const text=s=>p.locator(s).first().innerText();
 const pick=(k,v)=>p.selectOption('#'+k,v);
 const shot=async name=>{await p.mouse.move(2,2);await p.waitForTimeout(130);await p.screenshot({path:'outputs/'+name+'.png'})};
 fs.mkdirSync('outputs',{recursive:true});
 try{
  await p.goto(pathToFileURL(path.join(__dirname,'V8.4多机组联合排程.html')).href);
  await p.waitForSelector('.win');assert.equal(await p.locator('.win').count(),8);
  await shot('overview');assert.match(await text('#cards'),/24.5/);check('01 离线可直接打开 · 四机组八条工期');
  await act('unit','J1');assert.equal(await p.locator('.lane').count(),25);await shot('steps');
  await ck('.crew button');assert.match(await text('#panel'),/人员|交底/);await close();
  await ck('.packet .op');assert.match(await text('#panel'),/节点/);await close();check('02 机组到项目、工序、人员联动');
  await act('nav','staff');await pick('filter','problem');assert.equal(await p.locator('.lane').count(),76);await shot('people');
  await p.fill('#find','W003');await act('worker','W003');assert.match(await text('#panel'),/转场/);await close();check('03 初排冲突追查至个人');
  await act('conflicts');assert.equal(await p.locator('#canvas tbody tr').count(),207);
  await act('topic','loans');await act('side','0');assert.equal(await p.locator('#canvas tbody tr').count(),0);
  await act('side','1');assert((await p.locator('#canvas tbody tr').count())>=104);check('04 单位与公司支援名单切换');
  await act('nav','demand');await pick('trade','焊工');await shot('curve');await pick('metric','busy');assert.match(await text('#canvas'),/施工与转场/);await pick('metric','loans');assert.match(await text('#canvas'),/检修三部/);check('05 按工种需求与三单位汇总');
  await act('nav','overview');await pick('after','local');await act('changes');await shot('two');await close();
  for(const n of ['csv','export']){
   const wait=p.waitForEvent('download');await act(n);const file=await wait;
   const t=fs.readFileSync(await file.path(),'utf8');
   if(n==='export')assert.equal(JSON.parse(t).case.variants.local.metrics.loans,2);else assert(t.includes('委托单'))
  }
  check('06 少借调与工序差异、底表下载');
  await pick('before','v81');await pick('after','v82');assert.match(await text('#cards'),/162/);
  await act('swap');assert.equal(await ev(()=>A.metrics.people),162);check('07 历史方案与前后互换');
  await pick('case','tri');await act('demo');await act('demoCompare');
  assert.equal(await ev(()=>A.metrics.holes),3);assert.equal(await ev(()=>B.metrics.holes),1);await shot('tri');
  await act('nav','loans');await act('topic','gap');assert.equal(await p.locator('#canvas tbody tr').count(),1);
  await pick('case','triPlus');assert.equal(await ev(()=>B.executable),true);
  await pick('case','triTravel');assert.equal(await ev(()=>B.metrics.travel),60);
  check('08 保留缺口、补足后校验转场');
  await p.goto('http://127.0.0.1:18744/');
  await p.waitForSelector('.win');assert.equal(await ev(()=>live),true);
  await p.setViewportSize({width:1280,height:720});await p.waitForTimeout(260);await shot('laptop');
  await act('support');await pick('borrowKey','v81');await act('query');await p.waitForSelector('#answer .note');
  assert.match(await text('#answer'),/合格 4 人/);await shot('support');await close();
  check('09 本机联动试借复核');
  await act('run');await act('submit');await p.waitForFunction(()=>B.idx.key==='trial'&&!working);assert.equal(await ev(()=>B.executable),true);
  check('10 同条件复用');
  await act('run');await act('addEdge');await p.fill('#budget','9');await shot('newlink');
  await act('submit');await p.waitForFunction(()=>!working,undefined,{timeout:35000});
  assert.equal(await ev(()=>B.trialRecord.param.edges.length),1);
  assert(await ev(()=>Math.max(...B.idx.orders['精轧-03'].filter(r=>r.step==='拆卸').map(r=>r.finish))<=Math.min(...B.idx.orders['酸轧-12'].filter(r=>r.step==='试验').map(r=>r.begin))));
  await act('changes');assert.match(await text('#panel'),/前置完/);await close();
  check('11 搭接变动后重新求解并校验');
  await act('run');await act('remove','0');await pick('wid','W001');await pick('offA','360');await pick('offB','420');await act('blockTime');await act('submit');
  await p.waitForSelector('#response .alert');assert.match(await text('#response'),/日修/);await close();assert.equal(await ev(()=>B.trialRecord.param.edges.length),1);
  check('12 锁定日修不能覆盖，保留已验方案');
  assert.deepEqual(errors,[]);fs.writeFileSync('evidence/浏览器验收.json',JSON.stringify({browser:br.version(),done,errors},null,2));
 }catch(e){console.log((await text('body')).slice(-500));await shot('failure');throw e}
 finally{await br.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
