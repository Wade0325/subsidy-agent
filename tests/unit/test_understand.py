"""前置理解測試（monkeypatch chat_completion，不打真 API）。"""

from __future__ import annotations

import json

from app.chat import understand as mod
from app.chat.understand import understand


def _fake(monkeypatch, payload):
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    monkeypatch.setattr(mod, "chat_completion", lambda *a, **k: raw)


def test_未設金鑰時回_None(monkeypatch):
    monkeypatch.setattr(mod, "chat_completion", lambda *a, **k: None)
    assert understand("我28歲") is None


def test_正常解析與欄位驗證(monkeypatch):
    _fake(monkeypatch, {
        "intent": "mixed",
        "fills": {"age": 28, "married": False, "county": "臺北市", "bogus": 1, "age2": 5},
        "need_retrieval": True,
        "queries": ["租金補貼 金額 分級", "  ", "所得 標準"],
    })
    u = understand("我28歲未婚住台北，能領多少?")
    assert u is not None
    assert u.intent == "mixed"
    assert u.fills == {"age": 28, "married": False, "county": "臺北市"}  # 白名單外欄位剔除
    assert u.need_retrieval is True
    assert u.queries == ["租金補貼 金額 分級", "所得 標準"]  # 空白剔除


def test_詢問制度不擷取欄位(monkeypatch):
    _fake(monkeypatch, {
        "intent": "question", "fills": {}, "need_retrieval": True,
        "queries": ["65歲以上 長者 租金補貼"],
    })
    u = understand("有65歲以上的租金補貼嗎?")
    assert u.intent == "question" and u.fills == {}


def test_code_fence_包裹也能解析(monkeypatch):
    _fake(monkeypatch, '```json\n{"intent":"statement","fills":{"age":30},"need_retrieval":false,"queries":[]}\n```')
    u = understand("我30歲")
    assert u.intent == "statement" and u.fills == {"age": 30} and u.need_retrieval is False


def test_非法輸出回_None_或安全預設(monkeypatch):
    _fake(monkeypatch, "抱歉我不會 JSON")
    assert understand("test") is None

    _fake(monkeypatch, {"intent": "weird", "fills": {"age": 999}, "queries": "not-a-list"})
    u = understand("test")
    assert u.intent == "question"  # 非法 intent 落回 question
    assert u.fills == {}  # age 超界剔除
    assert u.queries == []  # 非 list 安全處理


def test_日誌不寫提問與模型的輸出(monkeypatch, caplog):
    _fake(monkeypatch, {"intent": "question", "fills": {}, "need_retrieval": True, "queries": ["月薪 38765 元 租金補貼"]})
    with caplog.at_level("INFO"):
        understand("我月薪 38765 元，可以申請嗎？")
        _fake(monkeypatch, "使用者的月薪是 38765 元")
        understand("我月薪 38765 元")
    assert len(caplog.messages) == 2
    assert "38765" not in caplog.text
