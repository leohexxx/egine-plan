# 项目结构参考

调度引擎采用“程序包、工具、网页、配置、测试、文档”分层结构。GitHub 首页只展示少量一级入口，具体文件进入对应目录后再查看。

## 一级目录

```text
egine-plan/
├─ engine_plan/       调度引擎程序包
├─ 调度引擎V6/         旧中文导入路径的兼容入口
├─ tools/             维护、诊断、数据生成和本地预览脚本
├─ web/               甘特图页面、JavaScript 和样式
├─ config/            工作日历等运行配置
├─ tests/             pytest 自动测试
├─ docs/              设计、部署、版本和历史报告
├─ .github/workflows/ GitHub Actions
├─ README.md          仓库入口
├─ VERSION            当前程序版本
└─ CHANGELOG.md       正式版本变化
```

## 主运行入口

推荐从仓库根目录运行：

```bash
python -m engine_plan --help
python -m engine_plan 项目.xlsx --workers 人员.xlsx
```

`engine_plan/__main__.py` 提供 `min_time`、`min_people`、`both` 和 `interactive` 模式。当前版本从根目录 `VERSION` 读取，避免包内版本号与发布版本不一致。

原命令 `python -m 调度引擎V6` 和 `from 调度引擎V6.models import ...` 仍可使用；兼容目录会把它们转到 `engine_plan` 的同一份实现。新代码推荐使用英文包名。

辅助入口：

| 文件 | 用途 |
|---|---|
| `tools/run.py` | 调度并生成、打开 Jordium 甘特图 |
| `tools/run_min_people.py` | 使用示例数据运行最少人员流程 |
| `tools/serve.py` | 在本地启动甘特图静态文件服务 |

## `engine_plan/` 程序包

### 核心调度

| 模块 | 职责 |
|---|---|
| `orchestrator.py` | 组织数据、求解模式、缓存、瓶颈分析和输出流程 |
| `ga.py` | 遗传算法种群、交叉、变异、并行评估和回退 |
| `decoder.py` | 把工序顺序解码为满足资源与依赖约束的排程 |
| `fitness.py` | 计算工期、资源、跨日和区域等适应度指标 |
| `min_people_solver.py` | 在目标工期下搜索各工种最少人数 |
| `planning_options.py` | 预计算并保存最短工期、增员和延期方案 |
| `force_scheduler.py` | 同一人员池的8–12小时加班候选排程与逐人复核 |
| `dag.py` | 依赖图、环检测、拓扑排序和关键路径 |
| `working_calendar.py` | 工作时段、休息日、加班与日期换算 |

### 数据、分析与输出

| 模块 | 职责 |
|---|---|
| `models.py` | 项目、工序、人员、分配和排程结果数据模型 |
| `reader.py` | 读取项目、人员和工作日历配置 |
| `writer.py` | 输出 Excel 和甘特图 JSON |
| `bottleneck.py` | 资源与依赖瓶颈分析 |
| `recommend.py` / `cert_recommend.py` | 人员和持证推荐 |
| `cache.py` | 历史排程和事件缓存 |
| `config.py` | 算法参数默认值 |
| `log_utils.py` | 统一日志配置 |

## `tools/` 辅助脚本

工具脚本不属于程序包的公共接口：

- `batch_test.py`、`cross_validation_test.py`、`random_cross_test.py`：批量和交叉验证。
- `qa_test.py`、`quick_validation.py`、`validate_results.py`：QA 与结果检查。
- `diagnose_utilization.py`：利用率与等待时间诊断。
- `gen_tiny_data.py`：生成小型测试数据。
- `run_comprehensive_test.py`：全流程手工验证。

自动回归测试仍统一使用：

```bash
python -m pytest -q
```

## `web/` 与 `config/`

- `web/gantt_jordium.html`：甘特图页面。
- `web/jordium-gantt-vue3.*`、`web/vue.esm-browser.prod.js`：页面依赖。
- `config/working_hours.yaml`：默认工作日历与加班阈值。

本地预览：

```bash
python tools/serve.py
```

然后访问 <http://localhost:8765/gantt_jordium.html>。

## Related

- [文档中心](README.md)
- [GitHub 阅读指南](how-to-read-github.md)
- [V6 设计文档](design/2026-07-07-v6-design.md)
