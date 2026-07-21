"""共用的 HTTP JSON 呼叫層：百煉 chat/completions 與 llama.cpp
embeddings／rerank 都走這裡。

刻意用標準庫 urllib.request.urlopen 而非 requests：免額外依賴，
且測試以 monkeypatch 攔截該函式。
"""

from __future__ import annotations

import json
import urllib.request

JSON_HEADERS = {"Content-Type": "application/json"}


def build_request(
    url: str, payload: dict, headers: dict[str, str] | None = None
) -> urllib.request.Request:
    """組出帶 JSON body 的 POST Request（串流呼叫需自行持有 response，故單獨開放）。"""
    return urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**JSON_HEADERS, **(headers or {})},
    )


def post_json(
    url: str, payload: dict, headers: dict[str, str] | None = None, timeout: int = 120
) -> dict:
    """POST JSON 並回傳解析後的 JSON；錯誤（HTTPError／逾時）照常往外拋，由呼叫端決定。"""
    with urllib.request.urlopen(  # noqa: S310
        build_request(url, payload, headers), timeout=timeout
    ) as resp:
        return json.load(resp)
