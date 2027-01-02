"""查詢管線：嵌入問題（加任務指令）＋中文 BM25 → Qdrant 混合檢索 top-k → 重排 → 相關性門檻 → top-n。"""

from __future__ import annotations

import logging
import os

import re

from app.chat.embed import get_embedder
from app.chat.lexical import encode_query
from app.chat.models import Chunk, RetrievedChunk
from app.chat.rerank import get_reranker
from app.chat.store import COLLECTION, get_client, has_sparse, index_text, scroll_by_ref, search

logger = logging.getLogger("rent.retrieve")

# 重排分數低於此值視為不相關（離題防護）。真模型下相關段 ~0.86、無關段 ~1.7e-05，
# 差 4 個數量級，0.02 遠高於垃圾分、遠低於弱相關。
DEFAULT_MIN_SCORE = 0.02

# 法規識別碼（附表X、第N條、第N點）沒有語意，向量召回撈不到，
# 故另走 payload 直取補進候選池再交給重排。
_REF_PATTERN = re.compile(r"(附表[一二三四五六七八九十]+|第[〇零一二三四五六七八九十百千\d]+[條點項款])")


def extract_refs(query: str) -> list[str]:
    """從查詢抽出法規識別碼，供精確直取。"""
    return list(dict.fromkeys(_REF_PATTERN.findall(query)))


# 一次搜尋交給 LLM 幾段。答案常要兩條一起看，語料變多以後，第二條會被擠到後面：房東的稅賦優惠
# 要看住宅法第 15、16 條，收進 116 年的受理申請公告以後，第 16 條從第 5 名變成第 6 名
DEFAULT_N = 7


def retrieve(query: str, k: int = 12, n: int = DEFAULT_N, topic: str | None = None) -> list[RetrievedChunk]:
    return retrieve_multi([query], rerank_query=query, k=k, n=n, topic=topic)


def retrieve_multi(
    queries: list[str],
    rerank_query: str | None = None,
    k: int = 12,
    n: int = DEFAULT_N,
    topic: str | None = None,
) -> list[RetrievedChunk]:
    """多查詢檢索：各查詢取 top-k 候選做聯集，再對 rerank_query 重排一次並套
    相關性門檻。topic 指定時只檢索該主題分包。"""
    cleaned = [q for q in dict.fromkeys(q.strip() for q in queries) if q][:3]
    if not cleaned:
        return []
    client = get_client()
    if not client.collection_exists(COLLECTION):
        return []  # 尚未建庫（請先執行 python -m ingest.build_index）
    vectors = get_embedder().embed_queries(cleaned)
    hybrid = has_sparse(client)
    candidates: dict[str, Chunk] = {}
    for query, vector in zip(cleaned, vectors, strict=True):
        sparse = encode_query(query) if hybrid else None
        for chunk, _ in search(client, vector, k, topic, sparse):
            candidates.setdefault(chunk.id, chunk)
    n_vector = len(candidates)
    # 條號直取的命中補進候選池，之後照常一起交給重排評分
    for query in cleaned:
        for chunk in scroll_by_ref(client, extract_refs(query), topic):
            candidates.setdefault(chunk.id, chunk)
    logger.info("檢索候選：%d 條查詢 → %s召回 %d 塊＋條號直取補 %d 塊（topic=%s）",
                len(cleaned), "向量＋BM25 " if hybrid else "向量", n_vector,
                len(candidates) - n_vector, topic or "全部")
    logger.debug("檢索的查詢：%s", cleaned)
    if not candidates:
        return []
    chunks = list(candidates.values())
    scores = get_reranker().rerank(rerank_query or cleaned[0], [index_text(c) for c in chunks])
    min_score = float(os.environ.get("RENT_RERANK_MIN_SCORE", str(DEFAULT_MIN_SCORE)))
    ranked = sorted(zip(chunks, scores, strict=True), key=lambda pair: pair[1], reverse=True)
    hits = [
        RetrievedChunk(chunk=chunk, score=float(score))
        for chunk, score in ranked[:n]
        if score >= min_score
    ]
    logger.info("重排後取 %d 塊（門檻 %g 刷掉前 %d 名中的 %d）：%s",
                len(hits), min_score, min(n, len(ranked)), min(n, len(ranked)) - len(hits),
                "；".join(f"{h.chunk.law_name}·{h.chunk.ref}={h.score:.3f}" for h in hits))
    return hits
