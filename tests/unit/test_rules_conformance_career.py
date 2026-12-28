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

LAWS = Path(__file__).resolve().parents[2] / "reference" / "laws"

# 原文有固定寬度換行（數字會被折行），對帳前先去掉換行
PIONEER_TXT = (LAWS / "FL092538_產業新尖兵計畫.txt").read_text(encoding="utf-8").replace("\n", "")
REWARD_TXT = (LAWS / "FL094124_失業青年職前訓練獎勵要點.txt").read_text(encoding="utf-8").replace("\n", "")
EI_TXT = (LAWS / "FL023221_就業保險法.txt").read_text(encoding="utf-8").replace("\n", "")
SALARY_TXT = (LAWS / "BLI_勞保投保薪資分級表_115.txt").read_text(encoding="utf-8")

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

def test_insured_age_bounds():
    # 第5條：年滿十五歲以上，六十五歲以下之受僱勞工（納保年齡）
    m = re.search(f"年滿({_CN})歲以上，({_CN})歲以下之下列受僱勞工", EI_TXT)
    assert m
    assert cn_to_number(m.group(1)) == EI_RULES.benefit.insured_age_min
    assert cn_to_number(m.group(2)) == EI_RULES.benefit.insured_age_max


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


# ---------- 投保薪資分級表（BLI，115 年版）----------

def test_salary_table_bounds():
    rows = re.findall(
        r"^第(\d+)級：月薪資總額 [\d,]+ 元(?:以下|至 [\d,]+ 元|以上)，月投保薪資 ([\d,]+) 元。$",
        SALARY_TXT, re.M,
    )
    assert len(rows) == 11, "分級表應為 11 級（格式漂移會讓某列靜默漏檢）"
    amounts = [int(a.replace(",", "")) for _, a in rows]
    assert max(amounts) == EI_RULES.benefit.insured_salary_cap
    assert min(amounts) == EI_RULES.benefit.insured_salary_floor
