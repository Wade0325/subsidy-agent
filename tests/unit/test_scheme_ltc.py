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


# ---------- 住宿式機構補助 ----------

def test_residential_from_level_4_is_15000_a_month():
    r = SCHEME.evaluate(make_profile(care_level=4, uses_residential_care=True))
    assert r.status == "eligible"
    assert (r.estimated_amount, r.amount_unit) == (15000, "每月最高")
    step = next(s for s in r.steps if s.label == "住宿式機構補助")
    assert "180,000" in step.detail and "自付" in step.detail
    assert "一半以上" in step.detail  # 原文是二分之一以上，見對帳測試 test_residential_conditions


@pytest.mark.parametrize("basis,amount", [("disability_moderate", 15000), ("resident_before_112", 5000)])
def test_residential_below_level_4_depends_on_the_other_conditions(basis, amount):
    r = SCHEME.evaluate(make_profile(care_level=3, uses_residential_care=True, residential_basis=basis))
    assert r.status == "eligible"
    assert r.estimated_amount == amount


def test_residential_below_level_4_asks_for_the_other_conditions():
    r = SCHEME.evaluate(make_profile(care_level=3, uses_residential_care=True))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["residential_basis"]


def test_residential_not_met_keeps_the_home_care_quota():
    r = SCHEME.evaluate(make_profile(care_level=3, uses_residential_care=True, residential_basis="none"))
    assert r.status == "eligible"
    assert (r.estimated_amount, r.amount_unit) == (15460, "每月額度")
    assert any("住宿式機構補助不符合" in w for w in r.warnings)


@pytest.mark.parametrize("level", [None, 1])
@pytest.mark.parametrize("basis,amount", [("disability_moderate", 15000), ("resident_before_112", 5000)])
def test_residential_does_not_need_an_assessed_level(level, basis, amount):
    # 方案伍、一(二)1：等級、身心障礙證明、112 年以前就入住，三項有一項就能申請。
    # 沒評估過或第 1 級的人用不到部分負擔，不必再問身分別
    r = SCHEME.evaluate(Profile(care_level=level, uses_residential_care=True, residential_basis=basis))
    assert r.status == "eligible"
    assert r.estimated_amount == amount
    assert not any("照顧及專業服務額度" in s.label for s in r.steps)


def test_residential_without_a_level_or_other_conditions_still_needs_the_level():
    r = SCHEME.evaluate(Profile(disadvantage="none", uses_residential_care=True, residential_basis="none"))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["care_level"]


def test_level_1_without_other_conditions_is_not_covered():
    r = SCHEME.evaluate(Profile(care_level=1, uses_residential_care=True, residential_basis="none"))
    assert r.status == "ineligible"
    assert any("不納入給付" in reason for reason in r.reasons)
    assert any("住宿式機構補助不符合" in reason for reason in r.reasons)


def test_residential_and_home_care_cannot_be_used_in_the_same_month():
    # 方案伍、六(三)：領取本補助之月份不得使用居家、社區等長照服務
    r = SCHEME.evaluate(make_profile(care_level=5, uses_residential_care=True))
    assert any("不能再用居家" in w for w in r.warnings)
    assert any("不得使用前開辦法之服務" in c.quote for c in r.citations)
    assert not any("不能再用居家" in w for w in SCHEME.evaluate(make_profile(care_level=5)).warnings)


def test_residential_names_everyone_who_cannot_apply():
    # 方案伍、六(一)：同一個月有這五種情形之一就不得申請，只寫一種會讓其他四種人以為能領
    r = SCHEME.evaluate(make_profile(care_level=5, uses_residential_care=True))
    warning = next(w for w in r.warnings if "不能申請" in w)
    for who in ("身心障礙者住宿式照顧費用補助", "公費安置", "榮民之家", "護理之家", "其他中央"):
        assert who in warning, who
    assert any("不得申請本方案之住宿式服務機構使用者補助" in c.quote for c in r.citations)


def test_residential_addon_names_who_can_apply_and_what_they_can_switch_to():
    # 方案伍、一(二)1(2)：加碼只寫到 115 年度以前核定的人；例外改申請的是住宿式機構補助
    r = SCHEME.evaluate(make_profile(care_level=5, uses_residential_care=True))
    warning = next(w for w in r.warnings if "加碼" in w)
    assert "115 年度以前（含）就核定" in warning
    assert "例外可以改申請住宿式機構補助" in warning
    assert any("115 年度或以前年度已依" in c.quote for c in r.citations)


def test_residential_deadline_says_115_is_the_same_day():
    # 方案拾貳說 115 年度的時程另外函知；問答集 Q28 寫的也是 12 月 16 日
    r = SCHEME.evaluate(make_profile(care_level=5, uses_residential_care=True))
    assert any("12 月 16 日" in w and "115 年度" in w for w in r.warnings)
    assert any("問答集" in c.law_name for c in r.citations)


def test_existing_resident_is_told_when_the_amount_goes_up():
    r = SCHEME.evaluate(Profile(uses_residential_care=True, residential_basis="resident_before_112"))
    assert any("15,000" in w and "4 級" in w for w in r.warnings)
