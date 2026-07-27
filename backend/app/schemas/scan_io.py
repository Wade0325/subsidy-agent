"""補助健檢（/api/scan）的輸出結構。

每個方案回傳一筆 SchemeResult，三態：
- eligible：符合，附估算金額與引用
- missing_info：資料不足，列出缺哪些欄位（前端據此引導補填）
- ineligible：不符合，附原因與引用
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.calc_io import CalcStep, EstimateCitation

SchemeStatus = Literal["eligible", "missing_info", "ineligible"]
SchemeTopic = Literal["rent", "ltc", "career"]

DISCLAIMER = (
    "本結果為非官方試算、僅供參考。實際核定資格與金額以各主管機關受理審查結果為準。"
)


class MissingField(BaseModel):
    """缺少的個人資料欄位；front 端用 field 對回表單題目。"""

    field: str = Field(..., description="Profile 欄位名（snake_case）")
    label: str = Field(..., description="欄位短標籤，如「失能等級」")
    hint: str | None = Field(None, description="補充說明，如「須先撥 1966 評估核定」")


class SchemeResult(BaseModel):
    scheme_id: str
    name: str = Field(..., description="方案顯示名稱")
    topic: SchemeTopic = Field(..., description="「問細節」跳轉聊天頁的語料主題")
    status: SchemeStatus

    missing_fields: list[MissingField] = Field(default_factory=list)
    estimated_amount: int | None = Field(None, description="估算金額（元）")
    amount_unit: str | None = Field(None, description="金額單位：每月／每年／一次性上限")
    reasons: list[str] = Field(
        default_factory=list, description="符合摘要或不符合原因（人話一句一條）"
    )
    warnings: list[str] = Field(default_factory=list)

    steps: list[CalcStep] = Field(default_factory=list)
    citations: list[EstimateCitation] = Field(default_factory=list)
    rule_version: str
    sources: list[str] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER


class ScanResponse(BaseModel):
    results: list[SchemeResult]
