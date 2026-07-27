"""長照規則表 ↔ 法規原文對帳。

附表二/五讀 L0070059_長照給付辦法附表.txt、身分別讀本文節選、住宿補助讀
1966 彙整檔，用正則解析數字對帳 ltc-v*.yaml。行為斷言在 test_scheme_ltc.py。
"""

from __future__ import annotations

import re
from pathlib import Path

from app.calc.schemes.loader import load_scheme_rules
from app.schemas.scheme_rules import LtcRules

LAWS = Path(__file__).resolve().parents[2] / "reference" / "laws"

TABLES_TXT = (LAWS / "L0070059_長照給付辦法附表.txt").read_text(encoding="utf-8")
MAIN_TXT = (LAWS / "L0070059_長照給付辦法_本文節選.txt").read_text(encoding="utf-8")
T1966_TXT = (LAWS / "MOHW_長照服務項目與給付_1966.txt").read_text(encoding="utf-8")

RULES = load_scheme_rules("ltc", LtcRules)

_LEVEL_CN = {2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八"}


# ---------- 附表二：各等級每月額度 ----------

def test_care_monthly_all_levels_in_source():
    for level, amount in RULES.care_monthly.items():
        needle = f"第{_LEVEL_CN[level]}級 {amount:,}"
        assert needle in TABLES_TXT, f"附表二找不到「{needle}」（原文改版或 yaml 沒跟上）"


def test_care_monthly_covers_2_to_8():
    assert sorted(RULES.care_monthly) == [2, 3, 4, 5, 6, 7, 8]


def test_respite_yearly():
    assert f"{RULES.respite_yearly.levels_2_6:,}" in TABLES_TXT   # 32,340
    assert f"{RULES.respite_yearly.levels_7_8:,}" in TABLES_TXT   # 48,510


def test_transport_and_assistive_row():
    # 附表二同一列：四區交通額度＋輔具第一組/第二組
    t = RULES.transport_monthly
    row = (
        f"{t['region_1']:,} {t['region_2']:,} {t['region_3']:,} {t['region_4']:,} "
        f"{RULES.assistive_3yr:,} {RULES.assistive_3yr_group2:,}"
    )
    assert row in TABLES_TXT, f"附表二找不到「{row}」"


# ---------- 附表五：部分負擔比率 ----------

def test_copay_row_matches_yaml():
    # 原文一列 7 組三元組（B/C、D 四區、G、E/F；PDF 欄序不可靠，以「比率三元組
    # 的多重集合」對帳，另各組内容有 spot 斷言）
    m = re.search(r"((?:\d+ \d+ \d+ ){6}\d+ \d+ \d+)", TABLES_TXT)
    assert m, "附表五比率列格式漂移"
    nums = [int(x) for x in m.group(1).split()]
    triples = sorted(tuple(nums[i:i + 3]) for i in range(0, 21, 3))

    c = RULES.copay_percent
    expected = sorted([
        (c.care.class_1, c.care.class_2, c.care.class_3),
        (c.respite.class_1, c.respite.class_2, c.respite.class_3),
        (c.assistive.class_1, c.assistive.class_2, c.assistive.class_3),
        *[
            (r.class_1, r.class_2, r.class_3)
            for r in c.transport.values()
        ],
    ])
    assert triples == expected


def test_copay_class1_always_free():
    c = RULES.copay_percent
    assert c.care.class_1 == c.respite.class_1 == c.assistive.class_1 == 0
    assert all(r.class_1 == 0 for r in c.transport.values())


# ---------- 本文第 14 條：身分別 ↔ identity_class_map ----------

def test_identity_class_map_matches_article_14():
    assert "一、第一類：列冊之低收入戶、中低收入戶" in MAIN_TXT
    # 114 修正後列冊低收與中低收同屬第一類
    assert RULES.identity_class_map["low_income"] == 1
    assert RULES.identity_class_map["mid_low_income"] == 1
    assert "三、第三類：前二款以外者" in MAIN_TXT
    assert RULES.identity_class_map["none"] == 3


def test_level_1_excluded_in_article_7():
    assert "第一級為身體或心智未失能者，不納入本辦法給付範圍" in MAIN_TXT


# ---------- 1966 彙整：住宿式機構補助 ----------

def test_residential_amounts():
    res = RULES.residential
    m = re.search(r"最高每人每年(\d+)萬元之補助", T1966_TXT)
    assert m and int(m.group(1)) * 10000 == res.general_yearly
    m = re.search(r"調增補助為每人每年(\d+)萬元", T1966_TXT)
    assert m and int(m.group(1)) * 10000 == res.level4_up_yearly
    m = re.search(r"所得稅額未達(\d+)%", T1966_TXT)
    assert m and int(m.group(1)) == res.tax_rate_threshold
    m = re.search(r"長照需要等級達(\d+)級以上", T1966_TXT)
    assert m and int(m.group(1)) == res.min_level_no_meanstest
