"""規則表與法規原文的一致性測試。

為什麼需要這個檔案：`rules/*.yaml` 與 `engine.py` 的判定條件是人工轉錄自附表的，
而附表原文就躺在 `reference/laws/` 裡（RAG 拿它當語料）——卻從來沒有任何東西
拿原文去驗證過規則。實際後果：`_determine_level` 曾用「未婚且無子女」當第 3 級
的判定條件，而金額表原文寫的是「家庭成員一人」，導致未婚但與家人同戶者被誤判，
臺北市每月少算 2,400 元。這類 bug 沒有任何測試擋得住。

本檔做兩件事：
1. **逐項比對數字**：從附表原文解析所得基準、各縣市各級距金額、加碼倍數，
   與 yaml 對帳。附表的編號也對：115 年 10 月增列評點表，後面兩張往後移一號。
2. **把散文條件釘成行為斷言**：金額表的級距定義是散文，無法直接比對，
   改以邊界案例驗證 `_determine_level` 的行為與原文一致。

法規原文一旦更新而規則表沒跟上，這裡必須失敗——那正是它存在的意義。
"""

from __future__ import annotations

import re

import pytest

from app.calc.engine import _determine_level
from app.calc.loader import latest_ruleset
from app.chat.parse import RENT_TABLES_FILE, REFERENCE_DIR
from app.chat.verify import cn_to_number
from app.schemas.calc_io import CalcInput

LAWS = REFERENCE_DIR / "laws"
RULES = latest_ruleset()
ANNEXES = RULES.annexes


def _lines(table: str) -> list[str]:
    """取出某份附表（「附表一」）的標題與內容行，到下一份附表為止。"""
    text = (REFERENCE_DIR / RENT_TABLES_FILE).read_text(encoding="utf-8")
    start = text.index(f"\n{table} ") + 1
    rest = text[start:]
    nxt = re.search(r"\n附表[一二三四五六]\s", rest)
    body = rest[: nxt.start()] if nxt else rest
    return [ln.strip() for ln in body.splitlines() if ln.strip()]


def _cn(text: str) -> float:
    value = cn_to_number(text)
    assert value is not None, f"無法解析中文數字：{text!r}"
    return value


# ---------------------------------------------------------------- 附表的編號


def test_附表編號與原文的標題一致():
    """規則表寫的編號會出現在引用與回答裡；附表增刪後編號會移動。"""
    assert "所得基準" in _lines(ANNEXES.income)[0]
    assert "每月租金補貼金額表" in _lines(ANNEXES.amount)[0]
    assert "每月租金補貼金額加碼表" in _lines(ANNEXES.bonus)[0]


def test_附表編號與作業規定本文一致():
    text = (LAWS / "GL001395_三百億元中央擴大租金補貼專案計畫作業規定.txt").read_text(encoding="utf-8")
    assert f"每戶每月最高補貼金額如{ANNEXES.amount}及{ANNEXES.bonus}" in text  # 第九點
    assert f"應低於最低生活費三點五倍，如{ANNEXES.income}" in text  # 第四點


# ---------------------------------------------------------------- 所得基準

_INCOME_LINE = re.compile(r"^(.+?)：一般\s*(\S+?)元；新婚或育有未成年子女家庭\s*(\S+?)元。$")


def _parse_income() -> list[tuple[list[str], int, int]]:
    out = []
    for line in _lines(ANNEXES.income):
        m = _INCOME_LINE.match(line)
        if m:
            names = [n.strip() for n in m.group(1).split("、")]
            out.append((names, int(_cn(m.group(2))), int(_cn(m.group(3)))))
    assert len(out) >= 8, f"所得基準只解析到 {len(out)} 列，格式可能已變動"
    return out


# 所得基準以「其餘縣（市）」概括，取幾個代表縣市驗證預設值
_OTHERS_SAMPLE = ["宜蘭縣", "苗栗縣", "屏東縣"]


def _others() -> list[str]:
    """加上規則表自己有一列、所得基準卻沒有列名的縣市（金額表把新竹縣、新竹市另外列）。"""
    named = {name for names, *_ in _parse_income() for name in names}
    return _OTHERS_SAMPLE + [county for county in RULES.counties if county not in named]


