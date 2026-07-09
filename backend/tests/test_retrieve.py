"""RAG 檢索測試（使用 mock 嵌入/重排，建入暫時的 Qdrant 本地庫）。"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("QDRANT_PATH", tempfile.mkdtemp(prefix="qdrant_test_"))

import pytest  # noqa: E402

from app.chat.embed import get_embedder  # noqa: E402
from app.chat.parse import build_chunks  # noqa: E402
from app.chat.retrieve import retrieve  # noqa: E402
from app.chat.store import build_collection, get_client  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _index():
    chunks = build_chunks()
    embeddings = get_embedder().embed([c.text for c in chunks])
    build_collection(get_client(), chunks, embeddings)
    yield


def test_chunks_built_from_all_laws():
    chunks = build_chunks()
    assert len(chunks) > 100
    names = {c.law_name for c in chunks}
    assert "土地法" in names and "民法（債編·租賃）" in names


def test_deposit_query_hits_two_months_rule():
    hits = retrieve("押金最多可以收幾個月", n=5)
    assert hits
    text = " ".join(h.chunk.text for h in hits)
    assert "二個月" in text  # 土地法99/租賃條例7/定型化契約 皆規範二個月


def test_results_carry_source_and_metadata():
    hits = retrieve("租金補貼申請資格", n=3)
    assert hits
    for h in hits:
        assert h.chunk.source_url.startswith("http")
        assert h.chunk.law_name and h.chunk.ref


def test_ranked_by_descending_score():
    hits = retrieve("租賃契約 修繕", n=5)
    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)
