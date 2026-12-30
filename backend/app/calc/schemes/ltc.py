"""長照給付方案（ltc 主題）。

失能等級由照管中心評估核定、使用者只能填「已核定值」——未評估者永遠
missing_info 並導去 1966，這是刻意設計（確定性規則不猜等級）。
部分負擔身分別依辦法第 14 條由 disadvantage 推導（114 修正後列冊低收
與中低收同屬第一類）；第二類（中低收老津第二款／身障生活補助）無法由
現有欄位推得，一般戶以第三類計並在 warnings 揭露。
"""

from __future__ import annotations

from app.calc.schemes.base import Citer, FieldSpec, Quote, collect_missing
from app.calc.schemes.loader import load_scheme_rules
from app.schemas.calc_io import CalcStep
from app.schemas.profile import Profile
from app.schemas.scan_io import SchemeResult
from app.schemas.scheme_rules import LtcRules

_LAW_MAIN = "長期照顧服務申請及給付辦法"       # 本文節選（第7條、第14條）
_LAW_TABLES = "長期照顧服務申請及給付辦法附表"  # 附表二/四/五
_LAW_1966 = "長照服務項目與給付"               # 1966 專區彙整（住宿機構補助）

_QUOTES: dict[str, Quote] = {
    "eligibility": (_LAW_MAIN, "第7條", "第一級為身體或心智未失能者，不納入本辦法給付範圍"),
    "class_def": (_LAW_MAIN, "第14條", "一、第一類：列冊之低收入戶、中低收入戶"),
    "copay_table": (_LAW_TABLES, "附表五", "照顧及專業服務（B、C 碼）部分負擔比率：第一類 0%；第二類 5%；第三類 16%。"),
    "copay_respite": (_LAW_TABLES, "附表五", "家庭照顧者支持服務之喘息服務（G 碼）部分負擔比率：第一類 0%；第二類 5%；第三類 16%。"),
    "residential_general": (_LAW_1966, "住宿式", "依稅率級距給予最高每人每年6萬元之補助"),
    "residential_l4": (_LAW_1966, "住宿式", "調增補助為每人每年12萬元，並取消排富規定"),
    # 各等級額度（附表二逐列轉寫，每級一列；數字與規則表的一致性由對帳測試把關）
    **{
        f"care_{level}": (_LAW_TABLES, "附表二", f"{label}：照顧及專業服務（B、C 碼）每月給付額度 {amount} 元")
        for level, (label, amount) in {
            2: ("第二級", "10,020"), 3: ("第三級", "15,460"), 4: ("第四級", "18,580"),
            5: ("第五級", "24,100"), 6: ("第六級", "28,070"), 7: ("第七級", "32,090"),
            8: ("第八級", "36,180"),
        }.items()
    },
}

_CLASS_LABEL = {1: "第一類（免部分負擔）", 2: "第二類", 3: "第三類（一般戶）"}


