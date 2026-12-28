"""/api/chat 的兩種問答模式（docs/adr/0003）：事件的順序、引用與出處核對要一樣。"""

import json
import logging

import pytest
from app.chat import store
from app.chat.embed import HashingEmbedder
from app.chat.parse import build_chunks
from app.main import app
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from tests.support import fake_llm

MODES = ("rag", "fullcontext")
QUESTION = "押金最多可以收幾個月？"

client = TestClient(app)


@pytest.fixture(scope="module")
def index():
    qdrant = QdrantClient(":memory:")
    chunks = build_chunks("rent")
    store.build_collection(qdrant, chunks, HashingEmbedder().embed([chunk.text for chunk in chunks]))
    yield qdrant
    qdrant.close()


@pytest.fixture(params=MODES)
def mode(request, index, monkeypatch):
    for name in ("RENT_EMBED_URL", "RENT_RERANK_URL", "RENT_RAG_AGENTIC", "RENT_CITE_CHECK", "RENT_RERANK_MIN_SCORE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(store, "_client", index)
    monkeypatch.setattr("app.main.RATE_LIMIT", 1000)
    monkeypatch.setenv("RENT_CHAT_MODE", request.param)
    with fake_llm.FakeLLM() as llm:
        for name, value in llm.environ().items():
            monkeypatch.setenv(name, value)
        yield request.param


def _ask(message=QUESTION):
    response = client.post("/api/chat", json={"message": message, "topic": "rent"})
    assert response.status_code == 200
    return [json.loads(line) for line in response.text.splitlines()]


def _shown(events):
    """使用者看到的文字：串流中途的，與最後取代它的那一份。"""
    streamed = "".join(event["text"] for event in events if event["type"] == "delta")
    return streamed, events[-2]["answer"]


def test_events_come_in_the_same_order(mode):
    events = _ask()
    kinds = [event["type"] for event in events]
    assert kinds[0] == "understanding"
    assert kinds[-2:] == ["citations", "done"]
    middle = kinds[1:-2]
    if mode == "rag":  # 檢索模式先送一次檢索到的段落，回答時就看得到來源
        assert middle.pop(0) == "citations"
    assert middle and set(middle) == {"delta"}
    assert events[-1]["generated"] is True


def test_the_answer_points_at_the_exact_sentence(mode):
    final = _ask()[-2]
    assert "[1" in final["answer"]
    assert final["citations"]
    for citation in final["citations"]:
        assert citation["segments"]
        for segment in citation["segments"]:
            assert citation["text"][segment["start"]:segment["end"]].strip()


@pytest.mark.parametrize("sentence", ["每月可以補貼 2,881 元。", "你屬於第三級。", "你符合申請資格。"])
def test_made_up_amounts_and_personal_judgements_never_reach_the_screen(mode, sentence, monkeypatch):
    monkeypatch.setattr(fake_llm, "answer", lambda prompt: f"押金不得逾二個月之租金總額。\n{sentence}")
    for text in _shown(_ask()):
        assert "押金不得逾二個月" in text
        assert sentence.rstrip("。") not in text


def test_the_window_never_shows_what_was_asked_or_answered(mode, monkeypatch, caplog):
    # 視窗的訊息會被貼到公開的 Issue：38765 只出現在提問、模型的改寫與回答裡，日誌有它就是漏出去了
    monkeypatch.setattr(fake_llm, "answer",
                        lambda prompt: "押金不得逾二個月之租金總額。\n你的月薪 38,765 元，屬於第三級。")
    for agentic in ("0", "1") if mode == "rag" else ("0",):
        monkeypatch.setenv("RENT_RAG_AGENTIC", agentic)
        caplog.clear()
        with caplog.at_level(logging.INFO):
            events = _ask("我月薪 38765 元，押金最多可以收幾個月？")
        assert events[-1]["generated"] is True
        assert ("agent 完成" in caplog.text) == (agentic == "1")
        assert "略去" in caplog.text  # 有走到會寫出回答的那一行
        assert "38765" not in caplog.text.replace(",", "")


def test_the_question_is_there_when_a_developer_asks_for_it(mode, caplog):
    with caplog.at_level(logging.DEBUG, "rent"):
        _ask("我月薪 38765 元，押金最多可以收幾個月？")
    assert "提問：我月薪 38765 元" in caplog.text


@pytest.mark.parametrize("broken, logged", [
    ("app.main.retrieve_multi", "檢索失敗"),
    ("app.main.stream_grounded", "LLM 串流生成失敗"),
    ("app.chat.verify._split_at", "串流生成中斷"),
    ("app.chat.generate.OpenAICompatGenerator.complete", "LLM 呼叫失敗"),
])
def test_an_error_on_the_way_does_not_show_the_question_either(mode, broken, logged, monkeypatch, caplog):
    if mode == "fullcontext" and broken.startswith("app.main."):
        pytest.skip("全語料模式不經過這一步")

    def boom(*args, **kwargs):
        raise ValueError("could not convert string to float: '38765 元'")

    monkeypatch.setattr(broken, boom)
    _ask("我月薪 38765 元，押金最多可以收幾個月？")
    assert f"{logged}：ValueError（" in caplog.text
    assert "38765" not in caplog.text


def test_the_rate_limit_warning_leaves_out_the_address(mode, monkeypatch, caplog):
    monkeypatch.setattr("app.main.RATE_LIMIT", 0)
    client.post("/api/chat", json={"message": QUESTION, "topic": "rent"}, headers={"X-Forwarded-For": "203.0.113.7"})
    assert "限流" in caplog.text
    assert "203.0.113.7" not in caplog.text
