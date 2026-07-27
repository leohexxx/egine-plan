# 项目结构参考

调度引擎目前采用单个 Python 包加独立测试目录的结构。源码暂时保留在仓库根目录，以兼容现有 `调度引擎V6.*` 导入路径。

## 目录

```text
egine-plan/
├─ __init__.py / __main__.py
├─ run.py / run_min_people.py / serve.py
├─ models.py / config.py / working_hours.yaml
├─ orchestrator.py / ga.py / decoder.py / fitness.py
├─ reader.py / writer.py
├─ tests/
├─ docs/
├─ .github/workflows/
└─ gantt_jordium.html / *.js / *.css
```

## 入口文件

| 文件 | 用途 |
|---|---|
| `__main__.py` | 完整命令行入口，提供 `min_time`、`min_people`、`both` 和 `interactive` 模式 |
| `run.py` | 最短工期流程入口 |
| `run_min_people.py` | 最少人员流程入口 |
| `serve.py` | 本地甘特图静态文件服务 |
| `interactive.py` | 交互菜单、运行历史、结果输出和工作日历配置 |

## 核心调度模块

| 模块 | 职责 |
|---|---|
| `orchestrator.py` | 组织数据、求解模式、缓存、瓶颈分析和输出流程 |
| `ga.py` | 遗传算法种群、交叉、变异、并行评估和回退 |
| `decoder.py` | 把工序顺序解码为满足资源与依赖约束的排程 |
| `fitness.py` | 计算工期、资源、跨日和区域等适应度指标 |
| `min_people_solver.py` | 在目标工期下搜索各工种最少人数 |
| `force_scheduler.py` | 三班倒和强制目标工期求解 |
| `dag.py` | 构建依赖图、检测环和计算关键路径 |
| `working_calendar.py` | 工作时段、休息日、加班与日期换算 |

## 数据与输出

| 模块 | 职责 |
|---|---|
| `models.py` | 项目、工序、人员、分配和排程结果数据模型 |
| `reader.py` | 读取项目、人员和工作日历配置 |
| `writer.py` | 输出 Excel 和甘特图 JSON |
| `working_hours.yaml` | 默认工作日历与加班阈值 |
| `validate_results.py` | 校验排程约束和输出结果 |
| `bottleneck.py` | 资源与依赖瓶颈分析 |
| `cert_recommend.py` / `recommend.py` | 持证与人员推荐 |

## 测试

`tests/` 使用 pytest，覆盖：

- DAG 构建、环检测、拓扑排序和关键路径。
- 解码器、人员池、工种标准化和利用率。
- 遗传算法初始化、交叉变异、并行评估和串行回退。
- 工作日历的工作时间判断、推进和累计。
- 适应度、资源曲线和区域惩罚。
- QA 脚本导入和测试基础设施。

运行：

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## 文档和前端资源

- `docs/design/`：设计与架构。
- `docs/deployment/`：部署方案。
- `docs/reports/`：带日期语境的 QA、UX 和审查报告。
- `docs/versions/`：版本、标签和分支关系。
- `gantt_jordium.html`、`jordium-gantt-vue3.*`、`vue.esm-browser.prod.js`：甘特图展示资源。

## 为什么暂时不建立 `src/` 目录

当前代码和测试使用 `from 调度引擎V6...` 导入。把源码直接移动到 `src/` 会同时影响入口、测试、运行方式和用户已有脚本。

本次整理优先解决 GitHub 可读性，因此只移动文档和 IDE 元数据。将源码改造成标准安装包应作为独立重构任务，配套完成包名、构建配置、导入兼容和回归测试。

## Related

- [文档中心](README.md)
- [GitHub 阅读指南](how-to-read-github.md)
- [V6 设计文档](design/2026-07-07-v6-design.md)
