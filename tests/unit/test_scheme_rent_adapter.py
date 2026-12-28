"""租補方案轉接層測試：缺欄回 missing_info（不炸 CalcInput 驗證），齊全時與原引擎一致。"""

from __future__ import annotations

from app.calc.engine import estimate
from app.calc.loader import latest_ruleset
from app.calc.schemes.rent import RentScheme
from app.schemas.calc_io import CalcInput
from app.schemas.profile import Profile

SCHEME = RentScheme()


def make_profile(**overrides) -> Profile:
    """臺北市單身青年、資料齊全的預設 Profile。"""
    base = dict(
        county="臺北市",
        age=30,
        married=False,
        num_children=0,
        owns_home=False,
        monthly_income_total=30000,
        housing_legal=True,
        other_housing_subsidy=False,
        disadvantage="none",
        social_disadvantage=False,
    )
    base.update(overrides)
    return Profile(**base)


# ---------- 缺欄 → missing_info ----------

def test_empty_profile_missing_not_error():
    r = SCHEME.evaluate(Profile())
    assert r.status == "missing_info"
    fields = {m.field for m in r.missing_fields}
    assert {"county", "age", "owns_home", "housing_legal", "other_housing_subsidy"} <= fields
    # 所得二擇一皆缺 → 以 income_below_threshold 代表
    assert "income_below_threshold" in fields


def test_missing_county_only():
    r = SCHEME.evaluate(make_profile(county=None))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["county"]


def test_income_either_or_satisfied_by_self_assessment():
    # 沒填精確金額但有自評 → 所得不算缺
    r = SCHEME.evaluate(make_profile(monthly_income_total=None, income_below_threshold=True))
    assert r.status == "eligible"


def test_district_required_for_new_taipei():
    r = SCHEME.evaluate(make_profile(county="新北市"))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["district"]
    # 補了行政區就能算
    r2 = SCHEME.evaluate(make_profile(county="新北市", district="板橋區"))
    assert r2.status == "eligible"


# ---------- 齊全 → 與原引擎一致 ----------

def test_full_profile_matches_engine():
    r = SCHEME.evaluate(make_profile())
    assert r.status == "eligible"
    assert r.estimated_amount == 3600  # 臺北單身青年：3000 × 1.2
    assert r.amount_unit == "每月"
    direct = estimate(
        CalcInput(
            county="臺北市", age=30, married=False, owns_home=False,
            monthly_income_total=30000, housing_legal=True, other_housing_subsidy=False,
        ),
        latest_ruleset(),
    )
    assert r.estimated_amount == direct.estimated_amount
    assert r.steps and r.citations and r.sources
    assert r.rule_version == direct.rule_version


def test_ineligible_owns_home():
    r = SCHEME.evaluate(make_profile(owns_home=True))
    assert r.status == "ineligible"
    assert any("自有住宅" in reason for reason in r.reasons)
    assert r.estimated_amount is None


# ---------- 成年要件（第四點；engine 未實作，補在轉接層）----------

def test_minor_alone_is_ineligible():
    # 只填 1 歲、其他全空：未成年已足以判定不符，不該回 missing_info 要求補縣市
    r = SCHEME.evaluate(Profile(age=1))
    assert r.status == "ineligible"
    assert any("已成年" in reason for reason in r.reasons)
    # 未成年特例（安置結束等）要有揭露，且附第四點引用
    assert any("特例" in w for w in r.warnings)
    assert r.citations and all(c.quote in c.text for c in r.citations)


def test_minor_full_profile_still_ineligible():
    r = SCHEME.evaluate(make_profile(age=17))
    assert r.status == "ineligible"
    assert any("已成年" in reason for reason in r.reasons)


def test_adult_boundary_18_can_estimate():
    assert SCHEME.evaluate(make_profile(age=18)).status == "eligible"
