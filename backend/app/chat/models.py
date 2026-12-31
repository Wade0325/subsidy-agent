"""RAG 資料模型。"""

from __future__ import annotations

from pydantic import BaseModel

# 長照與職涯兩個主題收了哪些規定。寫給模型看的服務範圍都從這裡取：少寫一項，那一類的問題會被當成離題
LTC_SCOPE = "長照十年計畫3.0，以及聘僱外籍看護、長照人員的訓練與認證、低收入戶與中低收入戶的認定"
CAREER_SCOPE = (
    "產業新尖兵計畫、失業給付、育兒留職停薪、失業期間的健保費，"
    "以及身心障礙者、中高齡者、新住民與其他就業弱勢者的就業補助"
)
SERVICE_SCOPE = f"租金補貼與租屋、長期照顧〔{LTC_SCOPE}〕、職涯補助〔{CAREER_SCOPE}〕"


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
