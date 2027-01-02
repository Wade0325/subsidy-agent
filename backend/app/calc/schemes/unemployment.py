"""就業保險失業給付（career 主題）。

金額算式：min(平均月投保薪資, 上限) × (60% + 10% × min(眷屬數, 2))，
最長 6 個月；離職退保時滿 45 歲或領有身心障礙證明者 9 個月。
平均低於分級表第 1 級時照填的金額算：部分工時與庇護性就業有較低的級距，
新制施行前的月份第 1 級也比較低，拉高到第 1 級會把金額算多。
數字全部來自 unemployment-v*.yaml；引句規則同 pioneer.py（勿跨換行）。
"""

from __future__ import annotations

from app.calc.schemes.base import Citer, FieldSpec, Quote, collect_missing
from app.calc.schemes.loader import load_scheme_rules
from app.schemas.calc_io import CalcStep
from app.schemas.profile import Profile
from app.schemas.scan_io import SchemeResult
from app.schemas.scheme_rules import UnemploymentRules

_QUOTES: dict[str, Quote] = {
    "insured_age": ("就業保險法", "第5條", "年滿十五歲以上之下列受僱勞工"),
    "pension_received": ("就業保險法", "第5條", "已領取勞工保險老年給付或公教人員保險養老給付。"),
    "eligibility": ("就業保險法", "第11條", "失業給付：被保險人於非自願離職辦理退保當日前三年內，保險年資"),
    "ratio": ("就業保險法", "第16條", "百分之六十按月發給，最長發給六個月"),
    "extended": ("就業保險法", "第16條", "已年滿四十五歲或領有社政主管機關核發之身心障礙證明者"),
    "dependents": ("就業保險法", "第19-1條", "百分之十加給給付或津貼，最多計至百分之二十"),
    "salary_cap": ("就業保險投保薪資分級表",
                   "就業保險投保薪資分級表（失業給付每月最多領多少，按月投保薪資計算；最高一級 50,600 元）",
                   "第12級：月薪資總額 48,201 元以上，月投保薪資 50,600 元。"),
}


