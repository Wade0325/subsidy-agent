"""試算個人化引用（cite.py）測試：引用段落與引句須逐字存在於原文。"""

from __future__ import annotations

from app.calc.cite import build_estimate_citations
from app.calc.engine import estimate
from app.calc.loader import latest_ruleset
from app.schemas.calc_io import CalcInput

RULES = latest_ruleset()
ANNEXES = RULES.annexes


def make_input(**overrides) -> CalcInput:
    base = dict(
        county="臺北市", district=None, age=30, married=False, newlywed=False,
        marriage_after_115=False, num_children=0, has_post_115_newborn=False,
        owns_home=False, monthly_income_total=30000, household_size=None,
        housing_legal=True, other_housing_subsidy=False,
        disadvantage="none", social_disadvantage=False,
    )
    base.update(overrides)
    return CalcInput(**base)


def cites_for(**overrides):
    inp = make_input(**overrides)
    result = estimate(inp, RULES)
    return {c.ref: c for c in build_estimate_citations(inp, result)}


def test_單身青年引用_年齡定義與加碼列():
    cites = cites_for()
    assert "未達四十歲" in cites["第二點"].quote  # 年齡規定的定義句
    assert cites[ANNEXES.amount].quote.startswith("第三級")
    assert cites[ANNEXES.bonus].quote == "單身青年：一點二倍。"
    assert "臺北市" in cites[ANNEXES.income].quote
    # 引句必須逐字存在於原文（前端 indexOf 定位的前提）
    for c in cites.values():
        if c.quote:
            assert c.quote in c.text, f"{c.ref} 的 quote 不在原文中"


def test_新婚115後引用對應加碼列():
    cites = cites_for(married=True, newlywed=True, marriage_after_115=True, household_size=2)
    assert "新婚家庭：指" in cites["第二點"].quote
    assert "一點五倍" in cites[ANNEXES.bonus].quote


def test_未列名縣市所得引用落其餘縣市():
    cites = cites_for(county="宜蘭縣")
    assert "其餘縣（市）" in cites[ANNEXES.income].quote


def test_房屋不合法時引用第五點():
    cites = cites_for(housing_legal=False)
    assert "第五點" in cites


def test_引用編號連續且不重複():
    inp = make_input()
    result = estimate(inp, RULES)
    citations = build_estimate_citations(inp, result)
    assert [c.n for c in citations] == list(range(1, len(citations) + 1))
    assert len({c.ref for c in citations}) == len(citations)
