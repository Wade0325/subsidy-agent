"""生成端數字接地檢查：答案裡的金額與倍數，必須真的出自依據或試算結果。

動機（實測）：使用者說「月收 4 萬」，模型卻在答案寫「2人家庭月收 8.4 萬」。
補貼問答錯一個數字就是錯誤資訊，而 RAG 路徑的生成端原本沒有任何輸出驗證
（fullcontext 路徑有 locate_quote 逐字驗證，RAG 路徑沒有對應機制）。

難點是語料寫中文數字（「六萬一千一百三十七元」「一點三倍」），模型答案寫阿拉伯
數字（「61,137元」「1.3倍」），直接字串比對會全部誤判，所以先做數字正規化。

限制（重要）：答案是串流送出的，偵測到問題時字已經在使用者畫面上了，無法收回。
這一層是**監控訊號**而非硬性攔截——會寫 warning 並在 done 事件回報，
讓問題可被觀測與統計，而不是靜默發生。
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger("rent.verify")

_CN_DIGIT = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_BIG = {"萬": 10**4, "億": 10**8}
_CN_CHARS = "".join(list(_CN_DIGIT) + list(_CN_UNIT) + list(_CN_BIG) + ["點"])


def _cn_section(text: str) -> int | None:
    """轉換萬／億以下的一段中文數字，例如「六萬一千一百三十七」的「一千一百三十七」。

    相鄰兩個數字字元（「一二三」「三五萬」「一兩萬」）不是合法的中文數字寫法，
    多半是「數千」「上百」這類概數或列舉。原本的寫法會靜默取最後一個數字
    （「一二三」→3、「三五萬」→50000），導致依據裡的「數千元」被正規化成
    「1000元」，模型捏造的「每月可領 1,000 元」反而被判定為有出處。
    這種漂白比漏判危險得多，故遇到就回 None 不轉換。
    """
    total = 0
    current: int | None = None
    for ch in text:
        if ch in "零〇":
            # 零是位值佔位符不是數字：「五萬零七百」＝50,700、「四萬三千零二十三」
            # ＝43,023 都是合法寫法（附表一的所得基準就這樣寫），不能當成相鄰數字。
            continue
        if ch in _CN_DIGIT:
            if current is not None:
                return None  # 連續數字字元（「一二三」「三五萬」），非合法寫法
            current = _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            total += (current if current is not None else 1) * _CN_UNIT[ch]
            current = None
    return total + (current or 0)


def cn_to_number(text: str) -> float | None:
    """把一段純中文數字轉成數值；「一點三」→ 1.3、「六萬一千一百三十七」→ 61137。"""
    if not text:
        return None
    if "點" in text:
        whole, _, frac = text.partition("點")
        # 「點」不一定是小數點——「第三點」是條號、「五點五萬」的小數後還有位數單位。
        # 兩種情形都回 None（不轉換），寧可漏判也不要產生錯誤數值。
        if not frac or any(c in _CN_UNIT or c in _CN_BIG for c in frac):
            return None
        digits = "".join(str(_CN_DIGIT[c]) for c in frac if c in _CN_DIGIT)
        if not digits:
            return None
        base = _cn_section(whole) if whole else 0
        if base is None:
            return None
        return float(f"{base}.{digits}")
    total = 0
    rest = text
    for unit_char, scale in (("億", _CN_BIG["億"]), ("萬", _CN_BIG["萬"])):
        if unit_char in rest:
            head, _, rest = rest.partition(unit_char)
            section = _cn_section(head)
            if section is None:
                return None
            total += section * scale
    section = _cn_section(rest)
    if section is None:
        return None
    total += section
    return float(total) if total else None


def _plain(value: float) -> str:
    """不用 %g：它對 ≥1e6 會輸出科學記號（1e+06），而下游的金額正則會從中
    擷到「06元」＝6 元——正確引用被誤報為無出處，捏造的小額反而被漂白。"""
    return format(value, "f").rstrip("0").rstrip(".")


# 兩種情形要轉：兩字以上的中文數字串（六萬一千…），
# 以及緊接金額/倍數單位的單一「數字」（「一倍」「三元」）——後者只有一個字，
# 用 {2,} 會漏掉，導致有出處的「1倍」被誤報。
#
# 單字規則刻意只收數字（一～九），不收位數單位（十百千萬億）：「數千元」「上百元」
# 這類概數若被轉成「1000元」「100元」，模型捏造的「每月可領 1,000 元」就會被
# 判定為有出處。代價是「十元」這種寫法不轉換，可能誤報——噪音遠比漂白安全。
_CN_DIGIT_CHARS = "".join(_CN_DIGIT)
_CN_RUN = re.compile(f"[{_CN_CHARS}]{{2,}}|[{_CN_DIGIT_CHARS}](?=[元倍])")


def normalize_numbers(text: str) -> str:
    """把文字中的中文數字統一轉成阿拉伯數字，供接地比對。"""
    def repl(m: re.Match) -> str:
        value = cn_to_number(m.group(0))
        return m.group(0) if value is None else _plain(value)

    return _CN_RUN.sub(repl, text)


# 只驗「有單位」的數字：金額與倍數。條號、年份、人數不在此列——
# 那些錯了不會直接造成金錢損失，且誤判率高。
_AMOUNT = re.compile(r"([\d][\d,]*(?:\.\d+)?)\s*(元|倍)")


def _values(text: str) -> set[tuple[float, str]]:
    found = set()
    for raw, unit in _AMOUNT.findall(normalize_numbers(text)):
        try:
            found.add((float(raw.replace(",", "")), unit))
        except ValueError:
            continue
    return found


def _ungrounded_against(answer: str, haystack: set[tuple[float, str]]) -> list[str]:
    if not answer.strip():
        return []
    # 依據裡出現的數字，其常見換算（萬元、乘除）不追——只比對字面值，
    # 寧可漏報也不要誤報，否則警告會被雜訊淹沒而失去監控價值。
    return [
        f"{_plain(value)}{unit}"
        for value, unit in sorted(_values(answer))
        if (value, unit) not in haystack
    ]


def source_values(sources: list[str]) -> set[tuple[float, str]]:
    """把依據文字預先解析成數值集合。

    fullcontext 模式的依據是整包語料（數萬字），逐句檢查時若每次重解析會是
    O(句數 × 語料)，故拆出來讓呼叫端算一次。
    """
    return _values("\n".join(sources))


def ungrounded_amounts(answer: str, sources: list[str]) -> list[str]:
    """回傳答案中「找不到出處」的金額／倍數，全部有據則回空 list。"""
    return _ungrounded_against(answer, source_values(sources))


def log_ungrounded(answer: str, sources: list[str]) -> list[str]:
    """檢查並記錄；回傳無出處的數字清單供上層回報。"""
    bad = ungrounded_amounts(answer, sources)
    if bad:
        logger.warning("答案含無出處的數字：%s", "、".join(bad))
    return bad


_SENTENCE_END = "。！？\n"

SUPPRESSED_NOTE = (
    "\n\n（本回答中有部分金額無法從引用的法規條文直接佐證，已略去。"
    "精確金額請使用本站的試算問卷，它會逐題確認你的條件後以確定性規則計算。）"
)


def stream_grounded(stream, sources: list[str]):
    """逐句過濾串流輸出：含「無出處金額」的句子不送給使用者。

    這是把數字接地從「監控」升級成「強制」的關鍵——LLM 可以**引述**法規裡的
    金額（附表四寫「二千四百元」，答案寫「2,400 元」算有據），但不能**產生**
    新的數字。算術結果在定義上不會出現在法規原文裡（2,400 × 1.2 = 2,880，
    而 2,880 不在任何條文中），所以「模型自己算了」是機械可偵測的。

    逐句而非逐段：中文句子短，緩衝一句對體感影響小，但足以在送出前判斷。
    句子被丟棄時不做改寫（改寫等於再讓 LLM 產生內容），只在結尾附上說明。

    強度取決於 sources 的範圍：RAG 路徑只給檢索命中的幾條，判別很銳利；
    fullcontext 路徑的依據是整包語料，幾乎任何看似合理的金額都能在某處找到
    （例如 3,600 元是新北市偏遠區第一級的金額），此時只擋得住純算術結果。
    這個不對稱是 fullcontext 模式的固有限制，不是實作缺陷。
    """
    haystack = source_values(sources)
    buf = ""
    suppressed = 0

    def check(sentence: str) -> str | None:
        nonlocal suppressed
        bad = _ungrounded_against(sentence, haystack)
        if not bad:
            return sentence
        suppressed += 1
        logger.warning("略去含無出處金額的句子（%s）：%s", "、".join(bad), sentence.strip()[:60])
        return None

    for delta in stream:
        buf += delta
        while True:
            idx = next((i for i, ch in enumerate(buf) if ch in _SENTENCE_END), None)
            if idx is None:
                break
            sentence, buf = buf[: idx + 1], buf[idx + 1 :]
            kept = check(sentence)
            if kept:
                yield kept
    if buf.strip():
        kept = check(buf)
        if kept:
            yield kept
    if suppressed:
        yield SUPPRESSED_NOTE
