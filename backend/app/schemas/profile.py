"""補助健檢的個人資料模型。

所有方案共用的欄位全集，**每一欄都選填**：缺欄不會 422，而是由各方案
在掃描時回報 missing_info（差哪幾題），引導使用者補填後重掃。
欄位名稱與租補 CalcInput 對齊（前端 localStorage 與 /api/scan 共用此形狀）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Disadvantage = Literal["none", "mid_low_income", "low_income"]
EmploymentStatus = Literal["employed", "voluntary_unemployed", "involuntary_unemployed"]
ResidentialBasis = Literal["disability_moderate", "resident_before_112", "none"]


class Profile(BaseModel):
    # --- 基本（多方案共用）---
    age: int | None = Field(None, ge=0, description="年齡")
    disadvantage: Disadvantage | None = Field(
        None, description="經濟弱勢身分：無／中低收入戶／低收入戶"
    )
    social_disadvantage: bool | None = Field(
        None, description="是否具社會弱勢身分（如身障、原民、特境等）"
    )

    # --- 租屋（對齊 CalcInput，全轉選填）---
    county: str | None = Field(None, description="租屋縣市，例：臺北市")
    district: str | None = Field(None, description="行政區；金額依行政區細分之縣市需提供")
    married: bool | None = Field(None, description="是否已婚")
    newlywed: bool | None = Field(None, description="是否為審查基準日前 2 年內新婚")
    marriage_after_115: bool | None = Field(None, description="是否 115/1/1（含）後登記結婚")
    num_children: int | None = Field(None, ge=0, description="未成年子女數")
    has_post_115_newborn: bool | None = Field(
        None, description="是否有 115/1/1（含）後出生之新生兒"
    )
    owns_home: bool | None = Field(None, description="家庭成員是否有自有住宅")
    monthly_income_total: int | None = Field(None, ge=0, description="家庭每月總所得（元）")
    income_below_threshold: bool | None = Field(
        None, description="所得自評：全家每月總所得是否低於門檻"
    )
    household_size: int | None = Field(None, ge=1, description="家庭成員人數")
    housing_legal: bool | None = Field(None, description="租屋是否為合法住宅")
    other_housing_subsidy: bool | None = Field(
        None, description="是否正接受政府其他住宅補助"
    )

    # --- 職涯 ---
    employment_status: EmploymentStatus | None = Field(
        None, description="就業狀態：在職／自願離職／非自願離職（含待業）"
    )
    is_daytime_student: bool | None = Field(
        None, description="是否為日間部在學學生（產業新尖兵排除條件）"
    )
    pioneer_participated: bool | None = Field(
        None, description="是否曾參加產業新尖兵計畫（參加以一次為限）"
    )
    wants_fulltime_training: bool | None = Field(
        None, description="是否願參加每月訓練時數 100 小時以上之課程（學習獎勵金前提）"
    )
    ei_years: float | None = Field(
        None, ge=0, description="離職退保前 3 年內就業保險年資合計（年）"
    )
    avg_insured_salary: int | None = Field(
        None, ge=0, description="離職前 6 個月平均月投保薪資（約等於月薪）"
    )
    dependents: int | None = Field(
        None, ge=0, description="無工作收入之受扶養眷屬數（配偶、未成年或身障子女等）"
    )

    # --- 長照 ---
    care_level: int | None = Field(
        None, ge=1, le=8, description="照管中心核定之長照需要等級（1-8）；未評估則免填"
    )
    uses_residential_care: bool | None = Field(
        None, description="是否（考慮）入住住宿式服務機構"
    )
    residential_basis: ResidentialBasis | None = Field(
        None,
        description="等級未達 4 級或未評估時，住宿式機構補助的其他資格："
        "中度以上身心障礙證明／112 年 1 月 1 日前已入住／都沒有",
    )
