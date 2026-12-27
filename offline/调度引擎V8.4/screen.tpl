<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>联合定修 · V8.4 多机组调度</title><link rel="icon" href="data:,">
<style>@@STYLE@@</style></head>
<body>
<header><div class="brand"><svg viewBox="0 0 38 38" width="38" height="38"><rect width="38" height="38" rx="11" fill="#0bad99"/><g fill="white"><rect x="7" y="9" width="15" height="4" rx="2"/><rect x="13" y="17" width="18" height="4" rx="2"/><rect x="8" y="25" width="12" height="4" rx="2"/></g><circle cx="27" cy="11" r="2" fill="#a9ffdf"/></svg>
<div><h1>多机组联合排程</h1><small>智慧检修　/　V8.4　·　固定停机窗口与委托单</small></div></div>
<div id="headinfo"></div><div class="right"><span id="status"></span><button data-act="help">使用说明</button><button data-act="export">导出底表 ↓</button></div></header>
<main><section class="controls" id="controls"></section>
<div id="notice" role="status"></div><section id="cards"></section>
<section id="board"><div class="sectionhead"><nav id="tabs"></nav><div id="actions"></div></div>
<div id="tools"></div><div id="canvas"></div><div id="foot"></div></section></main>
<div id="shade" hidden></div><aside id="panel" role="dialog" aria-modal="true" hidden></aside>
<div id="tip" hidden></div><div id="toast" role="status" hidden></div>
<script id="d" type="application/json">@@DATA@@</script>
<script>const live=@@LIVE@@;
@@APP@@</script></body></html>
