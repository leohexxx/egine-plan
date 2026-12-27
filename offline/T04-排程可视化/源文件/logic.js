/* Offline finish-to-start dependencies. Plan times are source-relative minutes. */
;(function (global) {
  'use strict';

  function init(data) {
    const orders = new Map(), base = [], labels = [];
    const own = (v, k) => Object.prototype.hasOwnProperty.call(v, k);
    const fail = message => { throw new Error(message); };
    const fields = ['from', 'end', 'to', 'start'];
    const append = (map, key, val) => {
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(val);
    };

    for (const order of data.orders) {
      const {id, steps} = order;
      if (orders.has(id)) fail('委托单编号重复 ' + id);
      const byId = new Map(), starts = new Map(), ends = new Map();
      for (const step of steps) {
        if (byId.has(step.id)) fail('工序编号重复 ' + id + ' / ' + step.id);
        byId.set(step.id, labels.length);
        labels.push(id + ' / ' + step.id);
        append(starts, 'n' + step.start, step.id);
        append(ends, 'n' + step.end, step.id);
      }
      orders.set(id, {byId, starts, ends});
      // A join must wait for all incoming operations. Store each local arc
      // separately so an edit to one branch does not rewrite its siblings.
      for (const step of steps) {
        for (const end of ends.get('n' + step.start) || []) {
          base.push({from:id, end, to:id, start:step.id});
        }
      }
    }
    for (const order of data.orders) {
      for (const dep of order.requires || []) {
        base.push({from:dep.order, end:'n' + dep.node, to:order.id, start:'n' + dep.at});
      }
    }

    const plans = data.plans.map(plan => {
      const times = new Array(labels.length);
      for (const row of plan.rows) {
        const i = orders.get(row.order)?.byId.get(row.step);
        if (i === undefined) fail('班表中存在未知工序 ' + row.order + ' / ' + row.step);
        if (!Number.isFinite(row.begin) || !Number.isFinite(row.finish) || row.begin >= row.finish) {
          fail('工序起止时间无效 ' + labels[i]);
        }
        // Multiple segments, if present, jointly cover the complete operation.
        const prev = times[i];
        times[i] = prev ? [Math.min(prev[0],row.begin), Math.max(prev[1],row.finish)]
                         : [row.begin,row.finish];
      }
      return times;
    });

    function resolve(link) {
      if (!link || typeof link !== 'object' || Array.isArray(link) ||
          Object.keys(link).length !== 4 ||
          fields.some(k => !own(link,k) || typeof link[k] !== 'string' || !link[k])) {
        fail('关系必须且只能包含前置单号、前置终点、后置单号、后置起点四个文本字段');
      }
      const {from,end,to,start} = link;
      const left = orders.get(from), right = orders.get(to);
      if (!left) fail('前置委托单不存在 ' + from);
      if (!right) fail('后置委托单不存在 ' + to);
      const ends = left.byId.has(end) ? [end] : left.ends.get(end);
      const starts = right.byId.has(start) ? [start] : right.starts.get(start);
      if (!ends) fail(from + ' 未找到此前置工序或结束节点 ' + end);
      if (!starts) fail(to + ' 未找到此后置工序或开始节点 ' + start);
      return {left, right, ends, starts};
    }

    function edges(link) {
      const {ends,starts} = resolve(link);
      const expanded = [];
      for (const end of ends) for (const start of starts) {
        expanded.push({from:link.from, end, to:link.to, start});
      }
      return expanded;
    }

    function check(links) {
      if (!Array.isArray(links)) fail('关系底表必须是数组');
      const out = Array.from({length:labels.length}, () => []);
      const seen = new Map();
      for (let line=0; line<links.length; line++) {
        const {left,right,ends,starts} = resolve(links[line]);
        for (const end of ends) for (const start of starts) {
          const a = left.byId.get(end), b = right.byId.get(start);
          if (a === b) fail('不能让工序依赖自身 ' + labels[a]);
          const pair = a * labels.length + b;
          if (seen.has(pair)) {
            fail('关系重复或部分重复 ' + labels[a] + ' → ' + labels[b] +
                 '，请检查第' + seen.get(pair) + '和第' + (line+1) + '条关系');
          }
          seen.set(pair,line+1);
          out[a].push(b);
        }
      }
      // Iterative DFS. Validate even deferred orders and report the cycle
      // in actual operation IDs rather than just reporting a failed sort.
      const mark = new Uint8Array(labels.length);
      const next = new Uint32Array(labels.length);
      for (let root=0; root<labels.length; root++) {
        if (mark[root]) continue;
        const stack = [root];
        mark[root] = 1;
        while (stack.length) {
          const a = stack[stack.length-1];
          if (next[a] >= out[a].length) {
            mark[a] = 2;
            stack.pop();
            continue;
          }
          const b = out[a][next[a]++];
          if (mark[b] === 1) {
            const cycle = stack.slice(stack.indexOf(b)).concat(b);
            fail('形成循环依赖 ' + cycle.map(x => labels[x]).join(' → '));
          }
          if (mark[b] === 0) {
            mark[b] = 1;
            stack.push(b);
          }
        }
      }
      return true;
    }

    function impact(link,planIndex) {
      const times = plans[planIndex];
      if (!Number.isInteger(planIndex) || !times) fail('排程方案编号无效');
      const {left,right,ends,starts} = resolve(link);
      const pre = ends.map(k => times[left.byId.get(k)]);
      const post = starts.map(k => times[right.byId.get(k)]).filter(Boolean);
      const finish = pre.every(Boolean) ? Math.max(...pre.map(r => r[1])) : null;
      const begin = post.length ? Math.min(...post.map(r => r[0])) : null;
      const gap = finish === null || begin === null ? null : begin-finish;
      const state = begin === null ? 'off' : finish === null ? 'missing' : gap<0 ? 'conflict' : 'ok';
      return {state,gap,finish,begin};
    }

    check(base);
    return {base,check,edges,impact};
  }
  global.LinkGraph = {init};
})(globalThis);
