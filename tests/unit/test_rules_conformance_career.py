"""職涯規則表 ↔ 法規原文對帳。

直接讀 reference/laws/ 原文，用正則解析數字，再與 schemes/rules/ 的 yaml 對帳；
原文改版而 yaml 沒跟上就會紅。散文資格條件（年齡邊界、一次為限等）的行為
斷言在 test_scheme_pioneer.py / test_scheme_unemployment.py。
"""

from __future__ import annotations

import re
from pathlib import Path

from app.calc.schemes.loader import load_scheme_rules
from app.chat.verify import cn_to_number
from app.schemas.scheme_rules import PioneerRules, UnemploymentRules

ROOT = Path(__file__).resolve().parents[2]
LAWS = ROOT / "reference" / "laws"

# 原文有固定寬度換行（數字會被折行），對帳前先去掉換行
PIONEER_TXT = (LAWS / "FL092538_產業新尖兵計畫.txt").read_text(encoding="utf-8").replace("\n", "")
REWARD_TXT = (LAWS / "FL094124_失業青年職前訓練獎勵要點.txt").read_text(encoding="utf-8").replace("\n", "")
EI_TXT = (LAWS / "FL023221_就業保險法.txt").read_text(encoding="utf-8").replace("\n", "")
EI_DETAIL_TXT = (LAWS / "FL023222_就業保險法施行細則.txt").read_text(encoding="utf-8").replace("\n", "")
SALARY_TXT = (LAWS / "MOL_就業保險投保薪資分級表_116.txt").read_text(encoding="utf-8")
# 新制施行前的上限：115 年就業保險準用的勞工保險投保薪資分級表（已被取代，不在問答的語料裡）
OLD_SALARY_TXT = (LAWS / "BLI_勞保投保薪資分級表_115.txt").read_text(encoding="utf-8")
NEW_RULES_2027_TXT = (LAWS / "MOL_2027年勞動新制_就業保險.txt").read_text(encoding="utf-8")

PIONEER_RULES = load_scheme_rules("pioneer", PioneerRules)
EI_RULES = load_scheme_rules("unemployment", UnemploymentRules)

_CN = "[一二三四五六七八九十百千萬]+"


def _num(pattern: str, text: str) -> float:
    m = re.search(pattern, text)
    assert m, f"原文找不到樣式：{pattern}"
    value = cn_to_number(m.group(1))
    assert value is not None, f"中文數字解析失敗：{m.group(1)}"
    return value


# ---------- 產業新尖兵（FL092538）----------

def test_pioneer_age_range():
    m = re.search(f"補助對象為年滿({_CN})歲至({_CN})歲", PIONEER_TXT)
    assert m
    assert cn_to_number(m.group(1)) == PIONEER_RULES.pioneer.age_min
    assert cn_to_number(m.group(2)) == PIONEER_RULES.pioneer.age_max


def test_pioneer_training_fee_cap():
    got = _num(f"訓練費用合計最高({_CN})元", PIONEER_TXT)
    assert got == PIONEER_RULES.pioneer.training_fee_cap


def test_pioneer_self_pay():
    got = _num(f"繳交自行負擔之新臺幣（以下同）({_CN})元訓練費用", PIONEER_TXT)
    assert got == PIONEER_RULES.pioneer.self_pay


def test_pioneer_refund_days():
    got = _num(f"結訓日次日起({_CN})日內，已依法參加就業保險", PIONEER_TXT)
    assert got == PIONEER_RULES.pioneer.self_pay_refund_days


def test_pioneer_once_only():
    assert "青年參加本計畫以一次為限" in PIONEER_TXT
    assert PIONEER_RULES.pioneer.once_per_person


# ---------- 學習獎勵金（FL094124）----------

def test_reward_monthly_and_cap():
    m = re.search(f"政策性產業課程：每月發給新臺幣({_CN})元，合計不得超過新臺幣({_CN})元", REWARD_TXT)
    assert m
    assert cn_to_number(m.group(1)) == PIONEER_RULES.reward.monthly
    assert cn_to_number(m.group(2)) == PIONEER_RULES.reward.total_cap


def test_reward_min_hours():
    got = _num(f"每月訓練總時數應達({_CN})小時以上", REWARD_TXT)
    assert got == PIONEER_RULES.reward.min_monthly_hours


def test_reward_exclusive_with_benefit():
    assert "領取失業給付或職業訓練生活津貼期間，不得領取" in REWARD_TXT
    assert PIONEER_RULES.reward.exclusive_with_unemployment_benefit


# ---------- 失業給付（FL023221）----------

def test_insured_age_min():
    # 第5條：年滿十五歲以上之下列受僱勞工（納保年齡，沒有上限）
    got = _num(f"年滿({_CN})歲以上之下列受僱勞工", EI_TXT)
    assert got == EI_RULES.benefit.insured_age_min


