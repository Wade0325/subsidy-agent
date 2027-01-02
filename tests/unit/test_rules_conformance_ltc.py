"""長照規則表 ↔ 法規原文對帳。

附表二/五讀 L0070059_長照給付辦法附表.txt、身分別讀本文節選、住宿式機構補助讀
《住宿式服務機構使用者補助方案》與 1966 彙整檔，用正則解析數字對帳 ltc-v*.yaml。行為斷言在 test_scheme_ltc.py。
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
RESIDENTIAL_TXT = (LAWS / "MOHW_住宿式服務機構使用者補助方案_115.txt").read_text(encoding="utf-8")
RESIDENTIAL_QA_TXT = (LAWS / "MOHW_住宿式服務機構使用者補助方案_問答集節選.txt").read_text(encoding="utf-8")

RULES = load_scheme_rules("ltc", LtcRules)

_LEVEL_CN = {2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八"}


# ---------- 附表二：各等級額度（逐列轉寫，每級一列）----------

def _level_row(level: int) -> re.Match:
    m = re.search(
        rf"^第{_LEVEL_CN[level]}級：照顧及專業服務（B、C 碼）每月給付額度 ([\d,]+) 元；"
        rf"家庭照顧者支持服務之喘息服務（G 碼）每年給付額度 ([\d,]+) 元。$",
        TABLES_TXT, re.M,
    )
    assert m, f"附表二找不到第{_LEVEL_CN[level]}級那一列（轉寫格式漂移）"
    return m


def _amount(text: str) -> int:
    return int(text.replace(",", ""))


def test_care_monthly_all_levels_in_source():
    for level, amount in RULES.care_monthly.items():
        assert _amount(_level_row(level)[1]) == amount, f"第{level}級照顧及專業服務額度不符"


def test_care_monthly_covers_2_to_8():
    assert sorted(RULES.care_monthly) == [2, 3, 4, 5, 6, 7, 8]


def test_respite_yearly():
    # 喘息額度在原表是合併儲存格：第二～六級一格、第七～八級一格
    for level in range(2, 9):
        want = RULES.respite_yearly.levels_7_8 if level >= 7 else RULES.respite_yearly.levels_2_6
        assert _amount(_level_row(level)[2]) == want, f"第{level}級喘息額度不符"


def test_transport_and_assistive_row():
    t = RULES.transport_monthly
    transport = (
        "交通接送服務（D 碼，分區見附表三）每月給付額度，第二級至第八級相同："
        f"第一區 {t['region_1']:,} 元；第二區 {t['region_2']:,} 元；"
        f"第三區 {t['region_3']:,} 元；第四區 {t['region_4']:,} 元。"
    )
    assert transport in TABLES_TXT, f"附表二找不到「{transport}」"
    assistive = (
        "輔具及居家無障礙環境改善服務（E、F 碼）每三年給付額度，第二級至第八級相同："
        f"第一組 {RULES.assistive_3yr:,} 元；第二組 {RULES.assistive_3yr_group2:,} 元。"
    )
    assert assistive in TABLES_TXT, f"附表二找不到「{assistive}」"


# ---------- 附表五：部分負擔比率 ----------

def test_copay_matches_yaml_by_column():
    # 逐欄對帳：先前只比「七組比率的多重集合」，喘息與輔具對調時照樣通過。
    # 轉寫時欄位是依 PDF 表格格線對應（見附表檔檔頭），不是依擷取出的表頭文字順序
    c = RULES.copay_percent
    columns = {
        "照顧及專業服務（B、C 碼）": c.care,
        "交通接送服務（D 碼）第一區": c.transport["region_1"],
        "交通接送服務（D 碼）第二區": c.transport["region_2"],
        "交通接送服務（D 碼）第三區": c.transport["region_3"],
        "交通接送服務（D 碼）第四區": c.transport["region_4"],
        "輔具及居家無障礙環境改善服務（E、F 碼）": c.assistive,
        "家庭照顧者支持服務之喘息服務（G 碼）": c.respite,
    }
    for label, t in columns.items():
        row = (
            f"{label}部分負擔比率：第一類 {t.class_1}%；第二類 {t.class_2}%；第三類 {t.class_3}%。"
        )
        assert row in TABLES_TXT, f"附表五找不到「{row}」"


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


# ---------- 住宿式服務機構使用者補助方案 ----------

SEVERE = "住宿式服務機構使用者補助／中、重度失能："
EXISTING = "住宿式服務機構使用者補助／既有住民："
ADDON = "身心障礙者住宿費用加碼補助／"


def _residential_row(item: str) -> str:
    """補助金額表逐列轉寫，每一種資格一列。"""
    rows = [ln for ln in RESIDENTIAL_TXT.splitlines() if ln.startswith(item)]
    assert len(rows) == 1, f"補助金額表找不到「{item}」那一列（轉寫格式漂移）"
    return rows[0]


def test_residential_monthly_amounts_by_row():
    res = RULES.residential
    for item, amount in {
        SEVERE: res.monthly,
        EXISTING: res.existing_resident_monthly,
        ADDON: res.disability_addon_monthly,
    }.items():
        assert f"補助金額 {amount:,} 元/每月；" in _residential_row(item), f"「{item}」的金額不符"


def test_residential_conditions():
    res = RULES.residential
    severe, existing = _residential_row(SEVERE), _residential_row(EXISTING)
    assert f"1.經評估長照需要等級達 {res.min_level} 級以上、2.持有身心障礙證明中度以上；" in severe
    assert f"資格認定條件：{res.existing_resident_before}前(不含)已實際入住機構" in existing
    assert f"未經評估或經評估未達 {res.min_level} 級者" in existing
    for row in (severe, existing):  # 卡片寫「當月住滿一半以上的日數才算一個月」
        assert "當月入住日數達當月日曆天數 1/2 以上者，認列 1 個月" in row


def test_residential_addon_group_and_the_exception():
    """加碼補助給誰、什麼時候可以改申請住宿式機構補助，寫在伍、一(二)1(2) 那一句，不在金額表。"""
    res = RULES.residential
    text = next(ln for ln in RESIDENTIAL_TXT.splitlines() if "身心障礙者住宿費用加碼補助：" in ln)
    assert f"{res.disability_addon_approved_until}或以前年度已依" in text and "核定在案" in text
    assert "持有中度以上身心障礙證明者" in text
    m = re.search(r"每月補助總額仍未達 (\d+) 萬 ([\d,]+) 元者，不在此限", text)
    assert m, "方案找不到「合計未達」的門檻"
    assert int(m[1]) * 10000 + _amount(m[2]) == res.monthly


def test_residential_monthly_and_yearly_max_on_the_1966_page():
    # 結果卡片的「來源」連到這一頁，點開要看得到同樣的數字
    m = re.search(r"每人每月最高(\d+)萬([\d,]+)元、每年最高(\d+)萬元", T1966_TXT)
    assert m, "1966 頁找不到每月與每年的上限"
    assert int(m[1]) * 10000 + _amount(m[2]) == RULES.residential.monthly
    assert int(m[3]) * 10000 == RULES.residential.monthly * 12


def test_residential_application_deadline():
    until = RULES.residential.apply_until
    assert f"申請受理期限至當年度 {until}止。" in RESIDENTIAL_TXT
    # 方案拾貳：115 年度的時程和方案寫的不同，另外函知。實際日期在問答集
    assert f"第二階段申請期限前，即 {until}前提出申請" in RESIDENTIAL_QA_TXT


def test_residential_excluded_groups():
    """卡片逐項寫出不得申請的情形；原文多一項、少一項時，提醒要跟著改。"""
    text = RESIDENTIAL_TXT.split("不得申請本方案之住宿式服務機構使用者補助：\n")[1].split("\n(二)")[0]
    listed = [
        "領取身心障礙者住宿式照顧費用補助者",
        "領有中低收入失能老人機構公費安置費補助者",
        "榮民之家之安養床、失能養護床公費及失智養護床公費使用者",
        "醫療機構附設護理之家收住之公務預算補助住民",
        "已領取其他中央政府公告辦理之同性質住宿式補助者",
    ]
    items = text.splitlines()
    assert len(items) == len(listed)
    for item, who in zip(items, listed, strict=True):
        assert item.endswith(f"{who}。")
