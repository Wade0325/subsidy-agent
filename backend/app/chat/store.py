"""Qdrant 向量庫封裝。

預設本地持久化模式（免跑 server，資料存 backend/qdrant_data/）；
設環境變數 QDRANT_URL 即改連遠端 Qdrant server。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.chat.models import Chunk

logger = logging.getLogger("rent.store")

COLLECTION = "rent_laws"
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "qdrant_data"

_client: QdrantClient | None = None


def get_client() -> QdrantClient:
    """單例：本地持久化模式一個行程只能開一個（檔案鎖）。

    QDRANT_URL 設定則連遠端 server；否則本地路徑（可用 QDRANT_PATH 覆寫）。
    """
    global _client
    if _client is None:
        url = os.environ.get("QDRANT_URL")
        if url:
            _client = QdrantClient(url=url)
        else:
            _client = QdrantClient(path=os.environ.get("QDRANT_PATH", str(DEFAULT_PATH)))
    return _client


def build_collection(
    client: QdrantClient, chunks: list[Chunk], embeddings: list[list[float]]
) -> None:
    dim = len(embeddings[0])
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
    )
    points = [
        PointStruct(id=i, vector=embeddings[i], payload=chunks[i].model_dump())
        for i in range(len(chunks))
    ]
    client.upsert(COLLECTION, points=points)
    # 每個點＝「一個切塊的向量」＋「該 Chunk 的全部欄位當 payload」；
    # 檢索命中直接從 payload 還原 Chunk，不需回頭讀原始檔案
    sample = chunks[0].model_dump()
    sample["text"] = sample["text"][:60] + "…"
    logger.info("Qdrant 重建 %s：%d 點，向量 %d 維（COSINE），payload 欄位=%s",
                COLLECTION, len(points), dim, list(sample))
    logger.info("入庫範例 point[0]：vector[:4]=%s… payload=%s",
                [round(x, 4) for x in embeddings[0][:4]], sample)


def scroll_by_ref(
    client: QdrantClient, refs: list[str], topic: str | None = None, limit: int = 8
) -> list[Chunk]:
    """依條號／附表號直接取出 chunk（不經向量）。

    「附表四」「第九點」這類識別碼沒有語意可嵌入，嵌入模型只會把它們對到「其他
    也在講附表的段落」，故需要這條直取路徑。切塊會把長表拆成「附表四·1」等子塊，
    因此用前綴比對而非完全相等。
    """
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
    wanted = tuple(refs)
    found = [
        Chunk(**p.payload)
        for p in points
        if str(p.payload.get("ref", "")).startswith(wanted)
    ]
    return found[:limit]


def search(
    client: QdrantClient, query_vec: list[float], k: int, topic: str | None = None
) -> list[tuple[Chunk, float]]:
    """向量檢索 top-k；topic 指定時以 payload 過濾主題語料（rent/ltc/career 分包）。"""
    query_filter = None
    if topic is not None:
        query_filter = Filter(must=[FieldCondition(key="topic", match=MatchValue(value=topic))])
    result = client.query_points(
        COLLECTION, query=query_vec, limit=k, with_payload=True, query_filter=query_filter
    )
    return [(Chunk(**point.payload), point.score) for point in result.points]
