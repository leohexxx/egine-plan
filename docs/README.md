# 文档中心

这里是调度引擎的统一文档入口。所有内容都可以从仓库首页在两次点击内到达。

## 新用户先读

1. [How to 正确查看 GitHub 中的版本和目录](how-to-read-github.md)
2. [项目结构参考](project-structure.md)
3. [版本、标签与分支关系](versions/README.md)
4. [V6 设计文档](design/2026-07-07-v6-design.md)

## 设计与架构

- [V6 设计文档](design/2026-07-07-v6-design.md)：需求演进、数据格式、双轨工期体系、系统架构和测试结果。
- [项目结构参考](project-structure.md)：入口文件、核心模块、输入输出、测试和前端资源的职责。

## 使用与版本

- [How to 正确查看 GitHub 中的版本和目录](how-to-read-github.md)：解释 GitHub 文件列表、Tags、Releases 和提交历史。
- [版本、标签与分支关系](versions/README.md)：正式版本与提交的准确映射，以及 V1–V7 的保存范围。
- [仓库首页](../README.md)：当前推荐版本、测试状态和常用入口。
- [变更记录](../CHANGELOG.md)：各正式版本的功能变化。

## 部署

- [阿里云 ECS 远程执行方案](deployment/2026-07-10-aliyun-ecs.md)：云服务器选型、代码同步、数据流向和安全边界。

## QA、审查与历史报告

这些报告记录当时的检查结果。报告中的问题状态以文件日期为准，当前实现状态应结合代码、测试和 `CHANGELOG.md` 判断。

- [QA 全面检查报告](reports/QA检查报告.md)
- [UX 优化核查清单](reports/UX优化核查清单.md)
- [代码质量审查报告](reports/代码质量审查报告.md)
- [调度结果评估报告](reports/调度结果评估报告.md)
- [用户体验分析报告](reports/用户体验分析报告.md)
- [代码优化总结报告](reports/优化总结报告.md)
- [关键问题重构示例](reports/重构示例代码.md)

## 文档维护规则

- 当前入口和简短说明放在根目录 `README.md`。
- 版本变化写入根目录 `CHANGELOG.md`。
- 设计文档放入 `docs/design/`。
- 部署方案放入 `docs/deployment/`。
- 一次性 QA、UX、审查和总结报告放入 `docs/reports/`。
- 版本关系、分支用途和历史保存范围放入 `docs/versions/`。
- 不用 V5、V6、V7 文件夹复制整套源码；历史代码由 Git 标签和 GitHub Releases 保存。
