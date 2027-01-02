"""試算結果的個人化法規引用。

依使用者輸入與判定結果，從 300 億作業規定語料中挑出支撐該次試算的原文段落
（身分定義、申請資格、所得基準、金額分級、加碼倍數），並給每段一句「逐字存在
於原文」的引句供前端標亮。只在 API 層呼叫，engine.py 維持與語料無關。
"""

from __future__ import annotations

from functools import lru_cache

from app.calc.loader import latest_ruleset
from app.chat.models import Chunk
from app.chat.parse import build_chunks
from app.schemas.calc_io import CalcInput, CalcResult, EstimateCitation

_LAW = "三百億元中央擴大租金補貼專案計畫作業規定"


@lru_cache(maxsize=1)
def _rule_chunks() -> dict[str, Chunk]:
    return {c.ref: c for c in build_chunks("rent") if c.law_name == _LAW}


def _line_with(chunk: Chunk, keyword: str) -> str | None:
    """回傳 chunk 原文中含關鍵字的整行（逐字存在，前端 indexOf 可定位）。

    先找「以關鍵字開頭」的行，避免撞到僅提及關鍵字的他行（如金額表
    「第二級：非屬第一級及第三級條件者」含「第三級」字樣）。
    """
    lines = [line.strip() for line in chunk.text.split("\n") if line.strip()]
    for line in lines:
        if line.startswith(keyword):
            return line
    for line in lines:
        if keyword in line:
            return line
    return None


def _identity_quote(inp: CalcInput, result: CalcResult) -> tuple[str, str] | None:
    """第二點名詞定義：依「實際用上的加碼身分」挑定義句（年齡、婚姻等規定）。"""
    reason = result.multiplier_reason or ""
    if "單身青年" in reason:
        return "第二點", "單身青年：指成年未達四十歲單身者"
    if "新婚" in reason:
        return "第二點", "新婚家庭：指申請人於審查基準日前二年內結婚者"
    if "未成年子女" in reason:
        return "第二點", "育有未成年子女（胎兒）家庭：指申請人或其配偶育有未成年子女（胎兒）者"
    return None


def _bonus_quote(result: CalcResult) -> str | None:
    """加碼表：依擇高勝出的身分挑對應列。"""
    reason = result.multiplier_reason or ""
    if "單身青年" in reason:
        return "單身青年：一點二倍"
    if "新婚（115/1/1 後登記）" in reason:
        return "一百十五年一月一日後（含本日）登記結婚：一點五倍"
    if "新婚（114/12/31 前登記）" in reason:
        return "一百十四年十二月三十一日前（含本日）登記結婚：一點三倍"
    if "含 115 後新生兒" in reason:
        return "一人二倍、二人二點五倍、三人三倍"
    if "未成年子女" in reason:
        return "一人一點四倍、二人一點六倍、三人一點八倍"
    if "經濟弱勢" in reason:
        return "經濟弱勢：一點四倍"
    if "社會弱勢" in reason:
        return "社會弱勢：一點二倍"
    return None


def build_estimate_citations(inp: CalcInput, result: CalcResult) -> list[EstimateCitation]:
    chunks = _rule_chunks()
    annexes = latest_ruleset().annexes
    picked: list[tuple[str, str | None]] = []  # (chunk ref, quote 關鍵字或整句)

    # 1. 身分定義（年齡/婚姻/育兒規定）——引用實際採計的那條定義
    identity = _identity_quote(inp, result)
    if identity:
        picked.append(identity)

    # 2. 申請資格（第四點）：不合格者引用被駁回的那款，否則引用自有房屋要件
    if inp.owns_home:
        picked.append(("第四點", "家庭成員均無自有房屋"))
    elif inp.other_housing_subsidy:
        picked.append(("第四點", "均未接受政府社會住宅、出租住宅或其他住宅相關協助"))
    else:
        picked.append(("第四點", "家庭成員均無自有房屋"))

    # 3. 房屋合法性（第五點）：僅在此項造成不合格時引用
    if not inp.housing_legal:
        picked.append(("第五點", None))

    # 4. 所得基準：引用該縣市那一列（未列名縣市落「其餘縣（市）」）
    income_chunk = chunks.get(annexes.income)
    if income_chunk is not None:
        county_kw = inp.county if inp.county in income_chunk.text else "其餘縣（市）"
        picked.append((annexes.income, county_kw))

    # 5. 金額分級：引用判定到的級距條件列
    if result.level:
        picked.append((annexes.amount, f"第{'一二三'[result.level - 1]}級"))

    # 6. 加碼倍數：引用擇高勝出的那列
    bonus = _bonus_quote(result)
    if bonus:
        picked.append((annexes.bonus, bonus))

    citations: list[EstimateCitation] = []
    for ref, keyword in picked:
        chunk = chunks.get(ref)
        if chunk is None:
            continue
        quote = _line_with(chunk, keyword) if keyword else None
        citations.append(
            EstimateCitation(
                n=len(citations) + 1,
                law_name=chunk.law_name,
                ref=chunk.ref,
                url=chunk.source_url,
                revised=chunk.revised,
                text=chunk.text,
                quote=quote,
            )
        )
    return citations
