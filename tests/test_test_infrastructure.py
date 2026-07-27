"""测试运行器与脚本导入的回归测试。"""

import importlib
import sys


def test_importing_qa_script_does_not_replace_stdout():
    """pytest 导入 QA 脚本时不能替换或关闭自己的捕获流。"""
    original_stdout = sys.stdout

    importlib.import_module("调度引擎V6.qa_test")

    assert sys.stdout is original_stdout
