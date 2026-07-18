"""Qdrant 向量庫封裝。

預設本地持久化模式（免跑 server，資料存 backend/qdrant_data/）；
設環境變數 QDRANT_URL 即改連遠端 Qdrant server。
"""

from __future__ import annotations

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
