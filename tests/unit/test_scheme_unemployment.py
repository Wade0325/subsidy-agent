"""失業給付方案測試（數字依 unemployment-v*.yaml：60%、6/9 月、眷屬加給、50,600 上限）。"""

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


@pytest.mark.parametrize("salary,monthly", [
    (50600, 30360),  # 剛好到分級表上限：50,600 × 60%
    (60000, 30360),  # 超過上限也以 50,600 計
])
def test_salary_capped_at_50600(salary, monthly):
    r = SCHEME.evaluate(make_profile(avg_insured_salary=salary))
    assert r.estimated_amount == monthly


@pytest.mark.parametrize("salary", [
    29967,  # 前 6 個月跨 115、116 年的最低工資：(29,500×4 + 30,900×2) ÷ 6
    15840,  # 部分工時的投保薪資（分級表備註的較低級距）
])
def test_低於第1級不往上拉(salary):
    """平均月投保薪資低於 116 年第 1 級（30,900 元）是合法的，拉高會把金額算多。"""
    r = SCHEME.evaluate(make_profile(avg_insured_salary=salary))
    assert r.estimated_amount == round(salary * 0.6)


# ---------- 116 年 1 月 1 日的新制：前 6 個月或投保期間還有一部分在舊制的人 ----------

def test_超過舊上限_提醒前6個月有115年的月份時金額較少():
    # 115 年的月份上限是 45,800：115 年底以前離職的每月 45,800 × 60% = 27,480
    r = SCHEME.evaluate(make_profile(avg_insured_salary=60000))
    assert any("45,800" in w and "27,480" in w for w in r.warnings)


def test_超過舊上限_提醒的金額含眷屬加給():
    # 45,800 × (60% + 10%×2) = 36,640
    r = SCHEME.evaluate(make_profile(avg_insured_salary=60000, dependents=2))
    assert any("36,640" in w for w in r.warnings)


def test_填的已經是平均時_提醒說不用再調整():
    # 116 年 1 月離職：5 個月投保 45,800 元、1 個月 50,600 元，合計除以六（施行細則第 12-2 條）
    r = SCHEME.evaluate(make_profile(avg_insured_salary=46600))
    assert r.estimated_amount == 27960
    assert any("不用再調整" in w for w in r.warnings)


def test_沒有超過舊上限_金額不受影響_不提醒():
    r = SCHEME.evaluate(make_profile(avg_insured_salary=45800))
    assert not any("45,800" in w for w in r.warnings)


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
    # 只填 1 歲、其他全空：納保年齡 15 歲以上已足以判定，不該回 missing_info
    r = SCHEME.evaluate(Profile(age=1))
    assert r.status == "ineligible"
    assert any("年滿 15 歲以上" in reason for reason in r.reasons)
    assert r.citations  # 附就保法第5條引用


@pytest.mark.parametrize("age,ok", [(14, False), (15, True), (65, True), (66, True), (80, True)])
def test_insured_age_boundary(age, ok):
    # 116 年 1 月 1 日起沒有年齡上限（就保法第5條）
    r = SCHEME.evaluate(make_profile(age=age))
    assert (r.status == "eligible") is ok


def test_超過65歲_提醒116年才納保與已領老年給付的人不適用():
    r = SCHEME.evaluate(make_profile(age=66))
    assert any("116 年 1 月 1 日" in w and "勞保局認定" in w for w in r.warnings)
    assert any("老年給付" in w and "養老給付" in w for w in r.warnings)
    # 修正前第 5 條只收 65 歲以下：115 年離職時已超過 65 歲，當時不是被保險人，卡片卻會算出金額
    assert any("115 年底以前離職、當時已超過 65 歲的人不能請領" in w for w in r.warnings)
    assert any(c.quote == "已領取勞工保險老年給付或公教人員保險養老給付。" for c in r.citations)


def test_65歲以下不提醒納保日():
    r = SCHEME.evaluate(make_profile(age=65))
    assert not any("老年給付" in w for w in r.warnings)
