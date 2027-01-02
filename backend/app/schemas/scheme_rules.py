"""各方案規則表的資料結構（純資料、無邏輯，比照 schemas/rules.py）。

對應 app/calc/schemes/rules/*.yaml；數字與法規原文的對帳
在 tests/unit/test_rules_conformance_*.py。
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


# ---------- 產業新尖兵＋學習獎勵金（pioneer-v*.yaml）----------

class PioneerProgram(BaseModel):
    """產業新尖兵計畫（FL092538）。"""

    age_min: int
    age_max: int  # 「年滿十五歲至二十九歲」，以開訓日為基準
    training_fee_cap: int = Field(..., description="自付額＋代墊訓練費合計上限（第八點）")
    self_pay: int = Field(..., description="青年自行負擔額（第六點）")
    self_pay_refund_days: int = Field(
        ..., description="結訓後 N 日內依法參加就業保險，可申請自付額補助"
    )
    once_per_person: bool
    source_url: str
    verified: bool


class RewardProgram(BaseModel):
    """失業青年職前訓練獎勵要點（FL094124）：學習獎勵金。"""

    monthly: int = Field(..., description="政策性產業課程每月獎勵金")
    total_cap: int = Field(..., description="合計上限")
    min_monthly_hours: int = Field(..., description="每月訓練總時數下限")
    exclusive_with_unemployment_benefit: bool = Field(
        ..., description="領失業給付或職訓生活津貼期間不得同領"
    )
    source_url: str
    verified: bool


class PioneerRules(BaseModel):
    rule_version: str
    pioneer: PioneerProgram
    reward: RewardProgram


# ---------- 就業保險失業給付（unemployment-v*.yaml）----------

class UnemploymentBenefit(BaseModel):
    insured_age_min: int = Field(..., description="納保年齡下限（就保法第5條；沒有上限）")
    ratio: float = Field(..., description="給付率：平均月投保薪資之比率（就保法第16條）")
    months_default: int
    months_extended: int  # 離職退保時滿 45 歲或領有身心障礙證明
    extended_age: int
    dependent_bonus: float = Field(..., description="每一受扶養眷屬加給比率（第19-1條）")
    dependent_max: int = Field(..., description="眷屬加給最多採計人數（最多計至 20%）")
    insured_salary_cap: int = Field(..., description="投保薪資分級表上限")
    source_url: str
    salary_table_source_url: str
    verified: bool


class UnemploymentPrevious(BaseModel):
    """新制施行前的規定，只用來提醒前 6 個月或投保期間還有一部分在舊制的人。"""

    replaced_on: date = Field(..., description="新制施行日")
    insured_age_max: int = Field(..., description="修正前的納保年齡上限")
    insured_salary_cap: int = Field(..., description="修正前適用的投保薪資上限")


class UnemploymentRelated(BaseModel):
    """相關給付常數（僅供 steps 說明，不進資格判定）。"""

    early_reemployment_ratio: float  # 提早就業獎助：尚未請領餘額之比率（第18條）
    training_allowance_ratio: float  # 職訓生活津貼（第19條）
    training_allowance_months: int
    source_url: str


class UnemploymentRules(BaseModel):
    rule_version: str
    benefit: UnemploymentBenefit
    previous: UnemploymentPrevious
    related: UnemploymentRelated


# ---------- 長照給付（ltc-v*.yaml）----------

class CopayTriple(BaseModel):
    """附表五部分負擔比率（%），依第 14 條身分別第一/二/三類。"""

    class_1: int
    class_2: int
    class_3: int


class LtcCopay(BaseModel):
    care: CopayTriple       # 照顧及專業服務（B、C 碼）
    respite: CopayTriple    # 喘息服務（G 碼）
    assistive: CopayTriple  # 輔具及居家無障礙（E、F 碼）
    transport: dict[str, CopayTriple]  # 交通接送（D 碼）依附表三分區 region_1..4


class LtcRespite(BaseModel):
    levels_2_6: int  # 第 2～6 級每年喘息額度
    levels_7_8: int  # 第 7、8 級


class LtcResidential(BaseModel):
    """住宿式服務機構使用者補助（1966 專區彙整）。"""

    general_yearly: int          # 稅率未達門檻：每人每年上限
    tax_rate_threshold: int      # 綜所稅適用稅率門檻（%）
    level4_up_yearly: int        # 等級達 min_level_no_meanstest 以上：調增且免排富
    min_level_no_meanstest: int
    source_url: str


class LtcRules(BaseModel):
    rule_version: str
    care_monthly: dict[int, int]        # 附表二：等級 2-8 → 每月照顧及專業服務額度
    respite_yearly: LtcRespite
    transport_monthly: dict[str, int]   # 附表二：分區 → 每月交通接送額度
    assistive_3yr: int                  # 附表二：輔具及居家無障礙 第一組／3 年
    assistive_3yr_group2: int           # 第二組（115/7/1 起，含居家無障礙上限 2 萬）
    copay_percent: LtcCopay
    identity_class_map: dict[str, int]  # Profile.disadvantage → 第 14 條身分別類別
    residential: LtcResidential
    source_url: str
    attachments_source_url: str
    verified: bool
