"""旧中文包名的兼容入口。

新代码应使用 ``engine_plan``。这里保留原有导入路径，避免已有脚本立即失效。
"""

from importlib import import_module
import sys

from engine_plan import __version__

_MODULES = (
    "bottleneck",
    "cache",
    "cert_recommend",
    "config",
    "dag",
    "decoder",
    "fitness",
    "force_scheduler",
    "ga",
    "interactive",
    "log_utils",
    "min_people_solver",
    "models",
    "orchestrator",
    "reader",
    "recommend",
    "working_calendar",
    "writer",
)

for _name in _MODULES:
    _module = import_module(f"engine_plan.{_name}")
    sys.modules[f"{__name__}.{_name}"] = _module
    globals()[_name] = _module

__all__ = ["__version__", *_MODULES]
