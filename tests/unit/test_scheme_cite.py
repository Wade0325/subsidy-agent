"""方案引用測試：QUOTES 每句引句須逐字存在於語料 chunk 原文（前端 indexOf 標亮）。"""

from __future__ import annotations

from urllib.parse import unquote

import pytest

from app.calc.loader import latest_ruleset
from app.calc.schemes import ltc, pioneer, rent, unemployment
from app.calc.schemes.base import Citer
from app.chat.parse import RENT_TABLE_URLS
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
    related = [s for s in unemployed.steps if s.label == "相關給付"]
    assert [s.source_url for s in related] == [f"{law}19", f"{law}18"]
    assert "職業訓練生活津貼" in related[0].detail and "提早就業獎助津貼" in related[1].detail

    young = Profile(age=25, employment_status="involuntary_unemployed", is_daytime_student=False,
                    pioneer_participated=False, wants_fulltime_training=True)
    steps = pioneer.PioneerScheme().evaluate(young).steps + pioneer.TrainingRewardScheme().evaluate(young).steps
    links = {s.label: s.source_url for s in steps}
    assert {k: links[k].partition("&flno=")[2] for k in ("自付額", "學習獎勵金", "時數門檻")} == {
        "自付額": "6", "學習獎勵金": "5", "時數門檻": "4",
    }
    # 第八點（退還的條件）和第九點（出席三分之二）在語料裡是同一段：開整份計畫、捲到第八點
    for label in ("訓練費補助", "自付額退還"):
        assert unquote(links[label]).partition("#:~:text=")[2].startswith("本計畫補助每一參訓青年自付額"), label

    cared = ltc.LtcScheme().evaluate(Profile(care_level=5, disadvantage="none", uses_residential_care=True))
    assert cared.steps and all("#" in s.source_url for s in cared.steps), [s.source_url for s in cared.steps]


def test_rent_steps_open_the_table_they_rely_on():
    """租金試算每一步的「來源」用規則表的網址：每個縣市都要跳到那張表，不是停在頁首。"""
    rules = latest_ruleset()
    assert rules.bonus.source_url == RENT_TABLE_URLS["附表五"]
    for county in rules.counties.values():
        assert county.income_source_url == RENT_TABLE_URLS["附表一"], county.county
        assert county.amount_source_url == RENT_TABLE_URLS["附表四"], county.county


def test_a_step_with_a_source_is_always_in_the_citation_list():
    citer = Citer("career", unemployment._QUOTES)
    url = citer.cite("ratio")
    assert [c.url for c in citer.build()] == [url]


def test_citation_numbering_sequential():
    r = pioneer.PioneerScheme().evaluate(
        Profile(
            age=25, employment_status="involuntary_unemployed",
            is_daytime_student=False, pioneer_participated=False,
        )
    )
    assert [c.n for c in r.citations] == list(range(1, len(r.citations) + 1))
    assert r.citations, "eligible 結果應帶引用"
