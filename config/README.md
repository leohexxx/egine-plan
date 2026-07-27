# 配置

- `working_hours.yaml`：默认工作时段、休息日和加班阈值。

运行时可以通过命令行指定配置：

```bash
python -m engine_plan 项目.xlsx --workers 人员.xlsx --calendar-config config/working_hours.yaml
```
