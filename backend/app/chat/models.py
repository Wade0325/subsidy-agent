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
    topic: str = "rent"  # 主題語料分包：rent（租補/租屋）| ltc（長照3.0）| career（職涯）
    # 句段在 text 中的 (起, 迄) 位置：引用的最小粒度（一句、一款或表格一列），
    # 答案以 [來源.句段] 指出依據，前端依位置標亮（見 segments.py）
    segments: list[tuple[int, int]] = []


class RetrievedChunk(BaseModel):
    chunk: Chunk
    score: float
