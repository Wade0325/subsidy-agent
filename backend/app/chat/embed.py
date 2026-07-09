"""嵌入 client：可切換「遠端 llama.cpp server」與「本地 mock」。

遠端模型（Qwen3-Embedding-8B on llama.cpp）尚未就緒，故預設用 mock；
設環境變數 RENT_EMBED_URL 指向 llama.cpp server 即自動切換為真模型。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import urllib.request
from typing import Protocol


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class HashingEmbedder:
    """Mock：中文字 unigram+bigram 雜湊成固定維度 TF 向量（提供詞彙相似度）。

    僅供遠端模型未就緒前開發／測試；語意能力有限但可讓檢索管線真的運作。
    """

    name = "mock-hashing"

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _tokens(self, text: str) -> list[str]:
        chars = [c for c in text if not c.isspace()]
        bigrams = [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]
        return chars + bigrams

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            for tok in self._tokens(text):
                idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.dim
                vec[idx] += 1.0
            out.append(_l2_normalize(vec))
        return out


class LlamaCppEmbedder:
    """呼叫遠端 llama.cpp server 的 OpenAI 相容 /v1/embeddings。"""

    name = "llama.cpp"

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def embed(self, texts: list[str]) -> list[list[float]]:
        body = json.dumps({"input": texts}).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/v1/embeddings",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
            data = json.load(resp)
        return [item["embedding"] for item in data["data"]]


def get_embedder() -> Embedder:
    url = os.environ.get("RENT_EMBED_URL")
    return LlamaCppEmbedder(url) if url else HashingEmbedder()
