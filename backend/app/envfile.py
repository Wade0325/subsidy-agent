"""極簡 .env 載入器（避免為此新增 python-dotenv 相依）。

規則：
- 讀 backend/.env（不存在就靜默略過）
- 僅填入「尚未設定」的變數（shell export 優先於 .env）
- 空值與註解行跳過；值兩側的引號會去除
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def load_env(path: Path | None = None) -> None:
    env_path = path or ENV_PATH
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
