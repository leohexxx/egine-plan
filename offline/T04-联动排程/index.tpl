<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light"><meta name="referrer" content="no-referrer">
<title>T04 · 定修排程工作台 V8.3</title>
<link rel="icon" href="data:,">
<style>@@CSS@@</style>
</head>
<body>
<header class="mast">
 <div class="brand"><svg viewBox="0 0 38 38" width="38" height="38" aria-hidden="true"><rect width="38" height="38" rx="11" fill="#00ab92"/><g fill="white"><rect x="7" y="9" width="15" height="4" rx="2"/><rect x="13" y="17" width="18" height="4" rx="2"/><rect x="8" y="25" width="12" height="4" rx="2"/></g><circle cx="27" cy="11" r="2" fill="#9bffdb"/></svg>
 <div><h1>定修排程工作台</h1><small>T04　/　单机组定修　·　V8.3 联动试算</small></div></div>
 <div class="mastClock"><b>08:00 — 16:00</b> 停机窗口 8 小时 <span class="sep">/</span> 交付、试车各 30 分钟</div>
 <div class="right"><span class="mock">合成样例 · 姓名与项目名称模拟</span><button data-do="help" class="ghost" title="操作说明"><i data-i="help"></i><span>说明</span></button><button class="topbtn" data-do="manage"><i data-i="link"></i>关系底表<span id="rev"></span></button></div>
</header>
<main id="app">
 <section class="brief"><div id="plans" class="plans"></div><div id="metrics"></div></section>
 <section id="live" aria-live="polite"></section>
 <div id="notice" hidden></div>
 <section id="board">
  <div class="tabrow"><nav id="tabs"></nav><div id="tabTools"></div></div>
  <div id="tools"></div>
  <div id="canvas"></div>
  <div id="foot"></div>
 </section>
</main>
<div id="shade" hidden></div><aside id="drawer" aria-modal="true" role="dialog" hidden></aside>
<div id="tip" role="tooltip" hidden></div><div id="toast" hidden role="status"></div>
<input type="file" id="loadfile" accept=".json,application/json" hidden>
<script id="snapshot" type="application/json">@@DATA@@</script>
<script>@@LOGIC@@</script>
<script>@@APP@@</script>
</body></html>
