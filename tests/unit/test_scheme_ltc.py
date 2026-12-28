"""長照給付方案測試（數字依 ltc-v*.yaml：附表二額度、附表五部分負擔、住宿補助）。"""

from __future__ import annotations

import pytest

from app.calc.schemes.ltc import LtcScheme
from app.schemas.profile import Profile

SCHEME = LtcScheme()


def make_profile(**overrides) -> Profile:
    base = dict(care_level=3, disadvantage="none")
    base.update(overrides)
    return Profile(**base)


def test_missing_care_level_guides_to_1966():
    r = SCHEME.evaluate(Profile(disadvantage="none"))
    assert r.status == "missing_info"
    field = next(m for m in r.missing_fields if m.field == "care_level")
    assert "1966" in (field.hint or "")


def test_level_1_not_covered():
    r = SCHEME.evaluate(make_profile(care_level=1))
    assert r.status == "ineligible"
    assert any("不納入給付" in reason for reason in r.reasons)
    assert r.citations  # 附第 7 條引用


@pytest.mark.parametrize("level,amount", [(2, 10020), (5, 24100), (8, 36180)])
def test_care_monthly_by_level(level, amount):
    r = SCHEME.evaluate(make_profile(care_level=level))
    assert r.status == "eligible"
    assert r.estimated_amount == amount
    assert r.amount_unit == "每月額度"


def test_copay_class_1_for_low_and_midlow():
    # 114 修正後：列冊低收與中低收同屬第一類（免部分負擔）
    for who in ("low_income", "mid_low_income"):
        r = SCHEME.evaluate(make_profile(disadvantage=who))
        copay = next(s for s in r.steps if s.label == "部分負擔")
        assert "第一類" in copay.detail
        assert "自付 0%" in copay.detail


def test_copay_class_3_general():
    r = SCHEME.evaluate(make_profile(disadvantage="none"))
    copay = next(s for s in r.steps if s.label == "部分負擔")
    assert "第三類" in copay.detail
    # 附表五第三類：照顧及專業、喘息皆 16%（喘息曾與輔具的 30% 對調）
    assert "照顧及專業服務自付 16%" in copay.detail
    assert "喘息服務自付 16%" in copay.detail
    # 一般戶要揭露第二類（老津/身障補助）例外
    assert any("第二類" in w for w in r.warnings)


@pytest.mark.parametrize("level,respite", [(6, "32,340"), (7, "48,510")])
def test_respite_by_level(level, respite):
    r = SCHEME.evaluate(make_profile(care_level=level))
    assert any(respite in s.detail for s in r.steps)


def test_residential_level4_no_meanstest():
    # 等級 ≥4：12 萬/年、免排富（不需要稅率欄）
    r = SCHEME.evaluate(make_profile(care_level=4, uses_residential_care=True))
    assert r.status == "eligible"
    assert any("120,000" in s.detail for s in r.steps)


def test_residential_below_level4_needs_tax_field():
    r = SCHEME.evaluate(make_profile(care_level=3, uses_residential_care=True))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["tax_rate_below_20"]


def test_residential_general_60k():
    r = SCHEME.evaluate(
        make_profile(care_level=3, uses_residential_care=True, tax_rate_below_20=True)
    )
    assert any("60,000" in s.detail for s in r.steps)


def test_residential_meanstested_out():
    r = SCHEME.evaluate(
        make_profile(care_level=3, uses_residential_care=True, tax_rate_below_20=False)
    )
    assert r.status == "eligible"  # 其餘長照給付不受影響
    assert any("排富" in w for w in r.warnings)