class UnemploymentScheme:
    id = "unemployment"
    name = "就業保險失業給付"
    topic = "career"

    def required_fields(self, profile: Profile) -> list[FieldSpec]:
        specs = [FieldSpec("employment_status", "就業狀態")]
        # 非「非自願離職」已確定不符，不再追問年資與薪資
        if profile.employment_status == "involuntary_unemployed":
            cap = load_scheme_rules("unemployment", UnemploymentRules).benefit.insured_salary_cap
            specs += [
                FieldSpec("age", "年齡"),
                FieldSpec(
                    "ei_years", "就保年資",
                    hint="離職退保前 3 年內的就業保險年資合計（年）",
                ),
                FieldSpec(
                    "avg_insured_salary", "平均月投保薪資",
                    hint=f"離職前 6 個月平均月投保薪資，約等於月薪（上限 {cap:,} 元）",
                ),
            ]
        return specs

    def evaluate(self, profile: Profile) -> SchemeResult:
        rules = load_scheme_rules("unemployment", UnemploymentRules)
        b, previous = rules.benefit, rules.previous
        starts = previous.replaced_on
        new_year = starts.year - 1911
        citer = Citer(self.topic, _QUOTES)
        reasons: list[str] = []
        warnings: list[str] = []

        # 排除條件先用「已填欄位」跑：足以判定不符就直接回 ineligible，
        # 不再要求其他欄位（如 1 歲幼兒不必先填就業狀態才知道不適用）
        if profile.age is not None and profile.age < b.insured_age_min:
            citer.add("insured_age")
            reasons.append(
                f"就業保險納保對象為年滿 {b.insured_age_min} 歲以上之受僱勞工（你 {profile.age} 歲）"
            )
        if (
            profile.employment_status is not None
            and profile.employment_status != "involuntary_unemployed"
        ):
            citer.add("eligibility")
            label = "目前在職" if profile.employment_status == "employed" else "自願離職"
            reasons.append(f"失業給付限「非自願離職」者申請（你為{label}）")
        elif profile.ei_years is not None and profile.ei_years < 1:
            citer.add("eligibility")
            reasons.append(
                f"離職退保前 3 年內就保年資合計 {profile.ei_years} 年，未滿 1 年"
            )

        if reasons:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="ineligible", reasons=reasons, warnings=warnings,
                citations=citer.build(),
                rule_version=rules.rule_version, sources=[b.source_url],
            )

        missing = collect_missing(profile, self.required_fields(profile))
        if missing:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="missing_info", missing_fields=missing,
                rule_version=rules.rule_version,
            )

        citer.add("eligibility")
        steps: list[CalcStep] = []

        if profile.age > previous.insured_age_max:
            citer.add("insured_age")
            citer.add("pension_received")
            warnings.append(
                f"超過 {previous.insured_age_max} 歲的人從 {new_year} 年 {starts.month} 月 {starts.day} 日起"
                "才納入就業保險，"
                f"在那之前超過 {previous.insured_age_max} 歲的工作期間不算就保年資，"
                f"{new_year - 1} 年底以前離職、當時已超過 {previous.insured_age_max} 歲的人不能請領；"
                "已領過勞工保險老年給付或公教人員保險養老給付的人不能參加，也就不能請領。以勞保局認定為準。"
            )

        # 投保薪資採計（分級表上限）
        salary_used = min(profile.avg_insured_salary, b.insured_salary_cap)
        citer.add("salary_cap")
        note = ""
        if profile.avg_insured_salary > b.insured_salary_cap:
            note = f"（超過分級表上限，以 {b.insured_salary_cap:,} 元計）"
        steps.append(
            CalcStep(
                label="投保薪資採計",
                detail=f"平均月投保薪資 {profile.avg_insured_salary:,} 元 → 採計 {salary_used:,} 元{note}",
                source_url=b.salary_table_source_url,
            )
        )

        # 給付率＋眷屬加給
        citer.add("ratio")
        if profile.dependents is None:
            dep = 0
            warnings.append(
                f"未填受扶養眷屬數，以 0 計；每一無工作收入之受扶養眷屬可加給 "
                f"{b.dependent_bonus:.0%}、最多 {b.dependent_bonus * b.dependent_max:.0%}。"
            )
        else:
            dep = min(profile.dependents, b.dependent_max)
        ratio_total = b.ratio + b.dependent_bonus * dep
        if dep > 0:
            citer.add("dependents")
            steps.append(
                CalcStep(
                    label="眷屬加給",
                    detail=(
                        f"受扶養眷屬 {profile.dependents} 人 → 加給 {b.dependent_bonus * dep:.0%}"
                        f"（每人 {b.dependent_bonus:.0%}，最多計 {b.dependent_max} 人）"
                    ),
                    source_url=b.source_url,
                )
            )

        if salary_used > previous.insured_salary_cap:
            before = round(previous.insured_salary_cap * ratio_total)
            warnings.append(
                f"這是用 {new_year} 年起的投保薪資上限 {b.insured_salary_cap:,} 元算的。給付看離職當月起"
                f"前 6 個月的平均，{new_year - 1} 年的月份上限是 {previous.insured_salary_cap:,} 元："
                f"{new_year - 1} 年底以前離職的每月約 {before:,} 元，"
                f"前 6 個月有一部分在 {new_year - 1} 年的介於兩者之間。"
                "你填的如果就是這 6 個月投保薪資的平均，金額已經是對的，不用再調整。"
            )

        monthly = round(salary_used * ratio_total)
        steps.append(
            CalcStep(
                label="每月給付",
                detail=f"{salary_used:,} × {ratio_total:.0%} = 每月約 {monthly:,} 元",
                source_url=b.source_url,
            )
        )

        # 給付月數（45 歲或身障延長）
        extended = profile.age >= b.extended_age or bool(profile.social_disadvantage)
        months = b.months_extended if extended else b.months_default
        if extended:
            citer.add("extended")
            why = (
                f"離職退保時已滿 {b.extended_age} 歲"
                if profile.age >= b.extended_age
                else "具社會弱勢身分（延長給付以領有身心障礙證明為準）"
            )
            if profile.age < b.extended_age:
                warnings.append("身心障礙延長給付（9 個月）以領有身心障礙證明為準，社會弱勢身分僅供推估。")
            steps.append(
                CalcStep(label="給付月數", detail=f"{why} → 最長 {months} 個月", source_url=b.source_url)
            )
        else:
            steps.append(
                CalcStep(label="給付月數", detail=f"最長 {months} 個月", source_url=b.source_url)
            )

        # 相關給付（僅說明，不進資格判定）
        rel = rules.related
        steps.append(
            CalcStep(
                label="相關給付",
                detail=(
                    f"參加全日制職訓可改領職業訓練生活津貼（同為投保薪資 "
                    f"{rel.training_allowance_ratio:.0%}、最長 {rel.training_allowance_months} 個月）；"
                    f"提前找到工作並參加就保滿 3 個月，可領尚未請領餘額 "
                    f"{rel.early_reemployment_ratio:.0%} 之提早就業獎助津貼"
                ),
                source_url=rel.source_url,
            )
        )

        return SchemeResult(
            scheme_id=self.id, name=self.name, topic=self.topic,
            status="eligible",
            estimated_amount=monthly,
            amount_unit="每月",
            reasons=[f"非自願離職且就保年資滿 1 年：每月約 {monthly:,} 元、最長 {months} 個月"],
            warnings=warnings,
            steps=steps,
            citations=citer.build(),
            rule_version=rules.rule_version,
            sources=[b.source_url, b.salary_table_source_url],
        )
