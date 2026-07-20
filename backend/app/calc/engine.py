"""確定性租金補貼試算引擎（純函式，不呼叫任何 LLM）。

流程：解析縣市/行政區金額 → 級距判定 → 所得門檻與排除條件
      → 基礎金額 × 加碼倍數（附表五，擇高）→ 金額 + 完整計算式 + 逐項出處。
所有金額與倍數皆來自版本化規則表（app/calc/rules），本模組只負責邏輯。
"""

from __future__ import annotations

from app.schemas.calc_io import CalcInput, CalcResult, CalcStep
from app.schemas.rules import BonusRules, CountyRule, RuleSet


def _determine_level(inp: CalcInput) -> tuple[int, str]:
    """判定補貼分級（1/2/3）並回傳理由（附表四級距定義）。"""
    hh = inp.effective_household_size()

    if inp.disadvantage == "low_income" and hh >= 2:
        return 1, f"家庭 {hh} 人且具低收入戶身分 → 第 1 級"
    if inp.disadvantage == "mid_low_income" and hh >= 3:
        return 1, f"家庭 {hh} 人且具中低收入戶身分 → 第 1 級"
    # 附表四原文：「第三級：家庭成員一人且未滿四十歲，且未具有經濟或社會弱勢身分者。」
    # 條件是「家庭成員一人」，不是「未婚且無子女」——先前用後者當代理條件，
    # 未婚無子女但與家人同戶（household_size ≥ 2）者會被誤判為第 3 級而少算：
    # 臺北市基礎 3,000 而非 5,000，加碼後每月差 2,400 元。
    if (
        hh == 1
        and inp.age < 40
        and inp.disadvantage == "none"
        and not inp.social_disadvantage
    ):
        return 3, f"家庭成員 1 人、{inp.age} 歲未滿 40、無弱勢身分 → 第 3 級"
    return 2, "非屬第 1、3 級條件 → 第 2 級"


def _pick_multiplier(inp: CalcInput, level: int, bonus: BonusRules) -> tuple[float, str]:
    """依附表五計算加碼倍數與理由。多重身分擇高（或依設定相乘）。"""
    candidates: list[tuple[float, str]] = []

    # 單身青年（等同第 3 級：單身、未滿 40、無弱勢）
    if level == 3:
        candidates.append((bonus.single_youth, f"單身青年 ×{bonus.single_youth}"))

    # 新婚（依登記日期）
    if inp.newlywed:
        m = bonus.newlywed.after_115 if inp.marriage_after_115 else bonus.newlywed.before_115
        when = "115/1/1 後登記" if inp.marriage_after_115 else "114/12/31 前登記"
        candidates.append((m, f"新婚（{when}）×{m}"))

    # 育有未成年子女（依是否有 115 後新生兒選用高/低倍數那套）
    if inp.num_children >= 1:
        scale = bonus.child_after_115 if inp.has_post_115_newborn else bonus.child_before_115
        m = scale.multiplier(inp.num_children)
        which = "含 115 後新生兒" if inp.has_post_115_newborn else "114 前育有"
        candidates.append((m, f"育有 {inp.num_children} 名未成年子女（{which}）×{m}"))

    # 弱勢
    if inp.disadvantage in ("low_income", "mid_low_income"):
        candidates.append(
            (bonus.economically_disadvantaged, f"經濟弱勢 ×{bonus.economically_disadvantaged}")
        )
    if inp.social_disadvantage:
        candidates.append(
            (bonus.socially_disadvantaged, f"社會弱勢 ×{bonus.socially_disadvantaged}")
        )

    if not candidates:
        return 1.0, "無加碼身分 → ×1.0"

    if bonus.stacking_take_max:
        mult, reason = max(candidates, key=lambda c: c[0])
        return mult, f"擇高補貼：{reason}"

    mult = 1.0
    for m, _ in candidates:
        mult *= m
    reasons = "、".join(r for _, r in candidates)
    return round(mult, 4), f"相乘疊加：{reasons}"


