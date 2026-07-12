"""
pytest 测试配置 — conftest.py

提供共享的 fixture 和 path 配置。
"""
import sys
from pathlib import Path

# 将项目根目录加入 sys.path，使 from 调度引擎V6.xxx import yyy 可用
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
