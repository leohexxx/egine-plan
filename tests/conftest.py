"""
pytest 测试配置 — conftest.py

提供共享的 fixture 和 path 配置。
"""
import importlib.util
import sys
from pathlib import Path

# GitHub Actions 会把仓库检出到 egine-plan 等目录，而源码使用固定包名
# “调度引擎V6”。显式把仓库根目录注册为该包，避免测试依赖克隆目录名。
PACKAGE_NAME = "调度引擎V6"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

if PACKAGE_NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        PACKAGE_NAME,
        PROJECT_ROOT / "__init__.py",
        submodule_search_locations=[str(PROJECT_ROOT)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法从 {PROJECT_ROOT} 加载 {PACKAGE_NAME} 包")
    package = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE_NAME] = package
    spec.loader.exec_module(package)
