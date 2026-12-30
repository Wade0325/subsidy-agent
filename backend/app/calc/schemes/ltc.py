"""長照給付方案（ltc 主題）：兩種補助放在同一張卡片，同一個月只能用一種。

居家、社區等長照服務（長期照顧服務申請及給付辦法）看失能等級。等級由照管中心
評估核定、使用者只能填「已核定值」——未評估者 missing_info 並導去 1966，這是刻意
設計（確定性規則不猜等級）。部分負擔身分別依辦法第 14 條由 disadvantage 推導（114
修正後列冊低收與中低收同屬第一類）；第二類（中低收老津第二款／身障生活補助）無法由
現有欄位推得，一般戶以第三類計並在 warnings 揭露。

住宿式機構補助（住宿式服務機構使用者補助方案）的等級只是其中一個條件：有中度以上
身心障礙證明，或 112 年以前就入住的人，沒有評估過等級也能判定。
"""

from __future__ import annotations

from app.calc.schemes.base import Citer, FieldSpec, Quote, collect_missing
from app.calc.schemes.loader import load_scheme_rules
from app.schemas.calc_io import CalcStep
from app.schemas.profile import Profile
from app.schemas.scan_io import SchemeResult
from app.schemas.scheme_rules import LtcResidential, LtcRules

_LAW_MAIN = "長期照顧服務申請及給付辦法"       # 本文節選（第7條、第14條）
_LAW_TABLES = "長期照顧服務申請及給付辦法附表"  # 附表二/四/五
_LAW_RESIDENTIAL = "住宿式服務機構使用者補助方案"  # 115 年 8 月 28 日核定本

