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


def test_多面向分次檢索以RRF融合(monkeypatch):
    """跨子查詢用 RRF 融合：同時被多個面向撈到的 chunk 排前，而非比原始分數。"""
    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        if qs[0] == "資格":
            return [hit("1", 0.9), hit("2", 0.5)]
        return [hit("2", 0.7), hit("3", 0.8)]  # 2 重複出現、3 是新面向命中

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [
            call("search_law", {"query": "資格"}, "a"),
            call("search_law", {"query": "應備文件"}, "b"),
        ]},
    ))
    result = agentic.agentic_research("問題", ["備援查詢"])
    # 2 出現在兩個子查詢（1/62 + 1/61）故排第一；1 與 3 各只出現一次，
    # 1 的名次較前（rank1 vs rank2）故勝出——全程不比原始重排分數
    assert [h.chunk.id for h in result.hits] == ["2", "1", "3"]
    assert len({h.chunk.id for h in result.hits}) == 3  # 去重


def test_每次檢索以子查詢重排而非原始問題(monkeypatch):
    """回歸：用完整原始問題重排會讓單面向的精準段落被擠掉（實測 bug）。"""
    seen = []

    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        seen.append((qs[0], rerank_query))
        return [hit(qs[0], 0.9)]

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [call("search_law", {"query": "應備文件"})]},
    ))
    agentic.agentic_research("很長的多面向原始問題：加碼怎麼算？要什麼文件？能領多少？", ["備援"])
    assert seen == [("應備文件", "應備文件")]  # rerank_query 必須是子查詢本身


def test_結果按子查詢分組(monkeypatch):
    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        return [hit(f"{qs[0]}-1", 0.9)]

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [
            call("search_law", {"query": "加碼"}, "a"),
            call("search_law", {"query": "文件"}, "b"),
        ]},
    ))
    result = agentic.agentic_research("問題", ["備援"])
    assert dict(result.groups) == {"加碼": ["加碼-1"], "文件": ["文件-1"]}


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
    assert result.calls.count("search_law") <= agentic.MAX_SEARCHES
    assert result.steps <= agentic.MAX_STEPS


def test_未知工具回錯誤不拋例外():
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("nonexistent", {}, ctx))
    assert "error" in out


def test_開關預設關閉(monkeypatch):
    monkeypatch.delenv("RENT_RAG_AGENTIC", raising=False)
    assert agentic.agentic_enabled() is False
    monkeypatch.setenv("RENT_RAG_AGENTIC", "1")
    assert agentic.agentic_enabled() is True


def test_無效topic型別退回全語料而非整次失敗(monkeypatch):
    """回歸：對 dict 做 in 會因 list 不可雜湊而拋錯，被接成工具錯誤、整次檢索落空。"""
    seen = []

    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        seen.append(topic)
        return [hit("1", 0.9)]

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("search_law", {"query": "資格", "topic": ["rent"]}, ctx))
    assert "error" not in out and seen == [None]  # 退回全語料


# ---------- 規則查詢工具（參數不得是使用者屬性） ----------

def test_規則工具參數皆為查表條件():
    """介面層的保證：工具 schema 裡不能出現任何使用者屬性欄位，
    否則模型又會為了湊必填參數而捏造使用者事實。"""
    user_attributes = {
        "married", "newlywed", "age", "owns_home", "housing_legal",
        "other_housing_subsidy", "monthly_income_total", "income_below_threshold",
        "household_size", "disadvantage", "social_disadvantage",
    }
    for spec in tools.TOOL_SPECS:
        params = set(spec["function"]["parameters"].get("properties", {}))
        leaked = params & user_attributes
        assert not leaked, f"{spec['function']['name']} 的參數含使用者屬性：{leaked}"


def test_金額上限查詢的乘法由工具完成():
    """模型不得自己做乘法——它自己算的數字會被生成端出處核對擋下。"""
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch(
        "get_amount_limit",
        {"county": "新北市", "level": 3, "district": "板橋區", "bonus_category": "single_youth"},
        ctx,
    ))
    assert out["base_amount"] == 2400 and out["multiplier"] == 1.2
    assert out["amount_with_bonus"] == 2880
    assert ctx.rule_facts and "2,880" in ctx.rule_facts[0]
    # 編號跟著規則表：模型照這句話標出處，寫錯會引到評點表
    assert "2,400 元（附表五）" in ctx.rule_facts[0] and "2,880 元（附表六）" in ctx.rule_facts[0]


def test_省略級距時回傳全部三級():
    """只回單級會誘使模型把該級講成「上限」，省略 level 應回整張級距表。"""
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch(
        "get_amount_limit", {"county": "臺北市", "bonus_category": "single_youth"}, ctx))
    assert out["base_amounts"] == {"level_1": 8000, "level_2": 5000, "level_3": 3000}
    assert out["amounts_with_bonus"] == {"level_1": 9600, "level_2": 6000, "level_3": 3600}
    assert ctx.rule_facts and "8,000／5,000／3,000" in ctx.rule_facts[0]
    assert "9,600／6,000／3,600" in ctx.rule_facts[0]


def test_分區縣市未指定行政區時要求補齊():
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("get_amount_limit", {"county": "新北市", "level": 3}, ctx))
    assert out.get("missing_fields") == ["district"] and ctx.rule_facts == []


def test_育兒加碼缺子女數時要求補齊():
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("get_bonus_multiplier", {"category": "child_before_115"}, ctx))
    assert out.get("missing_fields") == ["num_children"]


def test_所得基準查詢():
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch(
        "get_income_threshold", {"county": "臺北市", "household_type": "married_or_child"}, ctx))
    assert out["threshold"] == 72604
    assert ctx.rule_facts[0].endswith("元（附表一）")


def test_日誌只寫工具名稱_不寫查詢內容(monkeypatch, caplog):
    def broken(args, ctx):
        raise ValueError(args["query"])

    asked = {"query": "月薪 38765 元 租金補貼"}
    monkeypatch.setattr(tools, "retrieve_multi", lambda *a, **k: [hit("1", 0.9)])
    monkeypatch.setitem(tools._HANDLERS, "broken", broken)
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [
            call("search_law", asked, "a"),
            call("search_law", asked, "b"),                       # 重複的呼叫
            call("search_law", {"query": "月薪 38765 元"}, "c"),  # 沒有帶來新段落
            call("broken", asked, "d"),
            call("月薪38765元試算", {}, "e"),                     # 模型編的工具
            call("月薪38765元試算", {}, "f"),
        ]},
        {"role": "assistant", "content": "使用者月薪 38765 元，我查完了"},
    ))
    with caplog.at_level("INFO"):
        agentic.agentic_research("我月薪 38765 元，能申請嗎？", ["備援查詢"])
    for shown in ("search_law", "重複", "新資料", "ValueError", "不存在的工具", "自主停止"):
        assert shown in caplog.text
    assert "38765" not in caplog.text
