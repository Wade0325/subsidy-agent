"""查詢管線：嵌入問題 → Qdrant 檢索 top-k → 重排 top-n。（尚未接 LLM 生成）"""

from __future__ import annotations

from app.chat.embed import get_embedder
from app.chat.models import RetrievedChunk
from app.chat.rerank import get_reranker
from app.chat.store import COLLECTION, get_client, search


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
    ranked = sorted(zip(chunks, scores), key=lambda pair: pair[1], reverse=True)
    return [RetrievedChunk(chunk=chunk, score=float(score)) for chunk, score in ranked[:n]]
