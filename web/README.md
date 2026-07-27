# 甘特图页面

这里存放 Jordium 甘特图页面及浏览器依赖：

- `gantt_jordium.html`：页面入口。
- `jordium-gantt-vue3.es.js`：甘特图组件。
- `jordium-gantt-vue3.css`：组件样式。
- `vue.esm-browser.prod.js`：Vue 浏览器运行时。

从仓库根目录启动本地服务：

```bash
python tools/serve.py
```

然后访问 <http://localhost:8765/gantt_jordium.html>。

调度生成的 JSON 文件会放在本目录，但由 `.gitignore` 忽略，不会误提交到 GitHub。
