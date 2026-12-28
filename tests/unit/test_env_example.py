"""backend/.env.example 要和程式讀的環境變數一致，而且照抄就能用。"""

import os
import re
from pathlib import Path

from app.envfile import load_env

BACKEND = Path(__file__).resolve().parents[2] / "backend"
EXAMPLE = BACKEND / ".env.example"


def _read_by_the_backend():
    names = set()
    for path in (BACKEND / "app").rglob("*.py"):
        names |= set(re.findall(r'environ(?:\.get\(|\[)"(\w+)"', path.read_text(encoding="utf-8")))
    return names


def test_lists_exactly_the_variables_the_backend_reads():
    listed = re.findall(r"^(?:# )?([A-Z][A-Z_]+)=", EXAMPLE.read_text(encoding="utf-8"), re.M)
    assert len(listed) == len(set(listed))
    assert set(listed) == _read_by_the_backend()


def test_a_plain_copy_needs_no_other_service(monkeypatch):
    # 照抄之後就要連嵌入或 Qdrant 服務的話，沒有那些服務的人問什麼都會檢索失敗
    environ = {}
    monkeypatch.setattr(os, "environ", environ)
    load_env(EXAMPLE)
    assert environ.keys() == {"RENT_LLM_BASE_URL", "RENT_LLM_MODEL"}
