"""测试运行器与脚本导入的回归测试。"""

import importlib
import sys
from pathlib import Path

import engine_plan


def test_importing_qa_script_does_not_replace_stdout():
    """pytest 导入 QA 脚本时不能替换或关闭自己的捕获流。"""
    original_stdout = sys.stdout

    importlib.import_module("tools.qa_test")

    assert sys.stdout is original_stdout


def test_package_version_matches_version_file():
    """包版本必须与仓库 VERSION 保持一致。"""
    version_file = Path(__file__).resolve().parent.parent / "VERSION"

    assert engine_plan.__version__ == version_file.read_text(encoding="utf-8").strip()


def test_legacy_chinese_package_import_maps_to_engine_plan():
    """旧中文包名继续指向同一份模块实现。"""
    legacy_models = importlib.import_module("调度引擎V6.models")
    canonical_models = importlib.import_module("engine_plan.models")

    assert legacy_models is canonical_models
