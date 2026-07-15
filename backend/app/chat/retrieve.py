"""查詢管線：嵌入問題 → Qdrant 檢索 top-k → 重排 → 相關性門檻 → top-n。"""

from __future__ import annotations

import os

from app.chat.embed import get_embedder
from app.chat.models import RetrievedChunk
from app.chat.rerank import get_reranker
from app.chat.store import COLLECTION, get_client, search

# 重排分數低於此值視為不相關（離題問題防護：真模型下相關段 ~0.86、
# 無關段 ~1.7e-05，差 4 個數量級；0.02 遠高於垃圾分、遠低於弱相關）
DEFAULT_MIN_SCORE = 0.02


def retrieve(query: str, k: int = 12, n: int = 5) -> list[RetrievedChunk]:
    client = get_client()
    if not client.collection_exists(COLLECTION):
        return []  # 尚未建庫（請先執行 python -m ingest.build_index）
    query_vec = get_embedder().embed([query])[0]
    hits = search(client, query_vec, k)
    if not hits:
        return []
    chunks = [chunk for chunk, _ in hits]
    scores = get_reranker().rerank(query, [chunk.text for chunk in chunks])
    min_score = float(os.environ.get("RENT_RERANK_MIN_SCORE", str(DEFAULT_MIN_SCORE)))
    ranked = sorted(zip(chunks, scores), key=lambda pair: pair[1], reverse=True)
    return [
        RetrievedChunk(chunk=chunk, score=float(score))
        for chunk, score in ranked[:n]
        if score >= min_score
    ]
