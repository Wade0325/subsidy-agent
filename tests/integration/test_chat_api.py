"""/api/chat 的兩種問答模式（docs/adr/0003）：事件的順序、引用與出處核對要一樣。"""

import json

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
