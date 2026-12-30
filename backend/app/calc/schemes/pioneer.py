"""產業新尖兵計畫＋失業青年職前訓練學習獎勵金（career 主題，共用一份規則表）。

散文資格條件寫在 code、數字全部來自 pioneer-v*.yaml；每個判定在當下
記引用 key（_QUOTES 的引句逐字存在於語料，勿跨換行——切塊原文有固定
寬度換行，跨行引句前端 indexOf 對不到）。
"""

from __future__ import annotations

from app.calc.schemes.base import Citer, FieldSpec, Quote, collect_missing
from app.calc.schemes.loader import load_scheme_rules
from app.schemas.calc_io import CalcStep
from app.schemas.profile import Profile
from app.schemas.scan_io import SchemeResult
from app.schemas.scheme_rules import PioneerRules

_QUOTES: dict[str, Quote] = {
    "age": ("產業新尖兵計畫", "第五點", "本計畫補助對象為年滿十五歲至二十九歲之本國籍失業或待業青年。"),
    "not_employed": ("產業新尖兵計畫", "第五點", "訓練期間不得為在職勞工、自營作業者"),
    "once": ("產業新尖兵計畫", "第五點", "青年參加本計畫以一次為限"),
    "student": ("產業新尖兵計畫問答集", "片段", "不含日間部在學學生"),
    "fee": ("產業新尖兵計畫", "第八點", "補助每一參訓青年自付額及訓練單位所代墊之訓練費用"),
    "self_pay": ("產業新尖兵計畫", "第六點", "繳交自行負擔之新臺幣（以下同）一萬元訓練費用"),
    "self_pay_refund": ("產業新尖兵計畫", "第八點", "結訓日次日起九十日內，已依法參加就業保險"),
    "reward_target": ("失業青年職前訓練獎勵要點", "第四點", "本要點獎勵對象為本國籍失業青年，年滿十五歲至二十九歲"),
    "reward_hours": ("失業青年職前訓練獎勵要點", "第四點", "每月訓練總時數應達一百小時以上"),
    "reward_amount": ("失業青年職前訓練獎勵要點", "第五點", "政策性產業課程：每月發給新臺幣八千元"),
    "reward_once": ("失業青年職前訓練獎勵要點", "第四點", "青年依本要點規定領取學習獎勵金，以一次為限。"),
    "reward_exclusive": ("失業青年職前訓練獎勵要點", "第四點", "依法領取失業給付或職業訓練生活津貼期間"),
}


def _rules() -> PioneerRules:
    return load_scheme_rules("pioneer", PioneerRules)


class PioneerScheme:
    id = "pioneer"
    name = "產業新尖兵計畫（訓練費補助）"
    topic = "career"

    def required_fields(self, profile: Profile) -> list[FieldSpec]:
        specs = [
            FieldSpec("age", "年齡"),
            FieldSpec("employment_status", "就業狀態"),
        ]
        # 已知不符（超齡/在職）就不再追問細節，避免缺資料清單塞滿注定無效的題目
        p = _rules().pioneer
        known_out = (
            profile.age is not None and not (p.age_min <= profile.age <= p.age_max)
        ) or profile.employment_status == "employed"
        if not known_out:
            specs += [
                FieldSpec("is_daytime_student", "是否為日間部在學學生"),
                FieldSpec("pioneer_participated", "是否曾參加產業新尖兵計畫"),
            ]
        return specs

    def evaluate(self, profile: Profile) -> SchemeResult:
        rules = _rules()
        p = rules.pioneer
        citer = Citer(self.topic, _QUOTES)
        reasons: list[str] = []

        # 排除條件先用「已填欄位」跑：已足以判定不符就直接回 ineligible，
        # 不再要求其他欄位（如 1 歲幼兒不必先填就業狀態）
        if profile.age is not None and not (p.age_min <= profile.age <= p.age_max):
            citer.add("age")
            reasons.append(
                f"年齡 {profile.age} 歲不在 {p.age_min}–{p.age_max} 歲範圍（以開訓日為基準）"
            )
        if profile.employment_status == "employed":
            citer.add("not_employed")
            reasons.append("訓練期間不得為在職勞工（你目前在職）")
        if profile.is_daytime_student:
            citer.add("student")
            reasons.append("日間部在學學生不適用本計畫")
        if profile.pioneer_participated:
            citer.add("once")
            reasons.append("參加以一次為限（你已參加過）")

        if reasons:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="ineligible", reasons=reasons,
                citations=citer.build(),
                rule_version=rules.rule_version, sources=[p.source_url],
            )

        missing = collect_missing(profile, self.required_fields(profile))
        if missing:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="missing_info", missing_fields=missing,
                rule_version=rules.rule_version,
            )

        # 資料齊全且通過：附上各通過條件的依據
        citer.add("age")
        citer.add("not_employed")
        citer.add("student")
        citer.add("once")
        steps = [
            CalcStep(
                label="訓練費補助",
                detail=f"自付額＋訓練單位代墊訓練費合計最高 {p.training_fee_cap:,} 元",
                source_url=citer.cite("fee"),
            ),
            CalcStep(
                label="自付額",
                detail=f"須先繳自付額 {p.self_pay:,} 元",
                source_url=citer.cite("self_pay"),
            ),
            CalcStep(
                label="自付額退還",
                detail=(
                    f"結訓（出席達 2/3）且結訓日次日起 {p.self_pay_refund_days} 日內"
                    "依法參加就業保險者，可申請退還自付額"
                ),
                source_url=citer.cite("self_pay_refund"),
            ),
        ]
        return SchemeResult(
            scheme_id=self.id, name=self.name, topic=self.topic,
            status="eligible",
            estimated_amount=p.training_fee_cap,
            amount_unit="訓練費上限",
            reasons=[f"{p.age_min}–{p.age_max} 歲失業/待業青年，未參加過本計畫"],
            warnings=["課程以勞動部公告之政策性產業課程為限；年齡與資格以開訓日為基準。"],
            steps=steps,
            citations=citer.build(),
            rule_version=rules.rule_version, sources=[p.source_url],
        )


