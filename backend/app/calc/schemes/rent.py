"""租金補貼方案：包住既有確定性引擎的轉接層。

engine.py／cite.py／/api/estimate 一行不動；此層只負責：
1. 宣告必要欄位（缺欄回 missing_info，不建 CalcInput——它的 model_validator
   會對「所得二擇一皆缺」直接拋錯，必須先驗缺欄、後建輸入）。
2. 欄位齊全時組 CalcInput 呼叫原引擎與原引用組裝，映射成 SchemeResult。
"""

from __future__ import annotations

from app.calc.cite import build_estimate_citations
from app.calc.engine import estimate
from app.calc.loader import latest_ruleset
from app.calc.schemes.base import Citer, FieldSpec, Quote, collect_missing
from app.schemas.calc_io import CalcInput
from app.schemas.profile import Profile
from app.schemas.scan_io import SchemeResult

# 民法成年年齡；作業規定第四點要求申請人「已成年」（未成年特例見 warnings）
_ADULT_AGE = 18

_QUOTES: dict[str, Quote] = {
    "adult": (
        "三百億元中央擴大租金補貼專案計畫作業規定",
        "第四點",
        "已成年（無完全行為能力者，得由法定代理人代為申請）",
    ),
}


class RentScheme:
    id = "rent"
    name = "300億中央擴大租金補貼"
    topic = "rent"

    def required_fields(self, profile: Profile) -> list[FieldSpec]:
        specs = [
            FieldSpec("county", "租屋縣市"),
            FieldSpec("age", "年齡"),
            FieldSpec("owns_home", "是否有自有住宅"),
            FieldSpec("housing_legal", "租屋是否為合法住宅"),
            FieldSpec("other_housing_subsidy", "是否領有其他住宅補助"),
        ]
        # 金額依行政區細分的縣市須選行政區
        if profile.county:
            rule = latest_ruleset().county(profile.county)
            if rule is not None and rule.requires_district():
                specs.append(FieldSpec("district", "行政區"))
        # 所得二擇一（精確金額或門檻自評），兩者皆缺才算缺
        if profile.monthly_income_total is None and profile.income_below_threshold is None:
            specs.append(
                FieldSpec(
                    "income_below_threshold",
                    "家庭所得",
                    hint="填全家每月總所得金額，或回答是否低於所得門檻（擇一）",
                )
            )
        return specs

    def evaluate(self, profile: Profile) -> SchemeResult:
        rules = latest_ruleset()

        # 排除條件先用「已填欄位」跑：未成年直接不符（第四點），不再要求其他欄位。
        # 引擎不動——這條資格在 engine.py 沒有實作，補在轉接層
        if profile.age is not None and profile.age < _ADULT_AGE:
            citer = Citer(self.topic, _QUOTES)
            citer.add("adult")
            citations = citer.build()
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="ineligible",
                reasons=[f"申請人須已成年（滿 {_ADULT_AGE} 歲；你 {profile.age} 歲）"],
                warnings=[
                    "未成年如屬安置結束無法返家、或由外國人等行使監護權之特例仍可申請；"
                    "無完全行為能力者得由法定代理人代為申請（作業規定第四點）。"
                ],
                citations=citations,
                rule_version=rules.rule_version,
                sources=[c.url for c in citations],
            )

        missing = collect_missing(profile, self.required_fields(profile))
        if missing:
            return SchemeResult(
                scheme_id=self.id,
                name=self.name,
                topic=self.topic,
                status="missing_info",
                missing_fields=missing,
                rule_version=rules.rule_version,
            )

        inp = CalcInput(
            county=profile.county,
            district=profile.district,
            age=profile.age,
            married=profile.married or False,
            newlywed=profile.newlywed or False,
            marriage_after_115=profile.marriage_after_115 or False,
            num_children=profile.num_children or 0,
            has_post_115_newborn=profile.has_post_115_newborn or False,
            owns_home=profile.owns_home,
            monthly_income_total=profile.monthly_income_total,
            income_below_threshold=profile.income_below_threshold,
            household_size=profile.household_size,
            housing_legal=profile.housing_legal,
            other_housing_subsidy=profile.other_housing_subsidy,
            disadvantage=profile.disadvantage or "none",
            social_disadvantage=profile.social_disadvantage or False,
        )
        result = estimate(inp, rules)
        reasons = (
            list(result.ineligible_reasons)
            if not result.eligible
            else [f"第 {result.level} 級基礎 {result.base_amount:,} 元，{result.multiplier_reason}"]
        )
        return SchemeResult(
            scheme_id=self.id,
            name=self.name,
            topic=self.topic,
            status="eligible" if result.eligible else "ineligible",
            estimated_amount=result.estimated_amount,
            amount_unit="每月" if result.eligible else None,
            reasons=reasons,
            warnings=result.warnings,
            steps=result.steps,
            citations=build_estimate_citations(inp, result),
            rule_version=result.rule_version,
            sources=result.sources,
        )
