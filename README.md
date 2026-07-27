# 智能调度引擎

这是调度引擎的主仓库。为了避免在分支、提交记录和旧目录之间迷路，版本入口统一整理在本页。

## 从这里开始

- **当前推荐版本：[`v7.0.1`](https://github.com/leohexxx/egine-plan/releases/tag/v7.0.1)**
- **当前稳定代码：[`master`](https://github.com/leohexxx/egine-plan/tree/master)**
- **全部可下载版本：[Releases](https://github.com/leohexxx/egine-plan/releases)**
- **完整变更记录：[CHANGELOG.md](CHANGELOG.md)**

日常查看和继续开发请使用 `master`。旧的 `main` 只是仓库创建时留下的占位分支，不包含完整项目代码。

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

- 本地测试：`77 passed`
- GitHub Actions：Ubuntu / Windows × Python 3.11 / 3.13 全部通过
- PR #1：已合并到 `master`

## 本地验证

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## 版本规则

- 主版本 `V7 → V8`：不兼容或大范围能力升级。
- 次版本 `V7.0 → V7.1`：兼容的新功能或明显增强。
- 修订版本 `V7.0.0 → V7.0.1`：缺陷修复、测试和发布基础设施改进。

每个正式版本同时提供 Git 标签和 GitHub Release，下载旧版本时无需再从提交记录中查找。
