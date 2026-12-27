require('node:fs').mkdirSync(require('node:path').join(__dirname,'底表'),{recursive:true});
const fs=require('node:fs'),path=require('node:path');
process.chdir(__dirname);
const read=s=>fs.readFileSync(s,'utf8');
const data=JSON.parse(read('data.json'));
require('./logic.js');
const g=globalThis.LinkGraph.init(data);
const snapshot={format:'T04-dependencies-v1',plan:data.plan,sha:data.signature,revision:0,links:g.base,changes:[]};
if(!fs.existsSync('底表/T04-搭接关系底表-初始.json'))fs.writeFileSync('底表/T04-搭接关系底表-初始.json',JSON.stringify(snapshot,null,2));
let html=read('index.tpl');
for(let [k,v] of Object.entries({CSS:read('style.css'),DATA:JSON.stringify(data).replaceAll('<','\\u003c'),LOGIC:read('logic.js'),APP:read('app.js')})){
 html=html.replace('@@'+k+'@@',()=>v);
}
if(html.includes('@@'))throw Error('Unexpanded tag');
fs.writeFileSync('T04定修排程工作台.html',html);
console.log('built',Buffer.byteLength(html),g.base.length);
