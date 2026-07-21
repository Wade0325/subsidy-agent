"""重排 client：設 RENT_RERANK_URL 指向 llama.cpp server（--reranking）
即用真模型，未設則退回本地 mock。
"""

from __future__ import annotations

import os
from typing import Protocol

from app.chat.http import post_json


class Reranker(Protocol):
    name: str

    def rerank(self, query: str, docs: list[str]) -> list[float]: ...


def _bigrams(text: str) -> set[str]:
    chars = [c for c in text if not c.isspace()]
    return set(chars) | {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


class LexicalReranker:
    """Mock：以查詢與文件的字元 bigram 重疊比例作為相關度分數。"""

    name = "mock-lexical"

    def rerank(self, query: str, docs: list[str]) -> list[float]:
        q = _bigrams(query)
        denom = len(q) or 1
        return [len(q & _bigrams(doc)) / denom for doc in docs]


class LlamaCppReranker:
    """呼叫遠端 llama.cpp server 的 /rerank。"""

    name = "llama.cpp"

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def rerank(self, query: str, docs: list[str]) -> list[float]:
        data = post_json(self.base_url + "/rerank", {"query": query, "documents": docs})
        results = data.get("results", data)
        scores = [0.0] * len(docs)
        for item in results:
            scores[item["index"]] = item.get("relevance_score", item.get("score", 0.0))
        return scores


def get_reranker() -> Reranker:
    url = os.environ.get("RENT_RERANK_URL")
    return LlamaCppReranker(url) if url else LexicalReranker()
