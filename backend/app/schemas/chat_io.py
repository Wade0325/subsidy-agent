"""問答端（/api/chat）的資料結構。

與試算端（calc_io）分開：問答走 NDJSON 串流、試算走單次 JSON 回應，
兩者的引用結構也不同（問答的 quote 由模型抄錄後逐字驗證，
試算的 quote 由 calc/cite.py 依判定結果從原文挑行）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ChatIn(BaseModel):
    message: str
    topic: Literal["rent", "ltc", "career"] = "rent"  # 主題語料分包：決定 fullcontext 用哪包語料
    thinking: bool | None = None  # LLM 思考模式（前端切換）；None 用 RENT_LLM_ENABLE_THINKING 預設


class Citation(BaseModel):
    n: int
    law_name: str
    ref: str
    url: str
    revised: str
    text: str
    quote: str | None = None  # 模型照抄、後端逐字核對過的原文引句；None 時前端退回關鍵字定位
