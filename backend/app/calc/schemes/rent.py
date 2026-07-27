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
from app.calc.schemes.base import FieldSpec, collect_missing
from app.schemas.calc_io import CalcInput
from app.schemas.profile import Profile
from app.schemas.scan_io import SchemeResult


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
