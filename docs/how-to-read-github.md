# How to 正确查看 GitHub 中的版本和目录

这份指南解决三个常见困惑：文件右侧为什么出现不同版本文字、目录为什么被压缩显示，以及应该到哪里下载指定版本。

## 1. 查看当前代码

打开仓库首页，确认左上角分支选择器显示 `master`：

<https://github.com/leohexxx/egine-plan/tree/master>

`master` 是当前稳定开发分支。页面顶部的提交标题表示这个分支最近发生了什么变化，不等于新的程序版本。

## 2. 查看当前程序版本

打开根目录 [`VERSION`](../VERSION)。它保存当前程序版本号：

```text
7.0.1
```

文档整理、CI 配置或 README 更新可以产生比 `v7.0.1` 更新的提交，但这些改动不会自动改变程序版本。

## 3. 下载指定版本

进入 [Releases](https://github.com/leohexxx/egine-plan/releases)，选择版本后下载 `Source code (zip)`：

- `v7.0.1`：当前推荐版本。
- `v7.0.0`：V7 首个正式版本。
- `v6.1.0`：V6 稳定版。
- `v6.0.0`：V6 原始代码基线。
- `v5.0.0`：V5 历史源码快照。
- `v6-review-baseline`：审查追溯里程碑，不是独立正式版本。

不要从 `main` 分支下载项目。它只是旧占位分支。

## 4. 理解文件右侧的提交文字

GitHub 文件列表的三列含义是：

| 位置 | 含义 |
|---|---|
| 左侧 | 文件或目录名称 |
| 中间 | 最后一次修改该文件的提交标题 |
| 右侧 | 最后一次修改距今多久 |

因此，一个当前仍在使用的文件可能显示“V6 原始代码基线”。这只表示它从 V6 起没有再次修改，不表示当前仓库退回了 V6。

点击中间的提交标题可以查看最后一次修改；打开文件后点击 `History` 可以查看它的完整修改历史。

## 5. 理解压缩目录

GitHub 会把“每一层都只有一个子目录”的路径压成一行：

```text
.github/workflows
docs/design
```

这只是页面展示优化，实际 Git 目录层级没有消失。点击路径即可进入最后一级目录。

## 6. 比较两个版本

使用 GitHub Compare：

<https://github.com/leohexxx/egine-plan/compare/v7.0.0...v7.0.1>

左侧是旧版本，右侧是新版本。页面会显示新增提交和文件差异。

## 验证

完成阅读后，你应该能分别回答：

1. 当前稳定代码在哪个分支：`master`。
2. 当前程序版本是什么：`7.0.1`。
3. 历史版本从哪里下载：GitHub Releases。
4. 文件右侧文字代表什么：该文件最后一次修改的提交。

## Troubleshooting

### 页面显示 `main`

用分支选择器切换到 `master`，或直接打开：

<https://github.com/leohexxx/egine-plan/tree/master>

### 找不到某个历史版本

先检查 [Releases](https://github.com/leohexxx/egine-plan/releases)，再检查仓库顶部的 `Tags`。V1–V4 没有独立源码快照，只保留功能演进说明。

### `master` 比最新 Tag 多几个提交

先查看这些提交是否仅修改 README、文档或 CI。只有程序行为发生变化并完成发布时，才需要增加版本号和创建新 Tag。

## Related

- [版本、标签与分支关系](versions/README.md)
- [项目结构参考](project-structure.md)
- [文档中心](README.md)
