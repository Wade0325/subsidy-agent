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


def test_低於相關性門檻一律過濾(monkeypatch):
    """離題問題防護：重排分數全低於門檻時回空，不硬湊 top-n。"""

    class GarbageReranker:
        name = "stub-garbage"

        def rerank(self, query, docs):
            return [1.7e-05] * len(docs)  # 真模型對無關文本的典型分數

    monkeypatch.setattr("app.chat.retrieve.get_reranker", lambda: GarbageReranker())
    assert retrieve("python跟java的差異?") == []


def test_門檻可由環境變數調整(monkeypatch):
    class FixedReranker:
        name = "stub-fixed"

        def rerank(self, query, docs):
            return [0.5] * len(docs)

    monkeypatch.setattr("app.chat.retrieve.get_reranker", lambda: FixedReranker())
    monkeypatch.setenv("RENT_RERANK_MIN_SCORE", "0.9")
    assert retrieve("押金上限") == []  # 門檻拉高到 0.9 → 0.5 全被濾掉
    monkeypatch.setenv("RENT_RERANK_MIN_SCORE", "0.1")
    assert retrieve("押金上限")  # 門檻降回 → 有結果


def test_附表語料涵蓋加碼與級距_bug回歸_65歲弱勢加碼答不出():
    """附表一/四/五 必須在語料中，否則「弱勢加碼多少」「各縣市補多少」類問題
    會因語料不含答案而由 LLM 拼湊出錯誤回答。"""
    chunks = build_chunks()
    tables = {c.ref: c.text for c in chunks if c.ref.startswith("附表")}
    assert set(tables) >= {"附表一", "附表四", "附表五"}
    assert "社會弱勢：一點二倍" in tables["附表五"]
    assert "擇高補貼" in tables["附表五"]
    assert "未具有經濟或社會弱勢身分者" in tables["附表四"]  # 第三級條件
    assert "八千元" in tables["附表四"]  # 臺北市第一級
