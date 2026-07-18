"""Agentic RAG 迴圈測試（monkeypatch 檢索與 LLM 評估，不打真 API）。"""

from __future__ import annotations

import json

import app.chat.agentic as agentic
from app.chat.models import Chunk, RetrievedChunk


def hit(cid: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=cid, law_name="測試法", ref=f"第{cid}條", text=f"內容{cid}",
            source_url="http://x", revised="現行", status="current", topic="rent",
        ),
        score=score,
    )


def test_評估足夠即一輪結束(monkeypatch):
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [hit("1", 0.9)])
    monkeypatch.setattr(agentic, "chat_completion", lambda *a, **k: json.dumps({"sufficient": True}))
    hits, rounds = agentic.agentic_retrieve("問題", ["查詢"])
    assert rounds == 1 and [h.chunk.id for h in hits] == ["1"]


def test_不足時補檢索並以分數合併去重(monkeypatch):
    calls: list[list[str]] = []

    def fake_retrieve(queries, rerank_query=None, topic=None, n=6, **_):
        calls.append(list(queries))
        if len(calls) == 1:
            return [hit("1", 0.9), hit("2", 0.5)]
        return [hit("2", 0.7), hit("3", 0.8)]  # 2 重複（取高分）、3 是缺口新命中

    monkeypatch.setattr(agentic, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(
        agentic, "chat_completion",
        lambda *a, **k: json.dumps({"sufficient": False, "missing": "文件", "queries": ["應備文件"]}),
    )
    hits, rounds = agentic.agentic_retrieve("問題", ["查詢"])
    assert rounds == 2
    assert calls[1] == ["應備文件"]  # 第二輪用缺口導向查詢
    by_id = {h.chunk.id: h.score for h in hits}
    assert by_id == {"1": 0.9, "3": 0.8, "2": 0.7}  # 去重且 2 取較高分
    assert [h.chunk.id for h in hits] == ["1", "3", "2"]  # 依分數排序


def test_評估失敗退回一次性檢索(monkeypatch):
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [hit("1", 0.9)])
    monkeypatch.setattr(agentic, "chat_completion", lambda *a, **k: None)  # LLM 未設定
    hits, rounds = agentic.agentic_retrieve("問題", ["查詢"])
    assert rounds == 1 and len(hits) == 1


def test_首輪全空不再燒第二輪(monkeypatch):
    judged = []
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [])
    monkeypatch.setattr(agentic, "chat_completion", lambda *a, **k: judged.append(1))
    hits, rounds = agentic.agentic_retrieve("離題問題", ["查詢"])
    assert hits == [] and rounds == 1 and not judged  # 沒浪費評估呼叫


def test_開關預設關閉(monkeypatch):
    monkeypatch.delenv("RENT_RAG_AGENTIC", raising=False)
    assert agentic.agentic_enabled() is False
    monkeypatch.setenv("RENT_RAG_AGENTIC", "1")
    assert agentic.agentic_enabled() is True


def test_補檢索失敗沿用第一輪結果(monkeypatch):
    calls = []

    def fake_retrieve(queries, rerank_query=None, topic=None, n=6, **_):
        calls.append(1)
        if len(calls) == 1:
            return [hit("1", 0.9)]
        raise RuntimeError("rerank 服務故障")

    monkeypatch.setattr(agentic, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(
        agentic, "chat_completion",
        lambda *a, **k: json.dumps({"sufficient": False, "queries": ["補查"]}),
    )
    hits, rounds = agentic.agentic_retrieve("問題", ["查詢"])
    assert rounds == 1 and [h.chunk.id for h in hits] == ["1"]  # 不拋錯、保留第一輪