_QUOTES: dict[str, Quote] = {
    "eligibility": (_LAW_MAIN, "第7條", "第一級為身體或心智未失能者，不納入本辦法給付範圍"),
    "class_def": (_LAW_MAIN, "第14條", "一、第一類：列冊之低收入戶、中低收入戶"),
    "copay_table": (_LAW_TABLES, "附表五", "照顧及專業服務（B、C 碼）部分負擔比率：第一類 0%；第二類 5%；第三類 16%。"),
    "copay_respite": (_LAW_TABLES, "附表五", "家庭照顧者支持服務之喘息服務（G 碼）部分負擔比率：第一類 0%；第二類 5%；第三類 16%。"),
    "residential_severe": (
        _LAW_RESIDENTIAL, "伍、二至五",
        "住宿式服務機構使用者補助／中、重度失能：補助金額 15,000 元/每月；資格認定條件為以下擇一："
        "1.經評估長照需要等級達 4 級以上、2.持有身心障礙證明中度以上",
    ),
    "residential_existing": (
        _LAW_RESIDENTIAL, "伍、二至五",
        "住宿式服務機構使用者補助／既有住民：補助金額 5,000 元/每月；資格認定條件：112 年 1 月 1 日前(不含)"
        "已實際入住機構，並持續入住至補助計算期間之既有住民未經評估或經評估未達 4 級者",
    ),
    "residential_exclusive": (_LAW_RESIDENTIAL, "伍、六", "領取本補助之月份不得使用前開辦法之服務"),
    "residential_from": (_LAW_RESIDENTIAL, "伍、一(二)3", "其入住日數自提出補助申請日起算"),
    "residential_until": (_LAW_RESIDENTIAL, "陸、一(一)至(三)", "申請受理期限至當年度 12 月 16 日止"),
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
        rules = _rules()
        level = profile.care_level
        if level is None and _residential(profile, rules.residential):
            return []  # 沒評估過等級，但住宿式機構補助已經確定符合

        specs = [
            FieldSpec(
                "care_level", "失能等級",
                hint="長照需要等級（1-8）須由照管中心評估核定；尚未評估可撥 1966 申請",
            )
        ]
        if level is None or level in rules.care_monthly:
            specs.append(
                FieldSpec("disadvantage", "經濟弱勢身分", hint="決定部分負擔比率（第一/三類）")
            )
        if profile.uses_residential_care and (level is None or level < rules.residential.min_level):
            specs.append(
                FieldSpec(
                    "residential_basis", "住宿式機構補助資格",
                    hint="有中度以上身心障礙證明，或 "
                    f"{rules.residential.existing_resident_before}前就入住的人，沒有評估過等級也能申請",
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

        res = rules.residential
        citer = Citer(self.topic, _QUOTES)
        steps: list[CalcStep] = []
        reasons: list[str] = []
        warnings: list[str] = []

        level = profile.care_level
        quota = rules.care_monthly.get(level) if level is not None else None  # 第 1 級（未失能）沒有額度
        residential = _residential(profile, res)
        if residential:
            basis, amount = residential
            reasons.append(f"住宿式機構補助：{basis}，每月最高 {amount:,} 元")
            self._add_residential(basis, amount, quota is not None, res, citer, steps, warnings)
        elif profile.uses_residential_care:
            not_met = (
                f"住宿式機構補助不符合：等級未達 {res.min_level} 級、沒有中度以上身心障礙證明，"
                f"也不是 {res.existing_resident_before}前就入住"
            )
            if quota is None:
                reasons.append(not_met)
            else:
                citer.add("residential_exclusive")
                warnings.append(
                    f"{not_met}。住在住宿式機構的人也不適用居家、社區、喘息等長照服務，"
                    "這裡的額度是住在家裡時用的。"
                )

        if quota is not None and level is not None:
            reasons.append(f"長照需要等級第 {level} 級：每月照顧及專業服務額度 {quota:,} 元")
            self._add_home_care(profile, level, quota, rules, citer, steps, warnings)
        elif not residential:
            citer.add("eligibility")
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="ineligible",
                reasons=[f"長照需要等級第 {level} 級（未失能）不納入給付範圍", *reasons],
                citations=citer.build(),
                rule_version=rules.rule_version, sources=[rules.source_url],
            )

        return SchemeResult(
            scheme_id=self.id, name=self.name, topic=self.topic,
            status="eligible",
            estimated_amount=residential[1] if residential else quota,
            amount_unit="每月最高" if residential else "每月額度",
            reasons=reasons,
            warnings=warnings,
            steps=steps,
            citations=citer.build(),
            rule_version=rules.rule_version,
            sources=[rules.source_url, res.source_url],
        )

    def _add_residential(
        self, basis: str, amount: int, has_quota: bool, res: LtcResidential,
        citer: Citer, steps: list[CalcStep], warnings: list[str],
    ) -> None:
        severe = amount == res.monthly
        citer.add("residential_severe" if severe else "residential_existing")
        steps.append(
            CalcStep(
                label="住宿式機構補助",
                detail=(
                    f"{basis}：每月 {amount:,} 元，一年最高 {amount * 12:,} 元。"
                    "當月住滿一半以上的日數才算一個月，金額以自付的住宿費為上限"
                ),
                source_url=res.source_url,
            )
        )
        if not severe:
            warnings.append(
                f"評估後等級達 {res.min_level} 級以上，或取得中度以上身心障礙證明時，"
                f"改為每月 {res.monthly:,} 元，要重新申請。"
            )
        citer.add("residential_exclusive")
        warnings.append(
            "領住宿式機構補助的月份，不能再用居家、社區、喘息等長照服務"
            + ("；判定依據裡的服務額度，是沒有住機構時用的。" if has_quota else "。")
        )
        citer.add("residential_from")
        citer.add("residential_until")
        warnings.append(
            f"入住天數從申請日開始算，住進機構後要儘早申請；當年度的申請到 {res.apply_until}為止。"
        )
        warnings.append(
            "已經在領身心障礙者住宿式照顧費用補助的人，原則上不能改領這一項；"
            f"有中度以上身心障礙證明的，可以另外申請每月 {res.disability_addon_monthly:,} 元的加碼補助。"
        )

    def _add_home_care(
        self, profile: Profile, level: int, quota: int, rules: LtcRules,
        citer: Citer, steps: list[CalcStep], warnings: list[str],
    ) -> None:
        """居家、社區等長照服務的額度與部分負擔（附表二、附表五）。"""
        citer.add("eligibility")
        citer.add(f"care_{level}")
        steps.append(
            CalcStep(
                label="照顧及專業服務額度",
                detail=f"第 {level} 級每月給付額度 {quota:,} 元（B、C 碼）",
                source_url=rules.source_url,
            )
        )

        # 部分負擔（第 14 條身分別 × 附表五比率）
        citer.add("class_def")
        citer.add("copay_table")
        citer.add("copay_respite")
        assert profile.disadvantage is not None  # required_fields 已確保有填
        cls = rules.identity_class_map[profile.disadvantage]
        care_pct = getattr(rules.copay_percent.care, f"class_{cls}")
        respite_pct = getattr(rules.copay_percent.respite, f"class_{cls}")
        steps.append(
            CalcStep(
                label="部分負擔",
                detail=(
                    f"身分別{_CLASS_LABEL[cls]}：照顧及專業服務自付 {care_pct}%、"
                    f"喘息服務自付 {respite_pct}%"
                    + (f"（額度用滿每月約自付 {quota * care_pct // 100:,} 元）" if care_pct else "")
                ),
                source_url=rules.source_url,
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
                source_url=rules.source_url,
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
                source_url=rules.source_url,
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
                source_url=rules.source_url,
            )
        )


def _residential(profile: Profile, res: LtcResidential) -> tuple[str, int] | None:
    """住宿式機構補助：（符合的資格, 每月金額）；沒有入住、不符合或還不能判定時 None。"""
    if not profile.uses_residential_care:
        return None
    level = profile.care_level
    if level is not None and level >= res.min_level:
        return f"長照需要等級第 {level} 級", res.monthly
    if profile.residential_basis == "disability_moderate":
        return "持有中度以上身心障礙證明", res.monthly
    if profile.residential_basis == "resident_before_112":
        return f"{res.existing_resident_before}前就已入住", res.existing_resident_monthly
    return None


def _rules() -> LtcRules:
    return load_scheme_rules("ltc", LtcRules)
