"""Locate the frozen V8 engine, which itself imports the adjacent V7 R4 rules."""
import sys
from pathlib import Path

HOME=Path(__file__).resolve().parent
V8=HOME.parent/'调度引擎V8'
if not (V8/'hybrid.py').is_file():
    raise RuntimeError("请保留同级的调度引擎V8和调度引擎V7")
sys.path.insert(0,str(V8))
import boot
if boot.ROOT!=V8:raise RuntimeError("已加载的排程模块指向其他版本")
sys.path.insert(0,str(HOME))
