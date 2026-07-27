# 辅助工具

这里存放诊断、验证、数据生成和本地预览脚本，不属于 `engine_plan` 的公共接口。

常用命令：

```bash
python tools/run.py 项目.xlsx 人员.xlsx
python tools/run_min_people.py
python tools/serve.py
python tools/gen_tiny_data.py
```

自动回归测试统一从仓库根目录运行：

```bash
python -m pytest -q
```

部分验证脚本依赖未提交到 Git 的 Excel 测试数据；缺少对应文件时不会影响 pytest 自动测试。
