"""LLM 生成 client 測試（不打真 API：以 monkeypatch 模擬 urlopen）。"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request

import pytest
from app.chat.generate import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    generate_answer,
    get_generator,
    stream_answer,
)
from app.chat.models import Chunk

CHUNKS = [
    Chunk(
        id="test-1",
        law_name="租賃住宅市場發展及管理條例",
        ref="第7條",
        text="押金之金額，不得逾二個月之租金總額。",
        source_url="https://example.gov/7",
        revised="民國112年02月08日",
        status="current",
    ),
]


class FakeResponse(io.BytesIO):
    """模擬 urlopen 回傳的 context manager。"""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _fake_urlopen_factory(captured: dict, payload: dict):
    def fake_urlopen(req, timeout=0):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(json.dumps(payload).encode("utf-8"))

    return fake_urlopen


def test_未設金鑰時不啟用生成(monkeypatch):
    monkeypatch.delenv("RENT_LLM_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    assert get_generator() is None
    assert generate_answer("押金上限？", CHUNKS) is None


def test_環境變數決定端點與模型(monkeypatch):
    monkeypatch.setenv("RENT_LLM_API_KEY", "sk-test")
    monkeypatch.delenv("RENT_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("RENT_LLM_MODEL", raising=False)
    gen = get_generator()
    assert gen is not None
    assert gen.base_url == DEFAULT_BASE_URL
    assert gen.model == DEFAULT_MODEL

    monkeypatch.setenv("RENT_LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1/")
    monkeypatch.setenv("RENT_LLM_MODEL", "qwen-plus")
    gen = get_generator()
    assert gen.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"  # 去尾斜線
    assert gen.model == "qwen-plus"


def test_生成請求格式與回答解析(monkeypatch):
    monkeypatch.setenv("RENT_LLM_API_KEY", "sk-test")
    captured: dict = {}
    payload = {
        "model": "qwen3-plus",
        "choices": [{"message": {"content": "  押金上限為二個月租金 [1]。  "}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_factory(captured, payload))

    answer = generate_answer("押金最多可以收幾個月？", CHUNKS)
    assert answer == "押金上限為二個月租金 [1]。"  # 去頭尾空白
    assert captured["url"].endswith("/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    body = captured["body"]
    assert body["model"] == DEFAULT_MODEL
    # 走 guard 的注入防護訊息組裝：system 規則 + user 內含資料與問題
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user"]
    user = body["messages"][1]["content"]
    assert "押金之金額" in user and "押金最多可以收幾個月？" in user
    assert "[來源 1]" in user


def test_串流解析_SSE_deltas(monkeypatch):
    monkeypatch.setenv("RENT_LLM_API_KEY", "sk-test")
    sse = (
        b'data: {"choices":[{"delta":{"content":"\xe6\x8a\xbc\xe9\x87\x91"}}]}\n'
        b"\n"
        b'data: {"choices":[{"delta":{"content":"\xe4\xb8\x8a\xe9\x99\x90 [1]"}}]}\n'
        b'data: {"choices":[{"delta":{}}]}\n'
        b'data: {"choices":[]}\n'
        b"data: [DONE]\n"
        b'data: {"choices":[{"delta":{"content":"DONE\xe5\xbe\x8c\xe4\xb8\x8d\xe8\xa9\xb2\xe5\x87\xba\xe7\x8f\xbe"}}]}\n'
    )
    captured: dict = {}

    def fake_urlopen(req, timeout=0):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(sse)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    stream = stream_answer("押金最多可以收幾個月？", CHUNKS)
    assert stream is not None
    assert list(stream) == ["押金", "上限 [1]"]  # 空 delta／空 choices 跳過，[DONE] 停止
    assert captured["body"]["stream"] is True


def test_未設金鑰時串流回_None(monkeypatch):
    monkeypatch.delenv("RENT_LLM_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    assert stream_answer("押金上限？", CHUNKS) is None


def test_呼叫失敗時回_None_不拋例外(monkeypatch):
    monkeypatch.setenv("RENT_LLM_API_KEY", "sk-test")

    def boom(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 404, "model not found", None, io.BytesIO(b"{}"))

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert generate_answer("押金上限？", CHUNKS) is None


def test_逾時等一般例外也回_None(monkeypatch):
    monkeypatch.setenv("RENT_LLM_API_KEY", "sk-test")

    def boom(req, timeout=0):
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert generate_answer("押金上限？", CHUNKS) is None


@pytest.mark.parametrize("body, shown", [
    ({"error": {"message": "Incorrect API key", "type": "invalid_request_error", "code": "invalid_api_key"}}, "invalid_api_key"),
    ({"error": {"message": "bad", "type": "BadRequestError", "code": 400}}, "BadRequestError"),
    # vLLM 的錯誤會把整段提示放在 input 裡送回來
    ({"message": "[{'loc': 'messages', 'input': '我月薪 38765 元'}]", "code": "我月薪 38765 元"}, "沒有代碼"),
    ("<html>我月薪 38765 元</html>", "沒有代碼"),
    (["我月薪 38765 元"], "沒有代碼"),
])
def test_呼叫失敗時日誌只寫狀態碼與錯誤代碼(monkeypatch, caplog, body, shown):
    raw = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)

    def fail(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(raw.encode("utf-8")))

    monkeypatch.setenv("RENT_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(urllib.request, "urlopen", fail)
    assert generate_answer("我月薪 38765 元，押金上限？", CHUNKS) is None
    assert "HTTP 400" in caplog.text and shown in caplog.text
    assert "38765" not in caplog.text
