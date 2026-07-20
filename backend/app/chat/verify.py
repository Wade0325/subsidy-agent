"""生成端數字接地檢查：答案裡的金額與倍數，必須真的出自依據或試算結果。

動機（實測）：使用者說「月收 4 萬」，模型卻在答案寫「2人家庭月收 8.4 萬」。
補貼問答錯一個數字就是錯誤資訊，而 RAG 路徑的生成端原本沒有任何輸出驗證
（fullcontext 路徑有 locate_quote 逐字驗證，RAG 路徑沒有對應機制）。

難點是語料寫中文數字（「六萬一千一百三十七元」「一點三倍」），模型答案寫阿拉伯
數字（「61,137元」「1.3倍」），直接字串比對會全部誤判，所以先做數字正規化。

本模組同時提供兩種用法：
- `stream_grounded`：串流時逐句攔截，含無出處金額的句子不送給使用者（硬性）
- `log_ungrounded`：事後檢查並記錄，供監控與 done 事件回報

判別的核心是「引述 vs 產生」：模型可以照抄法規裡的金額，但算術結果在定義上
不會出現在條文中（2,400 × 1.2 = 2,880，而 2,880 不在任何條文裡），因此
「模型自己算了」是機械可偵測的。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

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


# 數字後面接的「非金額」單位：這些是條號、日期、人數等，錯了不直接造成金錢損失，
# 且誤判率高，一律不驗。
_NON_AMOUNT_SUFFIX = "年月日時分秒條項款目點級人歲次件位個名週天倍%％度回種類"
_NUM = r"\d[\d,]*(?:\.\d+)?"
_SCALE = {"萬": 10**4, "億": 10**8}

# 帶單位的金額／倍數。萬、億要納入，否則「3 萬元」完全不會被檢查。
_EXPLICIT = re.compile(rf"({_NUM})\s*([萬億])?\s*(元|倍|塊)")
# 沒接單位的數字。只收「像金額的」——有千分位逗號，或 ≥1000——且後面不是
# 年月日條號那類單位。這是為了擋住區間與列舉寫法：「2,880 至 3,000 元」裡的
# 2,880 沒接單位，舊版完全不檢查，而後面那個有出處的 3,000 還會讓整句放行。
_BARE = re.compile(rf"({_NUM})\s*(?![{_NON_AMOUNT_SUFFIX}萬億元塊\d])")

_FULLWIDTH = str.maketrans("０１２３４５６７８９，．", "0123456789,.")


def _to_float(raw: str) -> float | None:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


@dataclass(frozen=True)
class Amounts:
    """一段文字裡的金額資訊：帶單位的配對，以及所有出現過的數值。"""

    pairs: frozenset[tuple[float, str]]
    values: frozenset[float]


def _extract(text: str) -> Amounts:
    text = normalize_numbers(text.translate(_FULLWIDTH))
    pairs: set[tuple[float, str]] = set()
    values: set[float] = set()
    for raw, scale, unit in _EXPLICIT.findall(text):
        value = _to_float(raw)
        if value is None:
            continue
        value *= _SCALE.get(scale, 1)
        pairs.add((value, "元" if unit == "塊" else unit))
        values.add(value)
    for raw in _BARE.findall(text):
        value = _to_float(raw)
        if value is not None and ("," in raw or value >= 1000):
            values.add(value)
    return Amounts(frozenset(pairs), frozenset(values))


def _ungrounded_against(answer: str, haystack: Amounts) -> list[str]:
    """回傳答案中找不到出處的金額；帶單位者要求單位也相符。

    依據裡出現的數字，其常見換算（乘除、四捨五入）不追——只比對字面值，
    寧可漏報也不要誤報，否則警告會被雜訊淹沒而失去價值。
    """
    if not answer.strip():
        return []
    found = _extract(answer)
    bad = [
        f"{_plain(value)}{unit}"
        for value, unit in sorted(found.pairs)
        if (value, unit) not in haystack.pairs
    ]
    # 沒接單位的數字（區間、列舉、「新臺幣 2,880」）比對數值即可，不論單位
    bad += [
        _plain(value)
        for value in sorted(found.values - {v for v, _ in found.pairs})
        if value not in haystack.values
    ]
    return bad


def source_values(sources: list[str]) -> Amounts:
    """把依據文字預先解析成金額資訊。

    fullcontext 模式的依據是整包語料（數萬字），逐句檢查時若每次重解析會是
    O(句數 × 語料)，故拆出來讓呼叫端算一次。
    """
    return _extract("\n".join(sources))


def ungrounded_amounts(answer: str, sources: list[str]) -> list[str]:
    """回傳答案中「找不到出處」的金額／倍數，全部有據則回空 list。"""
    return _ungrounded_against(answer, source_values(sources))


def log_ungrounded(answer: str, sources: list[str]) -> list[str]:
    """檢查並記錄；回傳無出處的數字清單供上層回報。"""
    bad = ungrounded_amounts(answer, sources)
    if bad:
        logger.warning("答案含無出處的數字：%s", "、".join(bad))
    return bad


# 個案化判定：把規則套到「這個使用者」身上得出結論。這也是「算」的一部分，
# 只是算出來的是分類而非金額——而它能通過數字接地檢查，因為引述的數字確實
# 在條文裡（實測「您符合…板橋區第二級上限 4,000 元」，單身未滿 40 應為
# 第三級 2,400 元）。級距、資格、適用倍數一律由問卷＋確定性引擎判定。
# 視窗刻意放寬到整句：實測漏掉的正是「您符合單身青年（1.2倍加碼）及板橋區
# 第二級上限（4,000元）資格。」——判定動詞與被判定的名詞之間可以隔很遠。
_S = r"[^。！？\n]*?"
_CASE_SPECIFIC = [
    re.compile(rf"(你|您|妳){_S}(屬|是|為|符合|適用|列入){_S}第?[一二三1-3]\s*級"),
    re.compile(rf"(屬於?|列為){_S}第?[一二三1-3]\s*級"),
    re.compile(rf"(你|您|妳){_S}(符合|不符合|具備|不具備|滿足){_S}(資格|條件|身分)"),
    re.compile(rf"(你|您|妳){_S}(適用|可獲|可乘|享有){_S}倍"),
    re.compile(rf"(你|您|妳){_S}(可領|能領|可獲得|可申請到|每月可)"),
]
# 「規則說明」語氣的豁免：條文本身就長這樣（「第三級：家庭成員一人…」），
# 不能因為出現「第三級」三個字就把整份說明砍掉。
_RULE_STATEMENT = re.compile(r"第[一二三1-3]\s*級[：:，,]|級距|條件如下|依附表|附表[一二三四五六]")


# 「拒絕判定」的語氣要豁免：「無法直接判定您可領金額」正是我們希望模型講的話，
# 卻含有「您可領」而被誤攔（實測發生過）。注意這指的是「拒絕做判定」，
# 不是「判定為否定」——「您不符合資格」仍然是個案判定，照樣攔下。
_REFUSAL = re.compile(
    r"(無法|不能|無從|不予|不會|沒辦法|不由|須|需|請|建議)[^。！？\n]{0,10}"
    r"(判定|判斷|告知|計算|推估|確定|提供|回答|問卷|試算|審查)"
)


def case_specific_claims(text: str) -> list[str]:
    """回傳文字中「把規則套到使用者身上」的判定語句；純規則說明與拒絕判定不算。"""
    if _RULE_STATEMENT.search(text) and not any(
        p.search(text) for p in _CASE_SPECIFIC[:1] + _CASE_SPECIFIC[2:]
    ):
        return []
    found = []
    for pattern in _CASE_SPECIFIC:
        m = pattern.search(text)
        # 命中位置之前若出現「無法判定…」這類拒絕語氣，視為免責句而非判定
        if m and not _REFUSAL.search(text[: m.end()]):
            found.append(m.group(0))
    return found


_SENTENCE_END = "。！？\n"
# 子句切點：整句被判定有問題時，退而逐子句檢查，讓正確的法規引述不會被
# 同句裡的一個壞數字一起帶走（模型也常整段只用逗號、完全不下句號）。
_CLAUSE_SPLIT = re.compile(r"(?<=[，；、])")

SUPPRESSED_NOTE = (
    "\n\n（本回答中有部分內容涉及個案金額或資格判定，已略去——這類判定一律由"
    "本站的試算問卷逐題確認你的條件後，以確定性規則計算，不由問答推估。）"
)
NOTHING_NOTE = (
    "這個問題需要就你的個別條件做金額與資格判定，問答不做這類推估。"
    "請使用本站的試算問卷，它會逐題確認你的條件後以確定性規則計算，"
    "並列出完整計算式與法規出處。"
)


def _split_at(buf: str) -> int | None:
    """回傳可切出一句的位置（含該標點）；找不到回 None。"""
    for i, ch in enumerate(buf):
        if ch in _SENTENCE_END:
            return i
    return None


def stream_grounded(stream, sources: list[str]):
    """逐句過濾串流輸出：含「無出處金額」的句子不送給使用者。

    這是把數字接地從「監控」升級成「強制」的關鍵——LLM 可以**引述**法規裡的
    金額（附表四寫「二千四百元」，答案寫「2,400 元」算有據），但不能**產生**
    新的數字。算術結果在定義上不會出現在法規原文裡（2,400 × 1.2 = 2,880，
    而 2,880 不在任何條文中），所以「模型自己算了」是機械可偵測的。

    逐句而非逐段：中文句子短，緩衝一句對體感影響小，但足以在送出前判斷。
    句子被丟棄時不做改寫（改寫等於再讓 LLM 產生內容），只在結尾附上說明。

    上游串流的例外在此吞掉並記錄，而不是往外傳：否則尾段 flush 與結尾說明
    都不會執行，使用者會拿到一個「看起來完整、實際被刪過內容」的答案
    ——那正是這層防護要避免的靜默失真。

    強度取決於 sources 的範圍：RAG 路徑只給檢索命中的幾條，判別很銳利；
    fullcontext 路徑的依據是整包語料，幾乎任何看似合理的金額都能在某處找到
    （例如 3,600 元是新北市偏遠區第一級的金額），此時只擋得住純算術結果。
    這個不對稱是 fullcontext 模式的固有限制，不是實作缺陷。
    """
    haystack = source_values(sources)
    buf = ""
    suppressed = 0
    emitted = 0

    def _problems(text: str) -> list[str]:
        """一段文字不該送出的理由：無出處的金額，或個案化的規則判定。"""
        return _ungrounded_against(text, haystack) + case_specific_claims(text)

    def check(text: str) -> str | None:
        nonlocal suppressed
        if not _problems(text):
            return text
        # 整句有問題就逐子句retry：只丟掉真正含壞數字的那一段，
        # 而不是讓同句裡正確的法規引述一起消失。
        clauses = _CLAUSE_SPLIT.split(text)
        kept = []
        for clause in clauses:
            bad = _problems(clause)
            if bad:
                suppressed += 1
                logger.warning("略去子句（%s）：%s", "、".join(bad), clause.strip()[:60])
            else:
                kept.append(clause)
        return "".join(kept) or None

    try:
        for delta in stream:
            buf += delta
            while (idx := _split_at(buf)) is not None:
                sentence, buf = buf[: idx + 1], buf[idx + 1 :]
                kept = check(sentence)
                if kept:
                    emitted += 1
                    yield kept
    except Exception as exc:  # noqa: BLE001 — 上游中斷仍要送出尾段與說明
        logger.warning("串流生成中斷：%s", exc)
    if buf.strip():
        kept = check(buf)
        if kept:
            emitted += 1
            yield kept
    if suppressed:
        yield SUPPRESSED_NOTE if emitted else NOTHING_NOTE
