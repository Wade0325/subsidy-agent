"""租金補貼規則表 schema（版本化、可對帳、完全比照官方附表）。

資料維度：
- 附表一：各縣市所得門檻（3.0 倍 / 婚育 3.5 倍）。
- 附表五：各縣市「每月補貼金額上限」，部分縣市依「行政區」再細分 → AmountGroup。
- 附表六：加碼倍數，依「登記結婚 / 生育日期」分兩套，另有單身青年類別 → BonusRules。

純資料結構，不含任何計算邏輯（計算在 calc/engine.py）。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class LevelAmounts(BaseModel):
    """第 1/2/3 級每戶每月最高基礎補貼金額（元）。來源：附表五。"""

    level_1: int
    level_2: int
    level_3: int


class AmountGroup(BaseModel):
    """一組行政區共用的補貼金額。districts 為 None 代表適用全縣市。"""

    districts: list[str] | None = Field(
        None, description="適用之行政區；None 代表整個縣市單一級距"
    )
    amounts: LevelAmounts

    def matches(self, district: str | None) -> bool:
        if self.districts is None:
            return True
        return district in self.districts


class IncomeThreshold(BaseModel):
    """家庭成員平均每人每月所得上限（元）。來源：附表一。"""

    normal: int = Field(..., description="一般家庭：最低生活費 3.0 倍")
    married_or_child: int = Field(..., description="新婚／育兒家庭：3.5 倍")


class CountyRule(BaseModel):
    county: str
    rule_version: str
    income_threshold: IncomeThreshold
    amount_groups: list[AmountGroup]
    rent_cap: int | None = Field(None, description="附表二租金上限，待補")
    income_source_url: str = Field(..., description="附表一門檻數字的官方網頁（點開即可檢視，非下載連結）")
    amount_source_url: str = Field(..., description="附表五級距金額的官方網頁（點開即可檢視，非下載連結）")
    verified: bool = False
    note: str | None = None

    def resolve_amounts(self, district: str | None) -> LevelAmounts | None:
        """依行政區取得對應級距金額；找不到相符行政區時回傳 None。"""
        # 先找有指定行政區且相符者，再退回全縣市預設（districts=None）
        for g in self.amount_groups:
            if g.districts is not None and g.matches(district):
                return g.amounts
        for g in self.amount_groups:
            if g.districts is None:
                return g.amounts
        return None

    def requires_district(self) -> bool:
        """此縣市是否需要指定行政區才能定金額。"""
        has_district_groups = any(g.districts is not None for g in self.amount_groups)
        has_default = any(g.districts is None for g in self.amount_groups)
        return has_district_groups and not has_default


class ChildScale(BaseModel):
    """育兒加碼倍數級距。"""

    per_count: dict[int, float]
    increment_beyond_max: float

    def multiplier(self, n: int) -> float:
        max_listed = max(self.per_count)
        if n in self.per_count:
            return self.per_count[n]
        if n > max_listed:
            return self.per_count[max_listed] + (n - max_listed) * self.increment_beyond_max
        lower = max(k for k in self.per_count if k <= n)
        return self.per_count[lower]


class NewlywedBonus(BaseModel):
    """新婚加碼，依登記結婚日期。"""

    before_115: float = Field(..., description="114/12/31（含）前登記結婚")
    after_115: float = Field(..., description="115/1/1（含）後登記結婚")


class BonusRules(BaseModel):
    """全國一致的加碼倍數規則。來源：附表六。多重身分擇高補貼。"""

    rule_version: str
    single_youth: float = Field(..., description="單身青年加碼倍數")
    newlywed: NewlywedBonus
    child_before_115: ChildScale = Field(..., description="114/12/31 前育有未成年子女")
    child_after_115: ChildScale = Field(..., description="115/1/1 後新生兒出生")
    economically_disadvantaged: float
    socially_disadvantaged: float
    stacking_take_max: bool = Field(True, description="附表六註1：擇高補貼")
    source_url: str
    verified: bool = False
    note: str | None = None


class Annexes(BaseModel):
    """作業規定的附表編號。改版時附表會增刪，編號跟著移動，所以和數字一起放在規則表。"""

    income: str = Field(..., description="所得基準")
    amount: str = Field(..., description="各級距的每月補貼金額上限")
    bonus: str = Field(..., description="加碼倍數")


class RuleSet(BaseModel):
    rule_version: str
    annexes: Annexes
    bonus: BonusRules
    counties: dict[str, CountyRule]
    default_county_key: str = Field(
        "其餘縣（市）", description="未列名縣市套用之預設規則 key"
    )

    def county(self, name: str) -> CountyRule | None:
        rule = self.counties.get(name)
        if rule is not None:
            return rule
        return self.counties.get(self.default_county_key)

    def is_named(self, name: str) -> bool:
        return name in self.counties
