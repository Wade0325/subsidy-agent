"""方案引用測試：QUOTES 每句引句須逐字存在於語料 chunk 原文（前端 indexOf 標亮）。"""

from __future__ import annotations

import pytest

from app.calc.schemes import ltc, pioneer, rent, unemployment
from app.calc.schemes.base import Citer
from app.schemas.profile import Profile

QUOTE_TABLES = [
    ("career", pioneer._QUOTES),
    ("career", unemployment._QUOTES),
    ("ltc", ltc._QUOTES),
    ("rent", rent._QUOTES),
]


@pytest.mark.parametrize("topic,quotes", QUOTE_TABLES)
def test_all_quotes_resolve_verbatim(topic, quotes):
    citer = Citer(topic, quotes)
    for key in quotes:
        citer.add(key)
    built = citer.build()
    resolved = {c.quote for c in built}
    missing = [k for k, (_, _, q) in quotes.items() if q not in resolved]
    assert not missing, f"引句在語料中找不到（跨了換行或原文已改版）：{missing}"
    for c in built:
        assert c.quote in c.text
        assert c.url and c.law_name and c.ref


def test_calculation_steps_open_the_clause_they_rely_on():
    unemployed = unemployment.UnemploymentScheme().evaluate(
        Profile(age=50, employment_status="involuntary_unemployed", ei_years=3,
                avg_insured_salary=40000, dependents=2)
    )
    law = "https://laws.mol.gov.tw/FLAW/FLAWDOC01.aspx?id=FL023221&flno="
    links = {s.label: s.source_url for s in unemployed.steps}
    assert links["眷屬加給"] == f"{law}19-1"
    assert links["每月給付"] == links["給付月數"] == f"{law}16"

    young = Profile(age=25, employment_status="involuntary_unemployed", is_daytime_student=False,
                    pioneer_participated=False, wants_fulltime_training=True)
    steps = pioneer.PioneerScheme().evaluate(young).steps + pioneer.TrainingRewardScheme().evaluate(young).steps
    assert {s.label: s.source_url.partition("&flno=")[2] for s in steps} == {
        "訓練費補助": "8", "自付額": "6", "學習獎勵金": "5", "時數門檻": "4",
    }

    cared = ltc.LtcScheme().evaluate(Profile(care_level=5, disadvantage="none", uses_residential_care=True))
    assert cared.steps and all("#" in s.source_url for s in cared.steps), [s.source_url for s in cared.steps]


def test_citation_numbering_sequential():
    r = pioneer.PioneerScheme().evaluate(
        Profile(
            age=25, employment_status="involuntary_unemployed",
            is_daytime_student=False, pioneer_participated=False,
        )
    )
    assert [c.n for c in r.citations] == list(range(1, len(r.citations) + 1))
    assert r.citations, "eligible 結果應帶引用"
