# 智能调度引擎

> 当前程序版本：**V7.0.1** · 默认分支：**`master`** · 本分支本地测试：**98 passed**

这是调度引擎的主仓库。首页只保留运行入口、版本入口和文档导航；设计文档与历史报告统一放在 [`docs/`](docs/README.md)。

## 先看这里

| 你想做什么 | 正确入口 |
|---|---|
| 查看当前稳定代码 | [`master`](https://github.com/leohexxx/egine-plan/tree/master) |
| 下载当前推荐版本 | [`v7.0.1 Release`](https://github.com/leohexxx/egine-plan/releases/tag/v7.0.1) |
| 下载其他历史版本 | [Releases](https://github.com/leohexxx/egine-plan/releases) |
| 理解分支、标签和版本号 | [How to 正确查看 GitHub 中的版本和目录](docs/how-to-read-github.md) |
| 查找设计文档和历史报告 | [文档中心](docs/README.md) |
| 查看完整版本变化 | [CHANGELOG.md](CHANGELOG.md) |

日常查看和继续开发请使用 `master`。旧的 `main` 是仓库创建时留下的占位分支，不包含完整项目代码。

## 为什么文件右侧的“版本号”看起来不一致

GitHub 文件列表右侧显示的是**该文件最后一次被修改时的提交标题**，不是该文件所属版本。

例如，某个文件右侧显示“V6 原始代码基线”，只说明它从 V6 之后没有再次修改；它仍然存在于当前 V7.0.1 代码中。`VERSION` 文件记录程序版本，Tags 和 Releases 保存可下载的历史快照。仅整理文档时，`master` 可以出现新的文档提交，但程序版本仍保持 V7.0.1。

详细图解和操作步骤见 [GitHub 阅读指南](docs/how-to-read-github.md)。

## 仓库结构

```text
egine-plan/
├─ README.md / VERSION / CHANGELOG.md   项目与版本入口
├─ engine_plan/                         可运行的调度引擎 Python 包
├─ 调度引擎V6/                           旧中文包名兼容入口
├─ tools/                               诊断、数据生成和本地预览工具
├─ web/                                 甘特图页面及前端资源
├─ config/                              工作日历等配置
├─ tests/                               pytest 自动测试
├─ docs/
│  ├─ design/                           设计文档
│  ├─ deployment/                       部署方案
│  ├─ reports/                          QA、UX 与审查报告
│  └─ versions/                         版本关系说明
└─ .github/workflows/                   GitHub Actions
```

首页不再平铺几十个 Python 文件。程序源码统一从 [`engine_plan/`](engine_plan/) 进入，辅助脚本、页面资源和配置各自归档。模块职责见 [项目结构参考](docs/project-structure.md)。

## 应该选择哪个版本

| 版本 | 用途 | GitHub 入口 |
|---|---|---|
| **V7.0.1** | 当前推荐版；包含 V7 体验优化、GA 并行修复和跨平台 CI | [`v7.0.1`](https://github.com/leohexxx/egine-plan/releases/tag/v7.0.1) |
| **V7.0.0** | V7 首个版本；完成 14/15 项 UX 优化 | [`v7.0.0`](https://github.com/leohexxx/egine-plan/releases/tag/v7.0.0) |
| **V6.1.0** | V6 稳定版；包含工程化、业务逻辑和随机交叉测试修复 | [`v6.1.0`](https://github.com/leohexxx/egine-plan/releases/tag/v6.1.0) |
| **V6.0.0** | V6 原始代码基线 | [`v6.0.0`](https://github.com/leohexxx/egine-plan/releases/tag/v6.0.0) |
| **V5.0.0** | V5 历史源码快照和设计文档 | [`v5.0.0`](https://github.com/leohexxx/egine-plan/releases/tag/v5.0.0) / [`archive/v5`](https://github.com/leohexxx/egine-plan/tree/archive/v5) |

V1–V4 的独立源码快照目前不在本机目录中，因此没有伪造对应的代码包。它们的功能演进记录保留在 V5 设计文档和下方版本历史中。

## 版本历史

| 版本 | 核心内容 |
|---|---|
| **V1** | 两级遗传算法、SGS 解码器、双模式、全局 DAG、排程与甘特图输出 |
| **V2** | 拓扑缓存、历史最优排列缓存、相似事件种子匹配 |
| **V3** | 实名人员模型、人员资源池、多工种和跨区域熟悉度 |
| **V4** | 工作日历、全局并行解码、瓶颈分析、人员推荐和甘特图适配 |
| **V5** | 正确性修复、数据重算、性能优化、双逻辑交互和持证推荐 |
| **V6** | DAG/依赖/人员冲突修复，工程化与业务规则稳定化 |
| **V7** | 交互体验优化、GA 并行演化修复和 Ubuntu/Windows 自动测试 |

## 分支说明

- `master`：当前稳定开发分支，也是默认入口。
- `archive/v5`：只读的 V5 历史快照，不用于继续开发。
- `main`：旧占位分支，暂时保留，避免直接删除历史引用。
- `codex/review-ci-fixes`：已合并的修复分支，仅用于保留 PR #1 的审查记录。

## 当前验证状态

- 本功能分支本地测试：`98 passed`
- `master` GitHub Actions：Ubuntu / Windows × Python 3.11 / 3.13 全部通过
- PR #1：已合并到 `master`

## 本地安装与验证

```bash
python -m pip install -r requirements-dev.txt
python -m engine_plan --help
python -m pytest -q
```

运行命令、模块职责和配置入口统一收录在 [文档中心](docs/README.md)。

## 交互式方案中心

启动交互模式后选择 `[9] 方案中心`。系统会在让用户选择之前计算并保存：

1. 只给定现有人员时的最短工期；
2. 工期固定但人员不足时，各工种建议增加的人数；
3. 人员固定时，目标工期需要延长的工作小时；
4. 用户允许加班时，按各工种填写的每日上限（8–12 小时）生成并复核候选排程。

同一组预计算结果被选择时不会再次运行算法。工序人员公式按实际人数和工种精确执行，例如“2 名电工 + 1 名钳工、工时 2 小时”表示三人同时工作满 2 小时。厂部熟悉度只用于同等可行人员之间的优先排程，不按系数折算工期、产能或人数；人员核算始终按实际人数。工具、安全措施、危险源、动火和检查人员只随结果记录，不参与排程约束。

## 版本规则

- 主版本 `V7 → V8`：不兼容或大范围能力升级。
- 次版本 `V7.0 → V7.1`：兼容的新功能或明显增强。
- 修订版本 `V7.0.0 → V7.0.1`：缺陷修复、测试和发布基础设施改进。

每个正式版本同时提供 Git 标签和 GitHub Release，下载旧版本时无需再从提交记录中查找。
