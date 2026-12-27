"""Replay on the immutable V7 at launch when the sibling checkout has since changed."""
import boot,sys,hashlib,json
from pathlib import Path

def activate():
    root=boot.ROOT
    p=root/'frozen'/boot.V7.name
    if not p.exists():return
    required=json.loads((root/'evidence/protocol.json').read_bytes())['engine_manifest']
    if hashlib.sha256((p/'results/manifest.sha256').read_bytes()).hexdigest()!=required:
        raise ValueError("V7 基线版本不一致")
    if any(k=="planner" or k.startswith("planner.") for k in sys.modules):
        raise RuntimeError("应先选择复核版本，再加载求解器")
    boot.V7=p
    sys.path.insert(0,str(p))
activate()
