"""Frozen V8.8 code and its dependency chain are imported read-only."""
from pathlib import Path
import sys
HOME=Path(__file__).resolve().parent
OLD=HOME.parent/'调度引擎V8.8'
E=HOME/'evidence'
sys.path.insert(0,str(OLD))
from bridge88 import v,e
import upper88,lower88,priority88
