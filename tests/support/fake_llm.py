"""假的 LLM 供應商：OpenAI 相容的 /chat/completions，只聽 127.0.0.1，不用金鑰也不連網路。

瀏覽器測試（frontend/e2e/）與錄影比對（frontend/recordings/）用它代替真的 LLM，同樣的輸入永遠得到同樣的輸出：
- 前置理解（app/chat/understand.py 的提示）：用關鍵字判斷意圖，回 JSON
- 作答（提示裡有 [n.k] 句段）：挑和問題最像的幾句原文照抄，並標上它們的編號

只用標準函式庫：錄影比對拿它配舊版的後端，不能依賴這一版的程式。
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "fake-llm"
UNDERSTANDING_MARK = "輸入理解器"
PICKED_SEGMENTS = 3
STREAM_CHARS = 8

COUNTIES = {
    "台北": "臺北市", "臺北": "臺北市", "新北": "新北市", "桃園": "桃園市", "台中": "臺中市", "臺中": "臺中市",
    "台南": "臺南市", "臺南": "臺南市", "高雄": "高雄市",
}
TOPIC_WORDS = (
    "租", "押金", "房東", "補貼", "補助", "長照", "照顧", "失能", "失業", "就業", "職訓", "訓練", "新尖兵", "津貼",
)

_ASKING = re.compile(r"[?？]|嗎|多少|什麼|怎麼|如何|哪|是否|幾(?!歲)")
_AGE = re.compile(r"(\d{1,3})\s*歲")
_INPUT = re.compile(r"<<<INPUT\n(.*?)\nINPUT>>>", re.DOTALL)
_QUESTION = re.compile(r"<<<QUESTION\n(.*?)\nQUESTION>>>", re.DOTALL)
_SEGMENT = re.compile(r"^\[(\d+)\.(\d+)\] ?(.+?)(?=\n\[\d+\.\d+\]|\n\[來源|\n\n|\nCONTEXT>>>|\Z)", re.MULTILINE | re.DOTALL)


def own_facts(message: str) -> dict[str, object]:
    """自述裡的個人資料；只認得測試用到的幾種說法。"""
    facts: dict[str, object] = {}
    for word, county in COUNTIES.items():
        if word in message:
            facts["county"] = county
            break
    age = _AGE.search(message)
    if age:
        facts["age"] = int(age[1])
    if "單身" in message or "未婚" in message:
        facts["married"] = False
    elif "已婚" in message:
        facts["married"] = True
    return facts


def understanding(message: str) -> dict[str, object]:
    asks = bool(_ASKING.search(message))
    facts = {} if asks else own_facts(message)
    if facts:
        return {"intent": "statement", "fills": facts, "need_retrieval": False, "queries": []}
    if any(word in message for word in TOPIC_WORDS):
        return {"intent": "question", "fills": {}, "need_retrieval": True, "queries": [message]}
    return {"intent": "offtopic", "fills": {}, "need_retrieval": False, "queries": []}


def _bigrams(text: str) -> set[str]:
    chars = [char for char in text if char.isalnum()]
    return {a + b for a, b in zip(chars, chars[1:], strict=False)}


def answer(prompt: str) -> str:
    """從提示裡的句段挑和問題最像的幾句，各自標上編號；太常見的字詞（每一句都有）不太算分。"""
    asked = _QUESTION.search(prompt)
    question = _bigrams(asked[1] if asked else "")
    segments = [(n, k, " ".join(text.split())) for n, k, text in _SEGMENT.findall(prompt)]
    if not segments:
        return "查無相關規定。"
    words = [_bigrams(text) for _, _, text in segments]
    seen = Counter(word for found in words for word in found)
    scores = [sum(math.log(1 + len(segments) / seen[word]) for word in question & found) for found in words]
    best = sorted(range(len(segments)), key=lambda i: (-scores[i], i))[:PICKED_SEGMENTS]
    lines = "\n".join(f"- {segments[i][2]}[{segments[i][0]}.{segments[i][1]}]" for i in best if scores[i] > 0)
    return f"相關的規定如下：\n\n{lines}" if lines else "查無相關規定。"


def reply(messages: Sequence[Mapping[str, object]]) -> str:
    texts = [str(message.get("content") or "") for message in messages]
    system = next((text for message, text in zip(messages, texts, strict=True) if message.get("role") == "system"), "")
    if UNDERSTANDING_MARK in system:
        found = _INPUT.search(texts[-1])
        return json.dumps(understanding(found[1] if found else texts[-1]), ensure_ascii=False)
    return answer("\n\n".join(texts))


def stream_chunks(text: str) -> Iterator[dict[str, object]]:
    for start in range(0, len(text), STREAM_CHARS):
        yield {"choices": [{"index": 0, "delta": {"content": text[start:start + STREAM_CHARS]}}]}
    yield {"choices": [], "usage": {"prompt_tokens": 0, "completion_tokens": len(text)}}


class FakeLLM:
    """`with FakeLLM() as llm:` 起一個伺服器，把 llm.environ() 設進後端的環境變數就能用。"""

    def __init__(self, delay: float = 0.0, chunk_delay: float = 0.0, port: int = 0) -> None:
        self.delay = delay
        self.chunk_delay = chunk_delay
        self.requests: list[dict[str, object]] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def environ(self) -> dict[str, str]:
        return {"RENT_LLM_BASE_URL": self.base_url, "RENT_LLM_API_KEY": MODEL, "RENT_LLM_MODEL": MODEL}

    def start(self) -> FakeLLM:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    __enter__ = start

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append(payload)
                if not self.path.endswith("/chat/completions"):
                    self.send_error(404)
                    return
                time.sleep(fake.delay)
                text = reply(payload["messages"])
                if payload.get("stream"):
                    self._stream(text)
                else:
                    self._json({"model": MODEL, "choices": [{"index": 0, "message": {
                        "role": "assistant", "content": text}}], "usage": {}})

            def _json(self, body: dict[str, object]) -> None:
                data = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _stream(self, text: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in stream_chunks(text):
                    self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(fake.chunk_delay)
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, format: str, *args: object) -> None:
                pass

        return Handler
