"""智能调度引擎的公开 Python 包。"""

from pathlib import Path


def _read_version() -> str:
    version_file = Path(__file__).resolve().parent.parent / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "7.0.1"


__version__ = _read_version()
