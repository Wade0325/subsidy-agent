"""規則資料載入器：讀取版本化 YAML → 驗證為 RuleSet。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from app.schemas.rules import RuleSet

RULES_DIR = Path(__file__).parent / "rules"


def load_ruleset(version: str) -> RuleSet:
    """載入指定版本的規則集（如 '2026-12-30'）。"""
    path = RULES_DIR / f"v{version}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"找不到規則版本檔：{path.name}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return RuleSet.model_validate(data)


def available_versions() -> list[str]:
    return sorted(
        p.stem[1:] for p in RULES_DIR.glob("v*.yaml")
    )


@lru_cache(maxsize=8)
def latest_ruleset() -> RuleSet:
    """載入最新規則版本（依檔名排序取最大者）。"""
    versions = available_versions()
    if not versions:
        raise FileNotFoundError("calc/rules/ 中沒有任何規則版本檔")
    return load_ruleset(versions[-1])
