"""各方案版本化規則表載入器。

規則表放 schemes/rules/，檔名帶方案前綴（如 pioneer-v2026-07-27.yaml），
與 calc/rules/ 的租補規則表目錄分開——calc/loader.py 的 glob（v*.yaml）
掃不到這裡，互不干擾。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel

RULES_DIR = Path(__file__).resolve().parent / "rules"

M = TypeVar("M", bound=BaseModel)


@lru_cache(maxsize=8)
def load_scheme_rules(scheme_id: str, model: type[M]) -> M:
    """讀取該方案最新版規則表（檔名排序最大者）並以 Pydantic 驗證。"""
    paths = sorted(RULES_DIR.glob(f"{scheme_id}-v*.yaml"))
    if not paths:
        raise FileNotFoundError(f"找不到方案 {scheme_id} 的規則表（calc/schemes/rules/）")
    data = yaml.safe_load(paths[-1].read_text(encoding="utf-8"))
    return model.model_validate(data)
