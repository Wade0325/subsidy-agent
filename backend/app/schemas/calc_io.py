"""試算引擎的輸入／輸出結構。

輸入欄位對應設計圖的 8 題，但為了「精算」補上兩個必要子欄位：
- disadvantage：低收／中低收身分（決定級距與經濟弱勢加碼）→ UI 的「家庭所得」題應擴充擷取。
- newlywed：是否為 2 年內新婚（決定新婚加碼）→ UI 的「婚姻狀態」題應擴充擷取。
這些若缺，精算無法成立，故列為必要輸入。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Disadvantage = Literal["none", "mid_low_income", "low_income"]


class CalcInput(BaseModel):
    county: str = Field(..., description="租屋縣市，例：臺北市")
    district: str | None = Field(
        None, description="行政區，例：板橋區；金額依行政區細分之縣市需提供"
    )
    age: int = Field(..., ge=0, description="申請人年齡")
    married: bool = Field(..., description="是否已婚（有配偶同為家庭成員）")
    newlywed: bool = Field(
        False, description="是否為審查基準日前 2 年內新婚（決定新婚加碼）"
    )
    marriage_after_115: bool = Field(
        False, description="是否為 115/1/1（含）後登記結婚（決定新婚倍數 1.3 或 1.5）"
    )
    num_children: int = Field(0, ge=0, description="未成年子女數")
    has_post_115_newborn: bool = Field(
        False, description="是否有 115/1/1（含）後出生之新生兒（決定育兒用高倍數那套）"
    )
    owns_home: bool = Field(..., description="家庭成員是否有自有住宅")
    monthly_income_total: int | None = Field(
        None, ge=0, description="家庭每月總所得（元）；未提供時須以 income_below_threshold 自評"
    )
    income_below_threshold: bool | None = Field(
        None,
        description="所得自評（官方試算同款是/否題）：全家每月總所得是否低於門檻；"
        "提供 monthly_income_total 時免填、以精確金額為準",
    )
    household_size: int | None = Field(
        None, ge=1, description="家庭成員人數；未提供時以 本人+配偶+子女 推估"
    )
    housing_legal: bool = Field(
        ..., description="租屋是否為合法住宅（具房屋稅籍且已保存登記或有合法證明）"
    )
    other_housing_subsidy: bool = Field(
        ..., description="是否正接受政府其他住宅補助（社宅、包租代管等）"
    )
    disadvantage: Disadvantage = Field(
        "none", description="經濟弱勢身分：無／中低收入戶／低收入戶"
    )
    social_disadvantage: bool = Field(
        False, description="是否具社會弱勢身分（如身障、原民、特境等）"
    )

    def effective_household_size(self) -> int:
        if self.household_size is not None:
            return self.household_size
        return 1 + (1 if self.married else 0) + self.num_children

    @model_validator(mode="after")
    def _income_provided(self):
        if self.monthly_income_total is None and self.income_below_threshold is None:
            raise ValueError("monthly_income_total 與 income_below_threshold 至少須提供一項")
        return self


class CalcStep(BaseModel):
    """一個可讀的計算／判定步驟，供前端呈現『完整計算式』與逐項出處。"""

    label: str
    detail: str
    source_url: str | None = None


class EstimateCitation(BaseModel):
    """試算結果的個人化法規引用：依使用者輸入選出的原文段落與逐字支撐句。"""

    n: int
    law_name: str
    ref: str
    url: str
    revised: str
    text: str
    quote: str | None = Field(None, description="原文中逐字存在的支撐句，前端整句標亮")


class CalcResult(BaseModel):
    eligible: bool
    ineligible_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    level: int | None = Field(None, description="補貼分級 1/2/3")
    base_amount: int | None = None
    multiplier: float | None = None
    multiplier_reason: str | None = None
    estimated_amount: int | None = Field(
        None, description="估算每月補貼金額（基礎金額 × 加碼倍數）"
    )

    steps: list[CalcStep] = Field(default_factory=list)
    citations: list[EstimateCitation] = Field(
        default_factory=list,
        description="依輸入個人化的法規引用（左欄來源面板用），由 API 層組裝",
    )
    rule_version: str
    sources: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "本結果為非官方試算、僅供參考。實際核定資格與金額以各直轄市、縣（市）"
        "政府受理審查結果為準。"
    )

    @model_validator(mode="after")
    def _dedupe_sources(self):
        self.sources = list(dict.fromkeys(self.sources))
        return self