def estimate(inp: CalcInput, rules: RuleSet) -> CalcResult:
    """主入口：輸入欄位 → 試算結果。"""
    steps: list[CalcStep] = []
    result = CalcResult(eligible=True, rule_version=rules.rule_version)

    county: CountyRule | None = rules.county(inp.county)
    if county is None:
        result.eligible = False
        result.ineligible_reasons.append(f"無法對應「{inp.county}」之規則")
        return result

    sources = [county.source_url, rules.bonus.source_url]

    # ---- 行政區 → 基礎金額 ----
    amounts = county.resolve_amounts(inp.district)
    if amounts is None:
        # 需要行政區但未提供或不相符
        result.eligible = False
        result.ineligible_reasons.append(
            f"{inp.county} 的補貼金額依行政區而定，請提供正確的行政區"
        )
        result.sources = sources
        return result

    # ---- 排除條件（硬性）----
    if inp.owns_home:
        result.ineligible_reasons.append("家庭成員有自有住宅，不符申請資格")
    if not inp.housing_legal:
        result.ineligible_reasons.append(
            "租屋非合法住宅（須具房屋稅籍且已保存登記或有合法證明）"
        )

    # ---- 所得門檻（附表一）----
    hh = inp.effective_household_size()
    use_relaxed = inp.newlywed or inp.num_children > 0
    threshold = (
        county.income_threshold.married_or_child
        if use_relaxed
        else county.income_threshold.normal
    )
    relaxed_note = "3.5 倍（婚育放寬）" if use_relaxed else "3.0 倍"
    if inp.monthly_income_total is not None:
        per_capita = inp.monthly_income_total / hh
        steps.append(
            CalcStep(
                label="所得門檻檢查",
                detail=(
                    f"家庭每月總所得 {inp.monthly_income_total:,} ÷ {hh} 人 = "
                    f"每人 {per_capita:,.0f} 元；門檻 {threshold:,} 元"
                    f"（{relaxed_note}）"
                ),
                source_url=county.source_url,
            )
        )
        if per_capita >= threshold:
            result.ineligible_reasons.append(
                f"家庭每人每月所得 {per_capita:,.0f} 元 已達／超過門檻 {threshold:,} 元"
            )
    else:
        # 官方試算同款自評模式：使用者只回答全家總所得是否低於門檻
        total_threshold = threshold * hh
        verdict = "低於" if inp.income_below_threshold else "已達／超過"
        steps.append(
            CalcStep(
                label="所得門檻檢查",
                detail=(
                    f"自評：全家每月總所得{verdict}門檻 {total_threshold:,} 元"
                    f"（每人 {threshold:,} 元 × {hh} 人，{relaxed_note}）"
                ),
                source_url=county.source_url,
            )
        )
        if not inp.income_below_threshold:
            result.ineligible_reasons.append(
                f"自評家庭所得已達／超過門檻（全家每月 {total_threshold:,} 元）"
            )

    # ---- 軟性提醒 ----
    if inp.other_housing_subsidy:
        result.warnings.append(
            "你目前有領其他住宅補助；本專案不得重複領取，須擇一放棄後始可改領。"
        )

    if result.ineligible_reasons:
        result.eligible = False
        result.steps = steps
        result.sources = sources
        return result

    # ---- 級距 → 基礎金額 ----
    level, level_reason = _determine_level(inp)
    base = getattr(amounts, f"level_{level}")
    result.level = level
    result.base_amount = base
    where = f"{inp.county}{inp.district or ''}"
    steps.append(CalcStep(label="級距判定", detail=level_reason, source_url=county.source_url))
    steps.append(
        CalcStep(
            label="基礎金額",
            detail=f"{where} 第 {level} 級每月最高基礎補貼 = {base:,} 元",
            source_url=county.source_url,
        )
    )

    # ---- 加碼倍數（附表五）----
    mult, mult_reason = _pick_multiplier(inp, level, rules.bonus)
    result.multiplier = mult
    result.multiplier_reason = mult_reason
    steps.append(CalcStep(label="加碼倍數", detail=mult_reason, source_url=rules.bonus.source_url))

    # ---- 金額 ----
    amount = round(base * mult)
    result.estimated_amount = amount
    steps.append(
        CalcStep(
            label="估算金額",
            detail=f"{base:,} × {mult} = 每月約 {amount:,} 元",
            source_url=county.source_url,
        )
    )
    if county.rent_cap is not None and amount > county.rent_cap:
        result.warnings.append(
            f"估算金額超過 {inp.county} 租金上限 {county.rent_cap:,} 元，實領以上限與實際租金為準。"
        )
    else:
        result.warnings.append("估算未計入『不超過實際租金』之限制，實領以實際租金為準。")

    result.steps = steps
    result.sources = sources
    return result
