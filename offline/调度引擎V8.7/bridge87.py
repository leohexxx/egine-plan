"""Shared, read-only V8.6 imports. No monkey patches or runtime files in frozen code."""
import sys
from pathlib import Path
HOME=Path(__file__).resolve().parent
OLD=HOME.parent/'调度引擎V8.6'
sys.path.insert(0,str(OLD))
import engine86
from engine86 import v