def test_new_rules_effective_date():
    # 施行細則第26條：這次修正自一百十六年一月一日施行（母法的施行日由行政院另定，同一天）
    m = re.search(
        f"一百十五年十二月二十三日修正發布之條文，自({_CN})年({_CN})月({_CN})日施行", EI_DETAIL_TXT
    )
    assert m
    year, month, day = (cn_to_number(g) for g in m.groups())
    got = EI_RULES.previous.replaced_on
    assert (year, month, day) == (got.year - 1911, got.month, got.day)


def test_previous_insured_age_max():
    m = re.search(r"刪除(\d+)歲投保年齡上限", NEW_RULES_2027_TXT)
    assert m
    assert int(m.group(1)) == EI_RULES.previous.insured_age_max


def test_benefit_ratio_and_default_months():
    ratio = _num(f"平均月投保薪資百分之({_CN})按月發給", EI_TXT)
    assert ratio / 100 == EI_RULES.benefit.ratio
    months = _num(f"按月發給，最長發給({_CN})個月", EI_TXT)
    assert months == EI_RULES.benefit.months_default


def test_benefit_extended():
    m = re.search(f"已年滿({_CN})歲或領有社政主管機關核發之身心障礙證明者，最長發給({_CN})個月", EI_TXT)
    assert m
    assert cn_to_number(m.group(1)) == EI_RULES.benefit.extended_age
    assert cn_to_number(m.group(2)) == EI_RULES.benefit.months_extended


def test_benefit_dependent_bonus():
    bonus = _num(f"平均月投保薪資百分之({_CN})加給", EI_TXT)
    assert bonus / 100 == EI_RULES.benefit.dependent_bonus
    cap = _num(f"最多計至百分之({_CN})", EI_TXT)
    # 加給上限 20% ÷ 每人 10% = 最多採計 2 人
    assert round(cap / bonus) == EI_RULES.benefit.dependent_max


def test_benefit_min_years():
    got = _num(f"保險年資合計滿({_CN})年以上", EI_TXT)
    assert got == 1  # 年資門檻寫死在 unemployment.py 的判定（< 1 年不合格）


def test_early_reemployment_allowance():
    # 第18條；unemployment.py 的「相關給付」會把它寫給使用者看
    ratio = _num(f"尚未請領之失業給付金額之百分之({_CN})，一次發給提早就業獎助津貼", EI_TXT)
    assert ratio / 100 == EI_RULES.related.early_reemployment_ratio


def test_training_living_allowance():
    # 第19條；同上
    m = re.search(f"平均月投保薪資百分之({_CN})發給職業訓練生活津貼，最長發給({_CN})個月", EI_TXT)
    assert m
    ratio = cn_to_number(m.group(1))
    assert ratio is not None and ratio / 100 == EI_RULES.related.training_allowance_ratio
    assert cn_to_number(m.group(2)) == EI_RULES.related.training_allowance_months


# ---------- 投保薪資分級表 ----------

def _salary_levels(text: str) -> list[int]:
    rows = re.findall(
        r"^第\d+級：月薪資總額 [\d,]+ 元(?:以下|至 [\d,]+ 元|以上)，月投保薪資 ([\d,]+) 元。$",
        text, re.M,
    )
    return [int(a.replace(",", "")) for a in rows]


def test_salary_table_cap():
    levels = _salary_levels(SALARY_TXT)
    assert len(levels) == 12, "分級表應為 12 級（格式漂移會讓某列靜默漏檢）"
    assert max(levels) == EI_RULES.benefit.insured_salary_cap


def test_salary_table_title_says_the_top_level():
    # 標題的「最高一級」是整理時加的，分級表改版時要跟著改
    m = re.search(r"^◎ .*最高一級 ([\d,]+) 元", SALARY_TXT, re.MULTILINE)
    assert m
    assert int(m.group(1).replace(",", "")) == max(_salary_levels(SALARY_TXT))


def test_salary_cap_in_the_health_check_form():
    # 健檢表單的說明寫在前端，不讀規則表：分級表改版時漏改，填的人會看到舊的上限
    form = (ROOT / "frontend" / "src" / "profile.ts").read_text(encoding="utf-8")
    m = re.search(r'field: "avg_insured_salary",.*?上限 ([\d,]+)', form, re.DOTALL)
    assert m, "profile.ts 的平均月投保薪資沒有寫上限：欄位或說明改了的話，跟著改這個測試"
    assert int(m.group(1).replace(",", "")) == EI_RULES.benefit.insured_salary_cap


def test_salary_table_link_is_the_table_in_the_corpus():
    # 健檢結果的連結要打開問答引用的同一張表：分級表改版時只換一邊，就會連到舊的
    assert EI_RULES.benefit.salary_table_source_url in SALARY_TXT


def test_salary_cap_matches_press_release():
    # 分級表之外的第二個出處：勞動部新聞稿寫的上限
    m = re.search(r"提高投保薪資上限為(\d+)萬(\d+)元", NEW_RULES_2027_TXT)
    assert m
    assert int(m.group(1)) * 10000 + int(m.group(2)) == EI_RULES.benefit.insured_salary_cap


def test_previous_salary_cap():
    levels = _salary_levels(OLD_SALARY_TXT)
    assert len(levels) == 11
    assert max(levels) == EI_RULES.previous.insured_salary_cap
