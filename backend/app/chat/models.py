"""RAG 資料模型。"""

from __future__ import annotations

from pydantic import BaseModel


class Chunk(BaseModel):
    id: str
    law_name: str
    ref: str  # 條號或片段編號，例：第 421 條
    text: str
    source_url: str
    revised: str
    status: str
    topic: str = "rent"  # 主題語料分包：rent（租補/租屋）| ltc（長照3.0）


class RetrievedChunk(BaseModel):
    chunk: Chunk
    score: float
