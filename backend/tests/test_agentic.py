"""Agentic RAG tool-calling 迴圈測試（monkeypatch 檢索與 LLM，不打真 API）。"""

from __future__ import annotations

import pytest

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
    result = agentic.agentic_research("問題", ["備援查詢"], user_fields={})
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
    result = agentic.agentic_research("問題", ["備援查詢"], user_fields={})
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
    agentic.agentic_research("很長的多面向原始問題：加碼怎麼算？要什麼文件？能領多少？", ["備援"], user_fields={})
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
    result = agentic.agentic_research("問題", ["備援"], user_fields={})
    assert dict(result.groups) == {"加碼": ["加碼-1"], "文件": ["文件-1"]}


def test_未設LLM時退回一次性檢索(monkeypatch):
    monkeypatch.setattr(agentic, "chat_completion_tools", lambda *a, **k: None)
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [hit("1", 0.9)])
    result = agentic.agentic_research("問題", ["備援查詢"], user_fields={})
    assert [h.chunk.id for h in result.hits] == ["1"] and result.calls == []


def test_工具例外不中斷迴圈(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("rerank 服務故障")

    monkeypatch.setattr(tools, "retrieve_multi", boom)
    monkeypatch.setattr(agentic, "retrieve_multi", lambda *a, **k: [hit("fallback", 0.5)])
    monkeypatch.setattr(agentic, "chat_completion_tools", scripted(
        {"role": "assistant", "tool_calls": [call("search_law", {"query": "資格"})]},
    ))
    result = agentic.agentic_research("問題", ["備援查詢"], user_fields={})
    assert [h.chunk.id for h in result.hits] == ["fallback"]  # 不拋錯、退回備援檢索


def test_工具呼叫次數上限(monkeypatch):
    monkeypatch.setattr(tools, "retrieve_multi", lambda qs, **k: [hit(qs[0], 0.9)])

    def always_search(messages, tool_specs, **_):
        n = len(messages)
        return {"role": "assistant",
                "tool_calls": [call("search_law", {"query": f"q{n}"}, f"id{n}")]}

    monkeypatch.setattr(agentic, "chat_completion_tools", always_search)
    result = agentic.agentic_research("問題", ["備援查詢"], user_fields={})
    assert len(result.calls) <= agentic.MAX_TOOL_CALLS
    assert result.steps <= agentic.MAX_STEPS


def stated(**fields) -> dict:
    """模擬理解 pass 擷取到的「使用者明確自述欄位」。"""
    return fields


FULL_STATEMENT = dict(
    county="臺北市", age=28, married=False, owns_home=False, housing_legal=True,
    other_housing_subsidy=False, monthly_income_total=30000, household_size=1,
)


def test_試算工具欄位不足回報缺欄而非臆造():
    ctx = tools.ToolContext(user_message="問題", user_fields=stated(county="臺北市"))
    out = json.loads(tools.dispatch("estimate_subsidy", {"county": "臺北市"}, ctx))
    assert "missing_fields" in out and "age" in out["missing_fields"]
    assert ctx.notes == []  # 沒算出來就不該留下試算脈絡


def test_捨棄模型自行發明的必填欄位():
    """回歸（嚴重）：CalcInput 有六個必填欄位，模型為了呼叫工具一定得填，
    即使使用者從沒提過。實測它補上 housing_legal=True 等值後算出 3,600 元——
    而頂加/違建是硬性排除條件，這等於讓不符資格的人拿到金額。"""
    ctx = tools.ToolContext(
        user_message="我30歲住臺北市，月收3萬，自己一個人租房子，能領多少？",
        user_fields=stated(county="臺北市", age=30, monthly_income_total=30000, household_size=1),
    )
    args = {  # 模型自行補齊的版本
        "county": "臺北市", "age": 30, "married": False, "owns_home": False,
        "housing_legal": True, "other_housing_subsidy": False,
        "monthly_income_total": 30000, "household_size": 1,
    }
    out = json.loads(tools.dispatch("estimate_subsidy", args, ctx))
    assert "estimated_amount" not in out
    assert set(out["missing_fields"]) == {"married", "owns_home", "housing_legal",
                                          "other_housing_subsidy"}
    assert ctx.notes == []


def test_理解pass失敗時拒絕試算():
    """沒有可佐證的依據就不輸出金額——使用者仍會拿到法規面向的回答。"""
    ctx = tools.ToolContext(user_message="我28歲住臺北市", user_fields=None)
    out = json.loads(tools.dispatch("estimate_subsidy", dict(FULL_STATEMENT), ctx))
    assert "estimated_amount" not in out and ctx.notes == []


def test_捨棄使用者沒說過的行政區():
    """回歸：分區縣市捏造行政區會靜默算錯（新北最多差 1,400 元/月）。"""
    ctx = tools.ToolContext(
        user_message="我28歲單身住新北市，月收3萬，租合法住宅沒自有房也沒領其他補助",
        user_fields=stated(county="新北市", age=28, married=False, owns_home=False,
                           housing_legal=True, other_housing_subsidy=False,
                           monthly_income_total=30000, household_size=1),
    )
    args = {**FULL_STATEMENT, "county": "新北市", "district": "板橋區"}
    out = json.loads(tools.dispatch("estimate_subsidy", args, ctx))
    assert out.get("missing_fields") == ["district"]
    assert ctx.notes == []


def test_使用者說過的行政區予以採用():
    ctx = tools.ToolContext(
        user_message="我28歲單身住新北市板橋，月收3萬，租合法住宅沒自有房也沒領其他補助",
        user_fields=stated(county="新北市", age=28, married=False, owns_home=False,
                           housing_legal=True, other_housing_subsidy=False,
                           monthly_income_total=30000, household_size=1),
    )
    args = {**FULL_STATEMENT, "county": "新北市", "district": "板橋區"}
    out = json.loads(tools.dispatch("estimate_subsidy", args, ctx))
    assert out.get("estimated_amount")  # 「板橋」有出現在原話 → 容許「板橋區」
    assert ctx.notes and "None" not in ctx.notes[0]


def test_使用者自述優先於模型參數():
    """模型把使用者說的『有自有住宅』改成 False 也不採信。"""
    ctx = tools.ToolContext(
        user_message="我28歲住臺北市，有自己的房子，月收3萬",
        user_fields=stated(**{**FULL_STATEMENT, "owns_home": True}),
    )
    out = json.loads(tools.dispatch("estimate_subsidy", dict(FULL_STATEMENT), ctx))
    assert out.get("eligible") is False
    assert any("自有住宅" in r for r in out["ineligible_reasons"])


def test_不符資格回報原因而非假裝算出金額():
    ctx = tools.ToolContext(
        user_message="我28歲住臺北市，有自己的房子，月收3萬，租合法住宅沒領其他補助",
        user_fields=stated(**{**FULL_STATEMENT, "owns_home": True}),
    )
    args = {**FULL_STATEMENT, "owns_home": True}
    out = json.loads(tools.dispatch("estimate_subsidy", args, ctx))
    assert out.get("eligible") is False and out["ineligible_reasons"]
    assert "estimated_amount" not in out
    assert ctx.notes and "None" not in ctx.notes[0]  # 絕不可寫出「每月 None 元」


def test_未知工具回錯誤不拋例外():
    ctx = tools.ToolContext()
    out = json.loads(tools.dispatch("nonexistent", {}, ctx))
    assert "error" in out


def test_開關預設關閉(monkeypatch):
    monkeypatch.delenv("RENT_RAG_AGENTIC", raising=False)
    assert agentic.agentic_enabled() is False
    monkeypatch.setenv("RENT_RAG_AGENTIC", "1")
    assert agentic.agentic_enabled() is True


@pytest.mark.parametrize(
    "district,message,expected",
    [
        ("中區", "我30歲住臺中市", False),      # 剝成「中」會誤中「臺中市」
        ("南區", "我住臺南市", False),
        ("北區", "我住臺北市", False),
        ("板橋區", "我住新北市", False),
        ("板橋區", "我住新北市板橋", True),      # 省略「區」字仍應採用
        ("中區", "我住臺中市中區", True),
    ],
)
def test_行政區grounding不得被縣市名誤中(district, message, expected):
    """回歸（嚴重）：rstrip 會把「中區」剝成「中」，而該字必然出現在臺中市裡，
    使檢查恆為真——臺中、臺南正是金額依行政區分級的縣市。"""
    assert tools._grounded(district, message) is expected


def test_無效topic型別退回全語料而非整次失敗(monkeypatch):
    """回歸：對 dict 做 in 會因 list 不可雜湊而拋錯，被接成工具錯誤、整次檢索落空。"""
    seen = []

    def fake_retrieve(qs, rerank_query=None, topic=None, n=5, **_):
        seen.append(topic)
        return [hit("1", 0.9)]

    monkeypatch.setattr(tools, "retrieve_multi", fake_retrieve)
    ctx = tools.ToolContext(user_message="問題")
    out = json.loads(tools.dispatch("search_law", {"query": "資格", "topic": ["rent"]}, ctx))
    assert "error" not in out and seen == [None]  # 退回全語料
