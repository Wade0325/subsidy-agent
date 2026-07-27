"""產業新尖兵＋學習獎勵金方案測試（數字依 pioneer-v*.yaml）。"""

from __future__ import annotations

import pytest

from app.calc.schemes.pioneer import PioneerScheme, TrainingRewardScheme
from app.schemas.profile import Profile

PIONEER = PioneerScheme()
REWARD = TrainingRewardScheme()


def make_profile(**overrides) -> Profile:
    base = dict(
        age=25,
        employment_status="involuntary_unemployed",
        is_daytime_student=False,
        pioneer_participated=False,
        wants_fulltime_training=True,
    )
    base.update(overrides)
    return Profile(**base)


# ---------- 產業新尖兵 ----------

def test_pioneer_eligible():
    r = PIONEER.evaluate(make_profile())
    assert r.status == "eligible"
    assert r.estimated_amount == 100000
    assert r.amount_unit == "訓練費上限"
    assert r.citations and r.steps


@pytest.mark.parametrize("age,ok", [(14, False), (15, True), (29, True), (30, False)])
def test_pioneer_age_boundary(age, ok):
    r = PIONEER.evaluate(make_profile(age=age))
    assert (r.status == "eligible") is ok
    if not ok:
        assert any("歲" in reason for reason in r.reasons)


def test_pioneer_employed_excluded():
    r = PIONEER.evaluate(make_profile(employment_status="employed"))
    assert r.status == "ineligible"
    assert any("在職" in reason for reason in r.reasons)


def test_pioneer_daytime_student_excluded():
    r = PIONEER.evaluate(make_profile(is_daytime_student=True))
    assert r.status == "ineligible"
    assert any("日間部" in reason for reason in r.reasons)


def test_pioneer_once_only():
    r = PIONEER.evaluate(make_profile(pioneer_participated=True))
    assert r.status == "ineligible"
    assert any("一次為限" in reason for reason in r.reasons)


def test_pioneer_missing_employment_status():
    r = PIONEER.evaluate(make_profile(employment_status=None))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["employment_status"]


# ---------- 學習獎勵金 ----------

def test_reward_eligible_monthly_8000():
    r = REWARD.evaluate(make_profile())
    assert r.status == "eligible"
    assert r.estimated_amount == 8000
    assert r.amount_unit == "每月"
    # 上限 96,000＝12 個月，寫進 steps 說明
    assert any("96,000" in s.detail for s in r.steps)
    # 不得與失業給付同領要有揭露
    assert any("失業給付" in w for w in r.warnings)


def test_reward_needs_fulltime_training():
    r = REWARD.evaluate(make_profile(wants_fulltime_training=False))
    assert r.status == "ineligible"
    assert any("100 小時" in reason for reason in r.reasons)


def test_reward_missing_wants():
    r = REWARD.evaluate(make_profile(wants_fulltime_training=None))
    assert r.status == "missing_info"
    assert [m.field for m in r.missing_fields] == ["wants_fulltime_training"]


def test_reward_age_boundary():
    assert REWARD.evaluate(make_profile(age=30)).status == "ineligible"
    assert REWARD.evaluate(make_profile(age=15)).status == "eligible"