@pytest.mark.parametrize("names,normal,relaxed", _parse_income())
def test_所得基準與規則表一致(names, normal, relaxed):
    targets = _others() if names == ["其餘縣（市）"] else names
    for name in targets:
        rule = RULES.county(name)
        assert rule.income_threshold.normal == normal, f"{name} 一般門檻"
        assert rule.income_threshold.married_or_child == relaxed, f"{name} 新婚/育兒門檻"


# ---------------------------------------------------------------- 各級距金額

_AMOUNT_LINE = re.compile(r"^([^（：]+)(?:（([^）]+)）)?：(\S+?)元／(\S+?)元／(\S+?)元。$")


def _amount_lines() -> list[str]:
    """金額表中所有「看起來是金額列」的行。

    刻意用寬鬆條件（含「元／」即算）而非比對完整格式：若用嚴格格式篩選，
    格式一變動該列就同時退出「待解析清單」與「涵蓋檢查」，等於自己把
    偵測器也關掉——實測在原文列尾加「（註3）」即可讓兩者一起失效。
    """
    return [ln for ln in _lines(ANNEXES.amount) if "元／" in ln and not ln.startswith("註")]


def test_每一列金額都被解析到():
    """回歸：原本只有 `len(out) >= 20` 這個下限當防線，而原文展開為 26 列——
    法規原文格式一有小變動，該列就靜默退出檢查，測試卻依然全綠。
    這與本檔宣稱的「原文更新而規則表沒跟上就必須失敗」相反。"""
    unparsed = [ln for ln in _amount_lines() if not _AMOUNT_LINE.match(ln)]
    assert not unparsed, f"這些金額列未被解析器涵蓋：{unparsed}"


def _parse_amounts() -> list[tuple[str, list[str], int, int, int]]:
    out = []
    for line in _lines(ANNEXES.amount):
        m = _AMOUNT_LINE.match(line)
        if not m:
            continue
        counties = [c.strip() for c in m.group(1).split("、")]
        districts = [d.strip() for d in m.group(2).split("、")] if m.group(2) else []
        levels = tuple(int(_cn(m.group(i))) for i in (3, 4, 5))
        for county in counties:
            out.append((county, districts, *levels))
    assert len(out) >= 20, f"金額表只解析到 {len(out)} 列，格式可能已變動"
    # 逐列涵蓋由 test_每一列金額都被解析到 把關（下限擋不住單列漏解析）
    return out


@pytest.mark.parametrize("county,districts,l1,l2,l3", _parse_amounts())
def test_各級距金額與規則表一致(county, districts, l1, l2, l3):
    rule = RULES.county(county)
    for district in districts or [None]:
        amounts = rule.resolve_amounts(district)
        assert amounts is not None, f"{county}{district or ''} 在規則表中查無金額"
        got = (amounts.level_1, amounts.level_2, amounts.level_3)
        assert got == (l1, l2, l3), f"{county}{district or ''} 金額不符"


def test_金額表列出的行政區全部涵蓋():
    """原文列名的行政區都必須能在規則表中解析出金額，不可落到預設值。"""
    missing = []
    for county, districts, *_ in _parse_amounts():
        rule = RULES.county(county)
        for district in districts:
            if rule.resolve_amounts(district) is None:
                missing.append(f"{county}{district}")
    assert not missing, f"規則表缺少這些行政區：{missing}"


# ---------------------------------------------------------------- 加碼倍數


def _bonus_line(keyword: str) -> str:
    for line in _lines(ANNEXES.bonus):
        if line.startswith(keyword):
            return line
    raise AssertionError(f"加碼表找不到以 {keyword!r} 開頭的列")


def test_單身青年與弱勢倍數一致():
    bonus = RULES.bonus
    cases = {
        "單身青年": bonus.single_youth,
        "經濟弱勢": bonus.economically_disadvantaged,
        "社會弱勢": bonus.socially_disadvantaged,
    }
    for keyword, configured in cases.items():
        m = re.search(r"：(\S+?)倍。", _bonus_line(keyword))
        assert m, f"{keyword} 該列格式已變動"
        assert _cn(m.group(1)) == configured, keyword


