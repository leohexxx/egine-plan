"""Load the frozen neighbouring engines. No writes to their folders."""
from pathlib import Path
import sys

HOME=Path(__file__).resolve().parent
V81=HOME.parent/'调度引擎V8.1'
V8=HOME.parent/'调度引擎V8'
V7=HOME.parent/'调度引擎V7'
sys.path.insert(0,str(V81))
import v81base
if v81base.HOME!=V81:raise RuntimeError('V8.1 路径不符')
sys.path.insert(0,str(HOME))
