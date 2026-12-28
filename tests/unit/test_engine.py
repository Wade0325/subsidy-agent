"""規則引擎對帳測試（完整官方精算模型，數字依 v2026-07-08.yaml / 附表一/四/五）。"""

from __future__ import annotations

import pytest

from app.calc.engine import _pick_multiplier, estimate
from app.calc.loader import load_ruleset
from app.schemas.calc_io import CalcInput

RULES = load_ruleset("2026-07-08")


def make_input(**overrides) -> CalcInput:
    base = dict(
        county="臺北市",
        district=None,
        age=30,
        married=False,
        newlywed=False,
        marriage_after_115=False,
        num_children=0,
        has_post_115_newborn=False,
        owns_home=False,
        monthly_income_total=30000,
        household_size=None,
        housing_legal=True,
        other_housing_subsidy=False,
        disadvantage="none",
        social_disadvantage=False,
    )
    base.update(overrides)
    return CalcInput(**base)


# ---------- 級距 × 基礎金額 ----------

def test_taipei_single_youth_gets_1_2_bonus():
    # 第 3 級 = 單身青年 → 基礎 3000 × 1.2 = 3600
    r = estimate(make_input(age=30), RULES)
    assert r.eligible and r.level == 3
    assert r.base_amount == 3000
    assert r.multiplier == 1.2
    assert r.estimated_amount == 3600
    assert r.sources and r.steps


def test_taipei_age_over_40_single_level2_no_bonus():
    r = estimate(make_input(age=45), RULES)
    assert r.level == 2
    assert r.base_amount == 5000
    assert r.multiplier == 1.0
    assert r.estimated_amount == 5000


def test_low_income_family_level1_before_115_child():
    # 已婚+1子=3人、低收 → 第1級 8000；育兒(114前)1.4 vs 經濟弱勢1.4 → 擇高1.4
    r = estimate(
        make_input(married=True, num_children=1, disadvantage="low_income",
                   monthly_income_total=90000),
        RULES,
    )
    assert r.level == 1 and r.base_amount == 8000
    assert r.multiplier == 1.4
    assert r.estimated_amount == 11200


def test_low_income_family_with_post115_newborn():
    # 同上但有 115 後新生兒 → 育兒 2.0 勝出 → 8000 × 2.0 = 16000
    r = estimate(
        make_input(married=True, num_children=1, has_post_115_newborn=True,
                   disadvantage="low_income", monthly_income_total=90000),
        RULES,
    )
    assert r.level == 1 and r.multiplier == 2.0
    assert r.estimated_amount == 16000


# ---------- 加碼倍數：新婚依日期 ----------

def test_newlywed_before_vs_after_115():
    r_before = estimate(make_input(married=True, newlywed=True,
                                   monthly_income_total=60000), RULES)
    assert r_before.multiplier == 1.3  # 第2級 5000 × 1.3
    assert r_before.estimated_amount == 6500

    r_after = estimate(make_input(married=True, newlywed=True, marriage_after_115=True,
                                  monthly_income_total=60000), RULES)
    assert r_after.multiplier == 1.5
    assert r_after.estimated_amount == 7500


def test_child_scale_beyond_max():
    assert RULES.bonus.child_before_115.multiplier(4) == pytest.approx(2.0)  # 1.8+0.2
    assert RULES.bonus.child_after_115.multiplier(4) == pytest.approx(3.5)   # 3.0+0.5


def test_pick_multiplier_take_max_vs_product():
    inp = make_input(married=True, newlywed=True, marriage_after_115=True,
                     num_children=1, has_post_115_newborn=True, disadvantage="low_income")
    # 擇高：max(新婚1.5, 育兒2.0, 經濟1.4) = 2.0（level 1 非單身青年）
    mult, _ = _pick_multiplier(inp, level=1, bonus=RULES.bonus)
    assert mult == 2.0
    product_bonus = RULES.bonus.model_copy(update={"stacking_take_max": False})
    mult2, _ = _pick_multiplier(inp, level=1, bonus=product_bonus)
    assert mult2 == pytest.approx(1.5 * 2.0 * 1.4)


# ---------- 行政區維度 ----------

def test_newtaipei_requires_district():
    r = estimate(make_input(county="新北市", age=30), RULES)
    assert not r.eligible
    assert any("行政區" in x for x in r.ineligible_reasons)


def test_newtaipei_banqiao_single_youth():
    # 板橋區屬主要行政區組：第3級 2400 × 單身青年1.2 = 2880
    r = estimate(make_input(county="新北市", district="板橋區", age=28), RULES)
    assert r.eligible and r.level == 3
    assert r.base_amount == 2400
    assert r.estimated_amount == 2880


