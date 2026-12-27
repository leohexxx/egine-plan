"""Offline V7 benchmark paths. No changes to V7 or production records."""
import os,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
V7=ROOT.parent/'调度引擎V7'
if not (V7/'planner').is_dir():
    raise RuntimeError("请将调度算法对照与调度引擎V7放在同一目录")
sys.path.insert(0,str(V7))
# Give the new CLI precedence over V7/run.py; V7 is still the planner package.
sys.path.insert(0,str(ROOT))
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','BLIS_NUM_THREADS',
            'VECLIB_MAXIMUM_THREADS','NUMEXPR_NUM_THREADS','HIGHS_THREADS'):
    os.environ[k]='1'
sys.dont_write_bytecode=True
