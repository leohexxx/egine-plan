'use strict';
// node logic.test.cjs [path to the V8.2 offline folder]
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const assert = require('node:assert/strict');
require('./logic.js');

const root = process.argv[2] || path.resolve(__dirname,'../egine-plan-hybrid/offline');
const fixture = path.join(root,'调度引擎V8.2/班表示例/T04');
const gz = file => JSON.parse(zlib.gunzipSync(fs.readFileSync(file)));
const {orders} = JSON.parse(fs.readFileSync(path.join(fixture,'原输入.json')));
const first = gz(path.join(root,'调度引擎V8.1/runs/day/T04-v81.json.gz')).primary;
const {fixed,retimed} = gz(path.join(fixture,'诊断.json.gz')).choices.primary.release;
const plans = [first,fixed.result,retimed.result];
const frozen = JSON.stringify({orders,plans});
const {base,check,edges,impact} = LinkGraph.init({orders,plans});
const relation = (from,end,to,start) => ({from,end,to,start});
const cross = relation('O0287','n3','O0194','n3');
assert.equal(base.length,2160);
assert.equal(base.filter(l => l.from!==l.to).length,160);
assert.equal(base.flatMap(edges).length,2280);
assert.equal(check(base),true);
assert.deepEqual(edges(cross), [relation('O0287','s2','O0194','s4'),relation('O0287','s3','O0194','s4')]);
assert.notEqual(impact(cross,0).gap,impact(cross,2).gap);

for (const [i,plan] of plans.entries()) {
  const times = new Map(plan.rows.map(r => [r.order+'-'+r.step,r]));
  let ok = 0, off = 0;
  for (const l of base) {
    const before = orders.find(o => o.id === l.from);
    const after = orders.find(o => o.id === l.to);
    const head = before.steps.filter(s => s.id===l.end || 'n'+s.end===l.end);
    const tail = after.steps.filter(s => s.id===l.start || 'n'+s.start===l.start);
    const finish = times.has(l.from+'-s1') ?
      Math.max(...head.map(s => times.get(l.from+'-'+s.id).finish)) : null;
    const begin = times.has(l.to+'-s1') ?
      Math.min(...tail.map(s => times.get(l.to+'-'+s.id).begin)) : null;
    if (begin===null) off++;
    else {
      assert.ok(finish!==null && begin>=finish);
      ok++;
    }
    assert.deepEqual(impact(l,i),{state:begin===null?'off':'ok',gap:begin===null?null:begin-finish,finish,begin});
  }
  assert.deepEqual([ok,off],[1955,205]);
  console.log('PASS',plan.people,'人',ok,'符合',off,'未排');
}

const copy = JSON.stringify(base);
const a = 'O0194', b = 'O0287', c = 'O0261';
for (const item of [null,{},[],{...cross,extra:true},{...cross,start:1},{...cross,end:''}]) {
  assert.throws(()=>check([item]),/四个文本字段/);
}
assert.throws(()=>check(null),/数组/);
assert.throws(()=>check([relation(a,'n1',b,'n1')]),/结束节点/);
assert.throws(()=>check([relation(a,'s5',b,'n5')]),/开始节点/);
assert.throws(()=>check([relation(a,'toString',b,'n1')]),/工序/);
assert.throws(()=>check([relation('O4040','s4',b,'s5')]),/委托单不存在/);
assert.throws(()=>check([relation(a,'s4','O4040','s5')]),/委托单不存在/);
assert.throws(()=>check([relation(a,'s2',a,'n2')]),/自身/);
assert.throws(()=>check([...base,cross]),/重复/);
assert.throws(()=>check([...base,edges(cross)[0]]),/部分重复/);
assert.throws(()=>check([...base,relation(a,'s5',a,'s1')]),/循环/);
assert.throws(()=>check([...base,relation(a,'s5',b,'s1')]),/循环/);
assert.throws(()=>check([relation(a,'s1',b,'s1'),relation(b,'s1',c,'s1'),relation(c,'s1',a,'s1')]),/循环/);
assert.throws(()=>impact(cross,3),/编号无效/);
// A reversed time order can be maintained if the graph itself is acyclic.
const reverse = relation(a,'s5',a,'s1');
assert.equal(check([reverse]),true);
assert.equal(impact(reverse,0).state,'conflict');
const deferred = first.deferred[0];
assert.equal(impact(relation(deferred,'s1',a,'s1'),0).state,'missing');
assert.equal(impact(relation(a,'s1',deferred,'s1'),0).state,'off');
assert.equal(impact(relation(deferred,'s2',deferred,'s4'),0).state,'off');
const edited = base.filter(l => !(l.from===b && l.to===a));
edited.push(relation(b,'s2',a,'n3'),relation(b,'s3',a,'s4'));
assert.equal(check(edited),true);
assert.equal(JSON.stringify(base),copy);
assert.equal(JSON.stringify({orders,plans}),frozen);

// Cartesian product of a two-branch join and a two-branch split.
const op = (order,step,begin,finish) => ({order,step,begin,finish});
const tiny = LinkGraph.init({
  orders:[a,b].map(id => ({id, steps:orders.find(o=>o.id===id).steps})),
  plans:[{rows:[op(a,'s2',10,20),op(a,'s3',20,30),op(a,'s3',35,55),op(b,'s2',55,70),op(b,'s3',75,80)]},
         {rows:[op(a,'s2',10,20),op(a,'s3',20,60),op(b,'s2',55,70),op(b,'s3',75,80)]},
         {rows:[op(a,'s2',10,20),op(b,'s2',55,70),op(b,'s3',75,80)]}]
});
const many = relation(a,'n3',b,'n2');
assert.equal(tiny.edges(many).length,4);
assert.deepEqual(tiny.impact(many,0),{state:'ok',gap:0,finish:55,begin:55});
assert.deepEqual(tiny.impact(many,1),{state:'conflict',gap:-5,finish:60,begin:55});
assert.deepEqual(tiny.impact(many,2),{state:'missing',gap:null,finish:null,begin:55});
assert.throws(()=>tiny.check([many,relation(a,'s2',b,'n2')]),/重复/);
console.log('PASS 校验重复、循环、端点、节点汇合、时刻冲突、未排前置和数据不可变性');