class TrainingRewardScheme:
    id = "training_reward"
    name = "失業青年職前訓練學習獎勵金"
    topic = "career"

    def required_fields(self, profile: Profile) -> list[FieldSpec]:
        specs = [
            FieldSpec("age", "年齡"),
            FieldSpec("employment_status", "就業狀態"),
        ]
        p = _rules().pioneer
        known_out = (
            profile.age is not None and not (p.age_min <= profile.age <= p.age_max)
        ) or profile.employment_status == "employed"
        if not known_out:
            specs.append(
                FieldSpec(
                    "wants_fulltime_training",
                    "是否願參加每月 100 小時以上之訓練課程",
                    hint="學習獎勵金以參加職前訓練或產業新尖兵課程為前提",
                )
            )
        return specs

    def evaluate(self, profile: Profile) -> SchemeResult:
        rules = _rules()
        r = rules.reward
        citer = Citer(self.topic, _QUOTES)
        reasons: list[str] = []

        # 排除條件先用「已填欄位」跑（原則同 PioneerScheme）
        # 獎勵對象與新尖兵同為 15–29 歲失業青年（數字同一份 yaml 的 pioneer 段）
        if profile.age is not None and not (
            rules.pioneer.age_min <= profile.age <= rules.pioneer.age_max
        ):
            citer.add("reward_target")
            reasons.append(
                f"年齡 {profile.age} 歲不在 {rules.pioneer.age_min}–{rules.pioneer.age_max} 歲範圍"
                "（以開訓日為基準）"
            )
        if profile.employment_status == "employed":
            citer.add("reward_target")
            reasons.append("獎勵對象為失業青年（你目前在職）")
        # 明確答「否」才列為不符原因；未答（None）不算
        if profile.wants_fulltime_training is False:
            citer.add("reward_hours")
            reasons.append(f"每月訓練總時數須達 {r.min_monthly_hours} 小時以上之課程始可領取")

        if reasons:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="ineligible", reasons=reasons,
                citations=citer.build(),
                rule_version=rules.rule_version, sources=[r.source_url],
            )

        missing = collect_missing(profile, self.required_fields(profile))
        if missing:
            return SchemeResult(
                scheme_id=self.id, name=self.name, topic=self.topic,
                status="missing_info", missing_fields=missing,
                rule_version=rules.rule_version,
            )

        citer.add("reward_target")
        citer.add("reward_hours")
        citer.add("reward_amount")
        citer.add("reward_once")
        citer.add("reward_exclusive")
        steps = [
            CalcStep(
                label="學習獎勵金",
                detail=(
                    f"政策性產業課程每月 {r.monthly:,} 元，"
                    f"合計上限 {r.total_cap:,} 元（{r.total_cap // r.monthly} 個月）"
                ),
                source_url=citer.cite("reward_amount"),
            ),
            CalcStep(
                label="時數門檻",
                detail=f"訓練期間每月訓練總時數應達 {r.min_monthly_hours} 小時以上",
                source_url=citer.cite("reward_hours"),
            ),
        ]
        return SchemeResult(
            scheme_id=self.id, name=self.name, topic=self.topic,
            status="eligible",
            estimated_amount=r.monthly,
            amount_unit="每月",
            reasons=[f"參加政策性產業課程期間每月 {r.monthly:,} 元、合計上限 {r.total_cap:,} 元"],
            warnings=[
                "領取以一次為限。",
                "依法領取失業給付或職業訓練生活津貼期間，不得同領學習獎勵金。",
            ],
            steps=steps,
            citations=citer.build(),
            rule_version=rules.rule_version, sources=[r.source_url],
        )
