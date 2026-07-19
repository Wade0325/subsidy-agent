"""Agentic RAG tool-calling 迴圈測試（monkeypatch 檢索與 LLM，不打真 API）。"""

from __future__ import annotations

import json

import app.chat.agentic as agentic
import app.chat.tools as tools
from app.chat.models import Chunk, RetrievedChunk


def hit(cid: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=cid, law_name="測試法", ref=f"第{cid}條", text=f"內容{cid}",
            source_url="http://x", revised="現行", status="current", topic="rent",
        ),
        score=score,
    )


def call(name: str, args: dict, cid: str = "c1") -> dict:
    return {"id": cid, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def scripted(*replies: dict):
    """依序回傳預錄的 assistant 訊息；用完後回傳「不再呼叫工具」代表自主停止。"""
    seq = list(replies)

    def _fake(messages, tool_specs, **_):
        return seq.pop(0) if seq else {"role": "assistant", "content": "研究完成"}

    return _fake


def test_agent_自主決定查詢並在不呼叫工具時停止(monkeypatch):
    queries: list[tuple[str, str | None]] = []

    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        queries.append((qs[0], topic))
        return [hit(qs[0], 0.9)]

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [call("search_law", {"query": "資格", "topic": "rent"})]},
    ))
    result = agentic.agentic_research("問題", ["備援查詢"])
    assert queries == [("資格", "rent")]
    assert [h.chunk.id for h in result.hits] == ["資格"]
    assert result.calls == ["search_law"]
    assert result.steps == 2  # 第二步模型不再要工具 → 自主停止


def test_多面向分次檢索並跨呼叫合併去重(monkeypatch):
    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        if qs[0] == "資格":
            return [hit("1", 0.9), hit("2", 0.5)]
        return [hit("2", 0.7), hit("3", 0.8)]  # 2 重複（取高分）、3 是新面向命中

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [
            call("search_law", {"query": "資格"}, "a"),
            call("search_law", {"query": "應備文件"}, "b"),
        ]},
    ))
    result = agentic.agentic_research("問題", ["備援查詢"])
    by_id = {h.chunk.id: h.score for h in result.hits}
    assert by_id == {"1": 0.9, "3": 0.8, "2": 0.7}  # 去重且 2 取較高分
    assert [h.chunk.id for h in result.hits] == ["1", "3", "2"]  # 依分數排序


def test_未設LLM時退回一次性檢索(monkeypatch):
    monkeypatch.setattr(agentic, "chat_completion_tools", lambda *a, **k: None)
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [hit("1", 0.9)])
    result = agentic.agentic_research("問題", ["備援查詢"])
    assert [h.chunk.id for h in result.hits] == ["1"] and result.calls == []


def test_工具例外不中斷迴圈(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("rerank 服務故障")

    monkeypatch.setattr(tools, "retrieve_multi", boom)
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [hit("fallback", 0.5)])
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [call("search_law", {"query": "資格"})]},
    ))
    result = agentic.agentic_research("問題", ["備援查詢"])
    assert [h.chunk.id for h in result.hits] == ["fallback"]  # 不拋錯、退回備援檢索


def test_工具呼叫次數上限(monkeypatch):
    monkeypatch.setattr(tools, "retrieve_multi", lambda qs, **k: [hit(qs[0], 0.9)])

    def always_search(messages, tool_specs, **_):
        n = len(messages)
        return {"role": "assistant",
                "tool_calls": [call("search_law", {"query": f"q{n}"}, f"id{n}")]}

    monkeypatch.setattr(agentic, "chat_completion_tools", always_search)
    result = agentic.agentic_research("問題", ["備援查詢"])
    assert len(result.calls) <= agentic.MAX_TOOL_CALLS
    assert result.steps <= agentic.MAX_STEPS


def test_試算工具欄位不足回報缺欄而非臆造(monkeypatch):
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("estimate_subsidy", {"county": "臺北市"}, ctx, "問題"))
    assert "missing_fields" in out and "age" in out["missing_fields"]
    assert ctx.notes == []  # 沒算出來就不該留下試算脈絡


def test_未知工具回錯誤不拋例外():
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("nonexistent", {}, ctx, "問題"))
    assert "error" in out


def test_開關預設關閉(monkeypatch):
    monkeypatch.delenv("RENT_RAG_AGENTIC", raising=False)
    assert agentic.agentic_enabled() is False
    monkeypatch.setenv("RENT_RAG_AGENTIC", "1")
    assert agentic.agentic_enabled() is True
