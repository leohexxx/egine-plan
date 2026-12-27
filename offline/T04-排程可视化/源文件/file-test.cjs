/** Uses a temporary browser file instead of a native picker to avoid touching the user's files. */
const pw=require(process.env.PLAYWRIGHT_CORE||'playwright-core')
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path'),{pathToFileURL}=require('node:url')
;(async()=>{
const b=await pw.chromium.launch({channel:'chrome',headless:true})
try{
 const page=await b.newPage({viewport:{width:1280,height:810}})
 page.on('pageerror',e=>console.log(e))
 await page.goto(pathToFileURL(path.join(__dirname,'T04定修排程工作台.html')).href)
 const local=await page.evaluate(()=>({localFilePicker:typeof window.showSaveFilePicker==='function',localOpenPicker:typeof window.showOpenFilePicker==='function'}))
 console.log('file://',local)
 await page.route('http://127.0.0.1/audit',r=>r.fulfill({path:path.join(__dirname,'T04定修排程工作台.html'),contentType:'text/html; charset=utf-8'}))
 await page.goto('http://127.0.0.1/audit')
 const values=await page.evaluate(async()=>{
   const pickers=!!(window.showOpenFilePicker&&window.showSaveFilePicker)
   const dir=await navigator.storage.getDirectory()
   const h=await dir.getFileHandle('qa.json',{create:true})
   window.showSaveFilePicker=async()=>h
   window.showOpenFilePicker=async()=>[h]
   manage();await saveFile()
   const read=async()=>JSON.parse(await(await h.getFile()).text())
   const initial=await read()
   commit(links.slice(1),'删除',describe(links[0]),'—','试验')
   await saveFile()
   const change=await read()
   commit(G.base.slice(),'重置','','')
   await readFile()
   document.querySelector('[data-do=confirmChange]').click()
   const count=links.length
   const out=await h.createWritable();await out.write(JSON.stringify(initial));await out.close()
   await saveFile()
   const after=await read()
   return {browser_picker_api:pickers,initial:initial.links.length,change:change.links.length,readback:count,after_external:after.links.length,protected:document.querySelector('#toast').innerText.includes('已变化')}
 })
 console.log(values)
 assert.equal(values.initial,2160);assert.equal(values.change,2159);assert.equal(values.readback,2159);assert.equal(values.after_external,2160);assert.ok(values.protected)
 fs.writeFileSync('文件读写验收.json',JSON.stringify({method:'file:// 检查选择器 API，独立本机测试源用 Chromium 临时文件句柄代替手选文件，测试真实读写、回读及防覆盖，未自动操作系统选择框',...local,...values},null,2))
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
