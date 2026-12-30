"""Qdrant 向量庫封裝。

預設本地持久化模式（免跑 server，資料存 backend/qdrant_data/）；
設環境變數 QDRANT_URL 即改連遠端 Qdrant server。
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    Fusion,
    FusionQuery,
    MatchValue,
    Modifier,
    PointStruct,
    Prefetch,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

from app.chat.lexical import encode_documents
from app.chat.models import Chunk
from app.chat.refs import refs_covered, refs_in

logger = logging.getLogger("rent.store")

COLLECTION = "rent_laws"
SPARSE = "bm25"  # 稀疏向量名稱（中文 BM25，見 lexical.py）
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "qdrant_data"

_client: QdrantClient | None = None
_client_lock = threading.Lock()


def get_client() -> QdrantClient:
    """單例：本地持久化模式一個行程只能開一個（檔案鎖）。

    QDRANT_URL 設定則連遠端 server；否則本地路徑（可用 QDRANT_PATH 覆寫）。
    """
    global _client
    with _client_lock:  # 啟動後同時進來的頭幾個請求會各開一個，後開的撞上檔案鎖
        if _client is None:
            url = os.environ.get("QDRANT_URL")
            if url:
                _client = QdrantClient(url=url)
            else:
                _client = QdrantClient(path=os.environ.get("QDRANT_PATH", str(DEFAULT_PATH)))
        return _client


def index_text(chunk: Chunk) -> str:
    """BM25 與重排用的文字：段落前加上法規名與條號。

    段落單獨看常缺主詞（「十、不得記載承租人不得申請租金補貼。」沒說是哪份文件），
    補上位置標題能讓 BM25 與重排知道它出自哪裡。做法同 Anthropic 的 Contextual
    Retrieval，只是標題取自文件結構、不必另外呼叫 LLM 產生
    （https://www.anthropic.com/engineering/contextual-retrieval）。向量仍以段落本文
    計算：本文沒變就能沿用既有向量重建索引，不必整包重新嵌入。
    """
    return f"《{chunk.law_name}》{chunk.ref}\n{chunk.text}"


def build_collection(
    client: QdrantClient, chunks: list[Chunk], embeddings: list[list[float]]
) -> None:
    """embeddings 為各段落本文（chunk.text）的向量；BM25 稀疏向量在這裡以 index_text 產生。"""
    dim = len(embeddings[0])
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        sparse_vectors_config={SPARSE: SparseVectorParams(modifier=Modifier.IDF)},
    )
    sparse = encode_documents([index_text(c) for c in chunks])
    points = [
        PointStruct(
            id=i,
            vector={"": embeddings[i], SPARSE: SparseVector(indices=sparse[i][0], values=sparse[i][1])},
            payload=chunks[i].model_dump(),
        )
        for i in range(len(chunks))
    ]
    client.upsert(COLLECTION, points=points)
    # 每個點＝「一個切塊的向量」＋「該 Chunk 的全部欄位當 payload」；
    # 檢索命中直接從 payload 還原 Chunk，不需回頭讀原始檔案
    sample = chunks[0].model_dump()
    sample["text"] = sample["text"][:60] + "…"
    logger.info("Qdrant 重建 %s：%d 點，向量 %d 維（COSINE）＋BM25 稀疏向量，payload 欄位=%s",
                COLLECTION, len(points), dim, list(sample))
    logger.info("入庫範例 point[0]：vector[:4]=%s… payload=%s",
                [round(x, 4) for x in embeddings[0][:4]], sample)


MAX_REF_HITS = 20  # 直接按條號取的上限：一個主題裡最多有十一部法規都有同一條


def _title(law_name: str) -> str:
    """法規本來的名稱：「民法（債編·租賃）」是民法，辦法的附表和本文是同一部。"""
    return law_name.split("（")[0].removesuffix("附表")


def _named_laws(query: str, law_names: set[str]) -> set[str]:
    """問題裡寫出名稱的法規。名稱互相包含時認最長的（「就業保險法施行細則」不算「就業保險法」）。"""
    named: set[str] = set()
    for title in sorted({_title(n) for n in law_names}, key=len, reverse=True):
        if title in query:
            named.add(title)
            query = query.replace(title, " ")
    return named


def scroll_by_ref(
    client: QdrantClient, query: str, topic: str | None = None, limit: int = MAX_REF_HITS
) -> list[Chunk]:
    """問題寫了條號、點次或附表號時，直接取出那幾段（不經向量）。

    「附表四」「第九點」這類識別碼沒有語意可嵌入，嵌入模型只會把它們對到「其他
    也在講附表的段落」，故需要這條直取路徑。問題也寫了法規名稱時只取那一部；沒寫時
    每一部的同一條都取，由重排決定。
    """
    refs = set(refs_in(query))
    if not refs:
        return []
    must = []
    if topic is not None:
        must.append(FieldCondition(key="topic", match=MatchValue(value=topic)))
    points, _ = client.scroll(
        COLLECTION,
        scroll_filter=Filter(must=must) if must else None,
        limit=10_000,
        with_payload=True,
    )
    payloads = [p.payload for p in points if p.payload]
    named = _named_laws(query, {p["law_name"] for p in payloads})
    for name in named:
        refs -= set(refs_in(name))  # 有的法規名稱裡就有條號（「就業服務法第四十六條…審查標準」）
    found = [
        Chunk(**p)
        for p in payloads
        if refs & refs_covered(p["ref"]) and (not named or _title(p["law_name"]) in named)
    ]
    return found[:limit]


def has_sparse(client: QdrantClient) -> bool:
    """索引是否帶 BM25 稀疏向量（舊索引沒有，檢索退回純向量）。"""
    return bool(client.get_collection(COLLECTION).config.params.sparse_vectors)


def search(
    client: QdrantClient,
    query_vec: list[float],
    k: int,
    topic: str | None = None,
    sparse_query: tuple[list[int], list[float]] | None = None,
) -> list[tuple[Chunk, float]]:
    """檢索 top-k；topic 指定時以 payload 過濾主題語料（rent/ltc/career 分包）。

    帶 sparse_query 時為混合檢索：向量與 BM25 各取 top-k，以 RRF 依名次融合
    （https://qdrant.tech/documentation/search/hybrid-queries/）。過濾條件必須放進
    每個 prefetch——只放在最外層時，預先取回的候選不會被過濾。
    """
    query_filter = None
    if topic is not None:
        query_filter = Filter(must=[FieldCondition(key="topic", match=MatchValue(value=topic))])
    if sparse_query is None:
        result = client.query_points(
            COLLECTION, query=query_vec, limit=k, with_payload=True, query_filter=query_filter
        )
    else:
        indices, values = sparse_query
        result = client.query_points(
            COLLECTION,
            prefetch=[
                Prefetch(query=query_vec, limit=k, filter=query_filter),
                Prefetch(query=SparseVector(indices=indices, values=values), using=SPARSE,
                         limit=k, filter=query_filter),
            ],
            query=FusionQuery(fusion=Fusion.RRF),
            limit=k,
            with_payload=True,
        )
    return [(Chunk(**point.payload), point.score) for point in result.points]