@pytest.mark.parametrize(
    "keyword,attr",
    [("新婚家庭，一百十四年", "before_115"), ("新婚家庭，一百十五年", "after_115")],
)
def test_新婚倍數一致(keyword, attr):
    m = re.search(r"：(\S+?)倍。", _bonus_line(keyword))
    assert m, f"{keyword} 該列格式已變動"
    assert _cn(m.group(1)) == getattr(RULES.bonus.newlywed, attr)


@pytest.mark.parametrize(
    "keyword,attr",
    [
        ("育有未成年子女（胎兒）家庭，一百十四年", "child_before_115"),
        ("育有未成年子女（胎兒）家庭，一百十五年", "child_after_115"),
    ],
)
def test_育兒倍數與遞增級距一致(keyword, attr):
    line = _bonus_line(keyword)
    scale = getattr(RULES.bonus, attr)
    for count, cn_count in ((1, "一"), (2, "二"), (3, "三")):
        m = re.search(rf"{cn_count}人(\S+?)倍", line)
        assert m, f"{keyword} 缺少 {count} 人的倍數"
        assert scale.per_count[count] == _cn(m.group(1)), f"{keyword} {count} 人"
    m = re.search(r"增加(\S+?)倍", line)
    assert m, f"{keyword} 缺少逾三人的遞增倍數"
    assert scale.increment_beyond_max == _cn(m.group(1))


def test_註1擇高補貼():
    note = next(ln for ln in _lines(ANNEXES.bonus) if ln.startswith("註1"))
    assert "擇高補貼" in note
    assert RULES.bonus.stacking_take_max is True, "原文為擇高，規則表卻設定為相乘疊加"


# ---------------------------------------------------------------- 級距條件（散文）
#
# 原文：
#   第一級，符合下列條件之一：一、家庭成員二人以上，且成員中具有低收入戶身分者。
#                             二、家庭成員三人以上，且成員中具有中低收入戶身分者。
#   第二級：非屬第一級及第三級條件者。
#   第三級：家庭成員一人且未滿四十歲，且未具有經濟或社會弱勢身分者。


def _level(**overrides) -> int:
    base = dict(
        county="臺北市", age=30, married=False, newlywed=False, marriage_after_115=False,
        num_children=0, has_post_115_newborn=False, owns_home=False,
        monthly_income_total=30000, household_size=1, housing_legal=True,
        other_housing_subsidy=False, disadvantage="none", social_disadvantage=False,
    )
    base.update(overrides)
    return _determine_level(CalcInput(**base))[0]


def test_原文級距定義未在原文中出現的條件不得影響判定():
    """原文只寫「家庭成員一人」，沒有提到婚姻或子女數——回歸：
    先前用「未婚且無子女」當代理條件，2 人以上家庭被誤判為第 3 級。"""
    assert _level(household_size=1) == 3
    assert _level(household_size=2) == 2
    assert _level(household_size=3) == 2


@pytest.mark.parametrize("age,expected", [(39, 3), (40, 2), (41, 2)])
def test_第三級的四十歲界線(age, expected):
    """原文：「未滿四十歲」——40 歲當日即不適用。"""
    assert _level(age=age) == expected


@pytest.mark.parametrize("field", ["disadvantage", "social_disadvantage"])
def test_具弱勢身分即非第三級(field):
    """原文：「且未具有經濟或社會弱勢身分者」。"""
    value = "mid_low_income" if field == "disadvantage" else True
    assert _level(**{field: value}) != 3


@pytest.mark.parametrize(
    "disadvantage,household_size,expected",
    [
        ("low_income", 1, 2),       # 原文要求二人以上
        ("low_income", 2, 1),
        ("low_income", 3, 1),
        ("mid_low_income", 2, 2),   # 原文要求三人以上
        ("mid_low_income", 3, 1),
    ],
)
def test_第一級的人數門檻(disadvantage, household_size, expected):
    """原文：低收須家庭成員二人以上；中低收須三人以上。"""
    assert _level(disadvantage=disadvantage, household_size=household_size) == expected
