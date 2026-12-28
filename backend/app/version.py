"""版本號：發布包由 tools/release_zip.py 寫進 backend/VERSION；直接從原始碼執行時是 dev。"""

from __future__ import annotations

from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parents[1] / "VERSION"


def read_version(path: Path = VERSION_FILE) -> str:
    try:
        return path.read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"
