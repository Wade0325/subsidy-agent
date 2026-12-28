"""失業給付方案測試（數字依 unemployment-v*.yaml：60%、6/9 月、眷屬加給、45,800 上限）。"""

from __future__ import annotations

import pytest

from app.calc.schemes.unemployment import UnemploymentScheme
from app.schemas.profile import Profile

SCHEME = UnemploymentScheme()


def make_profile(**overrides) -> Profile:
    base = dict(
        age=30,
        employment_status="involuntary_unemployed",
        ei_years=3.0,
        avg_insured_salary=38000,
        dependents=0,
    )
    base.update(overrides)
    return Profile(**base)


def test_voluntary_ineligible():
    r = SCHEME.evaluate(make_profile(employment_status="voluntary_unemployed"))
    assert r.status == "ineligible"
    assert any("非自願離職" in reason for reason in r.reasons)


def test_employed_ineligible():
    assert SCHEME.evaluate(make_profile(employment_status="employed")).status == "ineligible"


@pytest.mark.parametrize("years,ok", [(0.9, False), (1.0, True)])
def test_ei_years_boundary(years, ok):
    r = SCHEME.evaluate(make_profile(ei_years=years))
    assert (r.status == "eligible") is ok


def test_amount_with_two_dependents():
    # 38,000 × (60% + 10%×2) = 30,400
    r = SCHEME.evaluate(make_profile(dependents=2))
    assert r.status == "eligible"
    assert r.estimated_amount == 30400


def test_dependents_capped_at_two():
    # 眷屬 3 人仍以 20% 為上限
    r = SCHEME.evaluate(make_profile(dependents=3))
    assert r.estimated_amount == 30400


def test_salary_capped_at_45800():
    # 50,000 超過分級表上限 → 以 45,800 計：45,800 × 60% = 27,480
    r = SCHEME.evaluate(make_profile(avg_insured_salary=50000))
    assert r.estimated_amount == 27480


def test_salary_floored_at_29500():
    # 低於下限 → 以 29,500 計
    r = SCHEME.evaluate(make_profile(avg_insured_salary=20000))
    assert r.estimated_amount == round(29500 * 0.6)


@pytest.mark.parametrize("age,months", [(44, "6 個月"), (45, "9 個月")])
def test_months_by_age(age, months):
    r = SCHEME.evaluate(make_profile(age=age))
    assert any(months in reason for reason in r.reasons)


def test_dependents_none_defaults_zero_with_warning():
    r = SCHEME.evaluate(make_profile(dependents=None))
    assert r.status == "eligible"
    assert r.estimated_amount == round(38000 * 0.6)
    assert any("眷屬" in w for w in r.warnings)


def test_missing_salary():
    r = SCHEME.evaluate(make_profile(avg_insured_salary=None))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["avg_insured_salary"]


# ---------- 已填資料足以判定不符 → 直接 ineligible，不列缺欄 ----------

def test_age_below_insured_min_alone_is_ineligible():
    # 只填 1 歲、其他全空：納保年齡 15-65 已足以判定，不該回 missing_info
    r = SCHEME.evaluate(Profile(age=1))
    assert r.status == "ineligible"
    assert any("15 歲至 65 歲" in reason for reason in r.reasons)
    assert r.citations  # 附就保法第5條引用


@pytest.mark.parametrize("age,ok", [(14, False), (15, True), (65, True), (66, False)])
def test_insured_age_boundary(age, ok):
    r = SCHEME.evaluate(make_profile(age=age))
    assert (r.status == "eligible") is ok


def test_over_65_notes_prior_separation_case():
    # 超過 65：判不符但揭露「65 歲前已離職退保之請領案件以勞保局認定為準」
    r = SCHEME.evaluate(make_profile(age=70))
    assert r.status == "ineligible"
    assert any("勞保局認定" in w for w in r.warnings)
