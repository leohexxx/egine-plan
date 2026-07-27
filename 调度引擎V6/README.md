# 旧包名兼容入口

这个目录只用于兼容以前的中文导入路径和运行命令：

```python
from 调度引擎V6.models import Project
```

```bash
python -m 调度引擎V6 --help
```

新代码推荐使用 `engine_plan`。真正的程序实现均位于 [`engine_plan/`](../engine_plan/)。