class LtcScheme:
    id = "ltc"
    name = "長照服務給付（長照3.0）"
    topic = "ltc"

    def required_fields(self, profile: Profile) -> list[FieldSpec]:
        specs = [
            FieldSpec(
                "care_level", "失能等級",
                hint="長照需要等級（1-8）須由照管中心評估核定；尚未評估可撥 1966 申請",
            ),
            FieldSpec("disadvantage", "經濟弱勢身分", hint="決定部分負擔比率（第一/三類）"),
        ]
        # 住宿機構補助：等級未達免排富門檻時，需要稅率排富資訊
        if profile.uses_residential_care:
            rules = _rules()
            level = profile.care_level
            if level is not None and 2 <= level < rules.residential.min_level_no_meanstest:
                specs.append(
                    FieldSpec(
                        "tax_rate_below_20", "綜所稅稅率是否未達 20%",
                        hint="住宿式機構補助（6 萬/年）的排富條件",
                    )
                )
        return specs

    def evaluate(self, profile: Profile) -> SchemeResult:
        rules = _rules()
        missing = collect_missing(profile, self.required_fields(profile))
        if missing:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="missing_info", missing_fields=missing,
                rule_version=rules.rule_version,
            )

        citer = Citer(self.topic, _QUOTES)
        citer.add("eligibility")
        level = profile.care_level
        if level not in rules.care_monthly:  # 第 1 級（未失能）不納入給付
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="ineligible",
                reasons=[f"長照需要等級第 {level} 級（未失能）不納入給付範圍"],
                citations=citer.build(),
                rule_version=rules.rule_version, sources=[rules.source_url],
            )

        steps: list[CalcStep] = []
        warnings: list[str] = []
        monthly = rules.care_monthly[level]

        citer.add(f"care_{level}")
        limits_link = citer.link(f"care_{level}")  # 附表二那一頁同時列出四種額度
        steps.append(
            CalcStep(
                label="照顧及專業服務額度",
                detail=f"第 {level} 級每月給付額度 {monthly:,} 元（B、C 碼）",
                source_url=limits_link,
            )
        )

        # 部分負擔（第 14 條身分別 × 附表五比率）
        citer.add("class_def")
        citer.add("copay_table")
        citer.add("copay_respite")
        cls = rules.identity_class_map[profile.disadvantage]
        care_pct = getattr(rules.copay_percent.care, f"class_{cls}")
        respite_pct = getattr(rules.copay_percent.respite, f"class_{cls}")
        steps.append(
            CalcStep(
                label="部分負擔",
                detail=(
                    f"身分別{_CLASS_LABEL[cls]}：照顧及專業服務自付 {care_pct}%、"
                    f"喘息服務自付 {respite_pct}%"
                    + (f"（額度用滿每月約自付 {monthly * care_pct // 100:,} 元）" if care_pct else "")
                ),
                source_url=citer.link("copay_table"),
            )
        )
        if cls == 3:
            warnings.append(
                "若領有中低收入老人生活津貼（第二款）或身心障礙者生活補助，屬第二類、"
                "部分負擔比率較低，本試算未細分。"
            )

        # 其餘三包（額度固定，據實列出）
        respite = (
            rules.respite_yearly.levels_7_8
            if level >= 7
            else rules.respite_yearly.levels_2_6
        )
        steps.append(
            CalcStep(
                label="喘息服務",
                detail=f"每年額度 {respite:,} 元（G 碼，第 {level} 級適用）",
                source_url=limits_link,
            )
        )
        t = rules.transport_monthly
        steps.append(
            CalcStep(
                label="交通接送",
                detail=(
                    f"每月 {min(t.values()):,}–{max(t.values()):,} 元，"
                    "依居住地分區（附表三）而定（D 碼）"
                ),
                source_url=limits_link,
            )
        )
        steps.append(
            CalcStep(
                label="輔具及居家無障礙",
                detail=(
                    f"每 3 年 {rules.assistive_3yr:,} 元（第一組）；"
                    f"第二組 {rules.assistive_3yr_group2:,} 元"
                    "（115/7/1 起，含居家無障礙上限 2 萬）（E、F 碼）"
                ),
                source_url=limits_link,
            )
        )

        # 住宿式機構補助（required_fields 已確保需要稅率時已填）
        if profile.uses_residential_care:
            res = rules.residential
            if level >= res.min_level_no_meanstest:
                citer.add("residential_l4")
                steps.append(
                    CalcStep(
                        label="住宿式機構補助",
                        detail=(
                            f"長照需要等級達 {res.min_level_no_meanstest} 級以上："
                            f"每人每年 {res.level4_up_yearly:,} 元（免排富）"
                        ),
                        source_url=citer.link("residential_l4"),
                    )
                )
            elif profile.tax_rate_below_20:
                citer.add("residential_general")
                steps.append(
                    CalcStep(
                        label="住宿式機構補助",
                        detail=(
                            f"綜所稅稅率未達 {res.tax_rate_threshold}%："
                            f"每人每年最高 {res.general_yearly:,} 元"
                        ),
                        source_url=citer.link("residential_general"),
                    )
                )
            else:
                warnings.append(
                    f"住宿式機構補助設有排富：稅率達 {res.tax_rate_threshold}% 且等級未達 "
                    f"{res.min_level_no_meanstest} 級者不符（其餘長照給付不受影響）。"
                )

        return SchemeResult(
            scheme_id=self.id, name=self.name, topic=self.topic,
            status="eligible",
            estimated_amount=monthly,
            amount_unit="每月額度",
            reasons=[f"長照需要等級第 {level} 級：每月照顧及專業服務額度 {monthly:,} 元"],
            warnings=warnings,
            steps=steps,
            citations=citer.build(),
            rule_version=rules.rule_version,
            sources=[rules.source_url, rules.residential.source_url],
        )


def _rules() -> LtcRules:
    return load_scheme_rules("ltc", LtcRules)
