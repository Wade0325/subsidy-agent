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


def test_citation_numbering_sequential():
    r = pioneer.PioneerScheme().evaluate(
        Profile(
            age=25, employment_status="involuntary_unemployed",
            is_daytime_student=False, pioneer_participated=False,
        )
    )
    assert [c.n for c in r.citations] == list(range(1, len(r.citations) + 1))
    assert r.citations, "eligible 結果應帶引用"
