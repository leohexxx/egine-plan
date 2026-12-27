"""共享只读的冻结版本。"""
from pathlib import Path
import sys
HOME=Path(__file__).resolve().parent
OLD=HOME.parent/'调度引擎V8.7'
E=HOME/'evidence'
sys.path.insert(0,str(OLD))
from bridge87 import v,engine86 as e
