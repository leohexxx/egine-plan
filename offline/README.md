# 定年修排程离线试验

本目录和仓库根目录已有的稳定程序相互独立。业务数据为合成样例，结果仅供试算。

- [调度引擎 V8](调度引擎V8/README.md) 提供独立的混合调度、跨版本历史复用、同条件对照、排班明细和验证脚本。先看[验收与选型](调度引擎V8/验收与选型.md)或下载目录后离线打开 [V8 验收报告](调度引擎V8/V8验收报告.html)。
- [第四轮复核](review-r4/README.md) 归档原版本的调整内容。独立保留的[第四轮快照](https://github.com/leohexxx/egine-plan/tree/codex/v7-r4-snapshot/offline)与[上一版](https://github.com/leohexxx/egine-plan/tree/codex/v7-offline-benchmark/offline)均可查阅。
- [调度引擎 V7](调度引擎V7/README.md) 保留现场规则四轮整改后的离线源码、数据模板、自动测试和历史验收档案。旧 results 是生成时的档案，需要复验时先在新副本运行。
- [算法对照](baseline/调度算法对照/算法选型结论.md) 包含同一台机器上的 306 次计时、逐次证据及 302 张可用班表。[复验入口](baseline/调度算法对照/README.md) 解释运行环境、调用和评分规则。
- [原始复验快照](baseline/调度引擎V7/README.md) 为计时开始时的冻结版本。完整保留它便于核对原表与后续版本差异。可按 baseline/交付清单.sha256 复核原交付文件。
