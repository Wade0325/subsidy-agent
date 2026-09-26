"""嵌入 client：設 RENT_EMBED_URL 指向 llama.cpp server 即用真模型，
未設則退回本地 mock（語意能力有限，但可讓檢索管線在無 GPU 時照常運作）。
"""

from __future__ import annotations

import hashlib
import math
import os
from typing import Protocol

from app.chat.http import post_json


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_queries(self, texts: list[str]) -> list[list[float]]: ...


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class HashingEmbedder:
    """Mock：中文字 unigram+bigram 雜湊成固定維度 TF 向量（只有詞彙相似度）。"""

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

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self.embed(texts)


class LlamaCppEmbedder:
    """呼叫遠端 llama.cpp server 的 OpenAI 相容 /v1/embeddings。"""

    name = "llama.cpp"
    # server 對整包 input 算完才回應，全語料（近千塊）單一請求會超過 120 秒逾時。
    # 2026-09-26 重建索引時一批 32 塊跑了約 5 分鐘後 server 失去回應；改為 8 塊後
    # 1025 塊約 2 分鐘建完且穩定
    BATCH = 8

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.BATCH):
            data = post_json(
                self.base_url + "/v1/embeddings", {"input": texts[i : i + self.BATCH]}
            )
            out.extend(item["embedding"] for item in data["data"])
        return out

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        """查詢端加任務指令（文件端不加）。Qwen3-Embedding 官方說明：加指令通常提升
        1%～5%，多語情境建議用英文寫（https://github.com/QwenLM/Qwen3-Embedding）。"""
        return self.embed([f"Instruct: {QUERY_INSTRUCTION}\nQuery: {t}" for t in texts])


QUERY_INSTRUCTION = (
    "Given a question about Taiwan government subsidy regulations (rent subsidies, "
    "long-term care, employment insurance and job training subsidies), retrieve the "
    "regulation provisions that answer the question"
)


def get_embedder() -> Embedder:
    url = os.environ.get("RENT_EMBED_URL")
    return LlamaCppEmbedder(url) if url else HashingEmbedder()