def test_newtaipei_rural_district_lower_amount():
    # 平溪區屬偏遠組：第3級 2000
    r = estimate(make_input(county="新北市", district="平溪區", age=28), RULES)
    assert r.base_amount == 2000


def test_taichung_and_kaohsiung_districts():
    # 臺中西屯區 第1級 5000；高雄桃源區(偏遠) 第1級 3600
    r1 = estimate(make_input(county="臺中市", district="西屯區", married=True,
                             num_children=1, disadvantage="low_income",
                             monthly_income_total=80000), RULES)
    assert r1.base_amount == 5000
    r2 = estimate(make_input(county="高雄市", district="桃源區", married=True,
                             num_children=1, disadvantage="low_income",
                             monthly_income_total=80000), RULES)
    assert r2.base_amount == 3600


def test_default_county_for_unlisted():
    # 宜蘭縣未列名 → 套用「其餘縣（市）」預設：第3級 2000
    r = estimate(make_input(county="宜蘭縣", age=30), RULES)
    assert r.eligible
    assert r.base_amount == 2000


# ---------- 排除條件 / 所得門檻 ----------

def test_owns_home_ineligible():
    r = estimate(make_input(owns_home=True), RULES)
    assert not r.eligible and any("自有住宅" in x for x in r.ineligible_reasons)


def test_illegal_housing_ineligible():
    r = estimate(make_input(housing_legal=False), RULES)
    assert not r.eligible and any("合法" in x for x in r.ineligible_reasons)


def test_income_over_threshold_ineligible():
    r = estimate(make_input(monthly_income_total=80000), RULES)
    assert not r.eligible and any("所得" in x for x in r.ineligible_reasons)


def test_income_relaxed_threshold_for_child_family():
    # 有子女 → 3.5 倍門檻 71,327；2人月入 130,000 → 每人 65,000 < 71,327 通過
    r = estimate(
        make_input(num_children=1, household_size=2, monthly_income_total=130000),
        RULES,
    )
    assert r.eligible


def test_other_subsidy_is_warning_not_block():
    r = estimate(make_input(other_housing_subsidy=True), RULES)
    assert r.eligible and any("重複" in w for w in r.warnings)


# ---------- 所得自評模式（官方試算同款是/否題） ----------

def test_income_self_assessed_below_passes():
    r = estimate(
        make_input(monthly_income_total=None, income_below_threshold=True), RULES
    )
    assert r.eligible
    step = next(s for s in r.steps if s.label == "所得門檻檢查")
    # 臺北市單人：61,137 × 1 人；自評低於門檻
    assert "自評" in step.detail and "61,137" in step.detail


def test_income_self_assessed_over_ineligible():
    r = estimate(
        make_input(monthly_income_total=None, income_below_threshold=False), RULES
    )
    assert not r.eligible and any("自評" in x for x in r.ineligible_reasons)


def test_income_self_assessed_uses_household_and_relaxed_threshold():
    # 有子女 2 人家庭 → 3.5 倍門檻 71,327 × 2 = 142,654（全家合計）
    r = estimate(
        make_input(
            monthly_income_total=None,
            income_below_threshold=True,
            num_children=1,
            household_size=2,
        ),
        RULES,
    )
    step = next(s for s in r.steps if s.label == "所得門檻檢查")
    assert "142,654" in step.detail and "3.5 倍" in step.detail


def test_income_missing_both_rejected():
    with pytest.raises(ValueError):
        make_input(monthly_income_total=None)


# ---------- 級距判定：家庭成員人數（回歸） ----------

def test_第3級須為家庭成員一人():
    """附表四原文：「第三級：家庭成員一人且未滿四十歲…」

    回歸：先前用「未婚且無子女」當代理條件而未檢查人數，未婚無子女但與家人
    同戶者被誤判第 3 級，臺北市基礎 3,000 而非 5,000，加碼後每月少算 2,400 元。
    """
    single = estimate(make_input(age=28, household_size=1), RULES)
    assert single.level == 3 and single.base_amount == 3000

    for hh in (2, 3, 5):
        r = estimate(make_input(age=28, household_size=hh), RULES)
        assert r.level == 2, f"{hh} 人家庭不該是第 3 級"
        assert r.base_amount == 5000


def test_未提供人數時仍依婚姻子女推導():
    """household_size 留空是常見路徑（使用者沒講），推導值須維持原行為。"""
    r = estimate(make_input(age=28, household_size=None), RULES)
    assert r.level == 3 and r.estimated_amount == 3600
    r2 = estimate(make_input(age=28, married=True, household_size=None), RULES)
    assert r2.level == 2  # 推導為 2 人
