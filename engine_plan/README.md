# 调度引擎程序包

这里存放实际运行的 Python 代码。

- `__main__.py`：命令行入口，使用 `python -m engine_plan --help` 查看参数。
- `orchestrator.py`：组织完整调度流程。
- `ga.py`、`decoder.py`、`fitness.py`：遗传算法、排程解码和适应度计算。
- `models.py`、`reader.py`、`writer.py`：数据模型、输入和输出。
- `working_calendar.py`：工作时段和日期换算。
- `min_people_solver.py`、`force_scheduler.py`：最少人员和强制工期求解。
- `bottleneck.py`、`recommend.py`、`cert_recommend.py`：分析与推荐。

完整职责表见 [项目结构参考](../docs/project-structure.md)。
