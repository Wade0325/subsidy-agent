"""生成端的輸出驗證：答案裡的金額不得是模型自己算出來的，也不得對個案下判定。

判別的核心是「引述 vs 產生」：模型可以照抄法規裡的金額，但算術結果在定義上不會
出現在條文中（2,400 × 1.2 = 2,880，而 2,880 不在任何條文裡），因此「模型自己算了」
是機械可偵測的。語料寫中文數字（「六萬一千一百三十七元」），模型答案寫阿拉伯數字
（「61,137元」），故比對前先做數字正規化。

兩種用法：
- `stream_grounded`：串流時逐句攔截，有問題的句子不送給使用者（硬性）
- `log_ungrounded`：事後檢查並記錄，供監控與 done 事件回報
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app import logs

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

    相鄰兩個數字字元（「一二三」「三五萬」）不是合法的中文數字寫法，多半是「數千」
    「上百」這類概數或列舉，遇到就回 None 不轉換：把「數千元」正規化成「1000元」
    會讓模型捏造的「每月可領 1,000 元」被判定為有出處，這種漂白比漏判危險得多。
    """
    total = 0
    current: int | None = None
    for ch in text:
        if ch in "零〇":
            # 零是佔位用字不是數字：「五萬零七百」＝50,700 是合法寫法（附表一的
            # 所得基準就這樣寫），不能當成相鄰數字
            continue
        if ch in _CN_DIGIT:
            if current is not None:
                return None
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
        # 兩種情形都回 None，寧可漏判也不要產生錯誤數值。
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
    """不用 %g：它對 ≥1e6 會輸出科學記號（1e+06），下游金額正則會從中擷到「06元」。"""
    return format(value, "f").rstrip("0").rstrip(".")


# 兩種情形要轉：兩字以上的中文數字串（六萬一千…），以及緊接金額/倍數單位的單一
# 數字（「一倍」「三元」）。單字規則刻意只收數字（一～九）不收位數單位（十百千
# 萬億）：「數千元」被轉成「1000元」會讓模型捏造的金額被判定為有出處，代價是
# 「十元」不轉換可能誤報——噪音遠比漂白安全。
_CN_DIGIT_CHARS = "".join(_CN_DIGIT)
_CN_RUN = re.compile(f"[{_CN_CHARS}]{{2,}}|[{_CN_DIGIT_CHARS}](?=[元倍])")


def normalize_numbers(text: str) -> str:
    """把文字中的中文數字統一轉成阿拉伯數字，供出處比對。"""
    def repl(m: re.Match) -> str:
        value = cn_to_number(m.group(0))
        return m.group(0) if value is None else _plain(value)

    return _CN_RUN.sub(repl, text)


# 數字後面接的「非金額」單位：條號、日期、人數等，錯了不直接造成金錢損失，
# 且誤判率高，一律不驗。
_NON_AMOUNT_SUFFIX = "年月日時分秒條項款目點級人歲次件位個名週天倍%％度回種類"
_NUM = r"\d[\d,]*(?:\.\d+)?"
_SCALE = {"萬": 10**4, "億": 10**8}

# 帶單位的金額／倍數。萬、億要納入，否則「3 萬元」完全不會被檢查。
_EXPLICIT = re.compile(rf"({_NUM})\s*([萬億])?\s*(元|倍|塊)")
# 沒接單位的數字只收「像金額的」——有千分位逗號或 ≥1000，且後面不是年月日條號
# 那類單位。這是為了擋住區間與列舉寫法：「2,880 至 3,000 元」裡的 2,880 沒接單位。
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

    依據裡出現的數字，其常見換算（乘除、四捨五入）不追——只比對字面值，寧可漏報
    也不要誤報，否則警告會被雜訊淹沒而失去價值。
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
        logger.warning("答案有 %d 個數字找不到出處", len(bad))
        logger.debug("找不到出處的數字：%s", "、".join(bad))
    return bad


# 個案化判定：把規則套到「這個使用者」身上得出結論。這也是「算」的一部分，只是算
# 出來的是分類而非金額——而它能通過數字出處核對，因為引述的數字確實在條文裡。
# 視窗刻意放寬到整句：判定動詞與被判定的名詞之間可以隔很遠（「您符合單身青年
# （1.2倍加碼）及板橋區第二級上限（4,000元）資格。」）。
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
# 卻含有「您可領」。注意這指的是「拒絕做判定」，不是「判定為否定」——
# 「您不符合資格」仍然是個案判定，照樣攔下。
_REFUSAL = re.compile(
    r"(無法|不能|無從|不予|不會|沒辦法|不由|須|需|請|建議)[^。！？\n]{0,10}"
    r"(判定|判斷|告知|計算|推估|確定|提供|回答|問卷|試算|審查)"
)

# 條件的開頭與結尾。「主要是」「六萬一千」「若干」「十小時」裡的不是
_IF = r"(?:如果|假如|假設|(?<![主需須定不])要是|若(?!干)|(?<![一二三四五六七八九十百千\d])萬一|一旦|只要|除非)"
_WHEN = r"(?:的話|(?<!小)時候?)"
# 結論的開頭。「就業」「就近」「規則」「立即」「即時」「方便」「不便」裡的不是
_THEN = (
    r"(?:就(?![業學醫讀職診任近養地])|(?<![規細原準守])則|(?<![立隨])即(?![使將時])"
    r"|(?<![方順不])便(?![利民])|那麼)"
)
_SPAN = rf"(?:(?!{_THEN}).)*"  # 還沒講到結論的一段
# 「如果你不符合資格」講的是條件，沒有替他認定：判定的動詞要緊接在「如果」或「如果你」後面。
# 「如果」和「你」之間只能是「（爭議結果）確定」這種話，「若無弱勢身分您屬於第三級」的「您」已經是結論的主詞。
_IF_BEFORE = re.compile(
    rf"{_IF}(?:(?:(?:(?!{_THEN}|{_WHEN}).)*(?:確定|認定|認為|發現))?[你您妳])?"
    r"(?:目前|現在|之後|後來|還|仍|也|又|都|並|已經?|確定|剛好|不)*$"
)
_IF_AFTER = re.compile(rf"^{_SPAN}{_WHEN}$")
_NEW_CLAIM = re.compile(rf"[，；：:。！？\n]|{_THEN}")  # 動詞和級別之間換了一句話，後面那個才是結論
# 找判定在哪個子句用的，不用來切：半形逗號與冒號也算。切的時候用 _CLAUSE_SPLIT
_CLAUSE_MARK = re.compile(r"[，；、：:。！？\n]|,(?!\d)")


def _inside_condition(text: str, m: re.Match[str]) -> bool:
    """命中的判定是不是寫在條件裡（如果你…、你…的話、你…時），而不是替他認定。"""
    verb = m.start(min(2, m.re.groups))  # 判定的動詞是第 2 組；沒有主詞的「屬於第二級」是第 1 組
    if _NEW_CLAIM.search(text[verb : m.end()]):
        return False
    start = max((mark.end() for mark in _CLAUSE_MARK.finditer(text, 0, verb)), default=0)
    stop = mark.start() if (mark := _CLAUSE_MARK.search(text, m.end())) else len(text)
    return bool(_IF_BEFORE.search(text[start:verb]) or _IF_AFTER.search(text[m.end() : stop]))


def case_specific_claims(text: str) -> list[str]:
    """回傳文字中「把規則套到使用者身上」的判定語句；純規則說明、拒絕判定與條件不算。"""
    if _RULE_STATEMENT.search(text) and not any(
        p.search(text) for p in _CASE_SPECIFIC[:1] + _CASE_SPECIFIC[2:]
    ):
        return []
    found = []
    for pattern in _CASE_SPECIFIC:
        found += [
            m.group(0) for m in pattern.finditer(text)
            # 命中位置之前若出現「無法判定…」這類拒絕語氣，視為免責句而非判定
            if not _REFUSAL.search(text[: m.end()]) and not _inside_condition(text, m)
        ]
    return found


_SENTENCE_END = "。！？\n"
# 子句切點：整句被判定有問題時退而逐子句檢查，讓正確的法規引述不會被同句裡的
# 一個壞數字一起帶走（模型也常整段只用逗號、完全不下句號）。不切半形逗號，金額裡有。
_CLAUSE_SPLIT = re.compile(r"(?<=[，；、])")
_CONDITION_CLAUSE = re.compile(rf"{_IF}{_SPAN}$|{_WHEN}[，、]$")
# 接著同一串條件：「如果你單身，且沒有自有住宅」，或沒有寫「且」的「如果你單身，年收入低於…，可以申請」
_AND = re.compile(r"^\s*(?:且|並|而且|或|以及|同時)")
_LIMIT = re.compile(r"低於|高於|少於|多於|小於|大於|超過|未滿|未達|不到|不滿|不足|以[上下內]")
_GOVERNS_BEFORE = re.compile(r"只要|除非")  # 寫在中間時也管前面：「都可以申請，只要年收入低於…，不限年齡」
_OWN_RESULT = re.compile(r"(?:為|是|可以?領|能領|可獲得?|補助|補貼)\s*\d")  # 「若加碼 1.2 倍為 2,880 元」自己有結論
_NEEDS_REST = re.compile(r"後[，、]$")  # 「提出申請後，」要有下文
_ASKS = re.compile(  # 只是在問，或在說看什麼決定，後面的說明不靠它
    r"是否|能否|可否|能不能|可不可|是不是|有沒有|符不符合|多少|幾|哪|要看(?![護診醫病])|而定|取決"
)


def _condition_runs(clauses: list[str]) -> list[range]:
    """哪幾個子句連起來是同一串條件。"""
    runs, n = [], 0
    while n < len(clauses):
        first = n
        if _CONDITION_CLAUSE.search(clauses[n].strip()):
            while n + 1 < len(clauses) and (
                clauses[n].endswith("、")
                or _AND.search(clauses[n + 1])
                or (n + 2 < len(clauses) and _LIMIT.search(clauses[n + 1]))  # 最後一個子句是結論
            ):
                n += 1
            runs.append(range(first, n + 1))
        n += 1
    return runs


def _ruled_by(clauses: list[str], run: range) -> list[int]:
    """這一串條件管的是哪幾個子句。通常是後面的；寫在最後，或是「只要、除非」時，前面的也是。"""
    after = range(run.stop, len(clauses))
    if after:
        before = _GOVERNS_BEFORE.search(clauses[run.start]) and not re.match(_THEN, clauses[run.stop].strip())
    else:
        before = not _OWN_RESULT.search(clauses[run.stop - 1])
    return [*(range(run.start) if before else ()), *after]


def _dropped(clauses: list[str], bad: list[bool]) -> list[bool]:
    """每個子句要不要拿掉。條件和它的結論要一起留、一起拿掉：「要是你不符合條件，錢要還回去」
    只留後半句，就變成不管符不符合都要還。"""
    gone, runs = list(bad), _condition_runs(clauses)
    for run in runs:
        if any(bad[n] for n in run):
            for n in [*run, *_ruled_by(clauses, run)]:
                gone[n] = True
    for n, clause in enumerate(clauses):
        if case_specific_claims(clause) and not _ASKS.search(clause):  # 後面的話是從這個判定推出來的
            gone[n:] = [True] * (len(clauses) - n)
            break
    for run in runs:
        # 緊接著的結論拿掉了，條件不能接到更後面不相干的話上。前面還有話時，條件可能是管前面的，留著
        if run.stop < len(clauses) and gone[run.stop] and all(gone[: run.start]):
            gone[run.start :] = [True] * (len(clauses) - run.start)
    for n, clause in enumerate(clauses[:-1]):
        if _NEEDS_REST.search(clause.strip()) and all(gone[:n]) and all(gone[n + 1 :]):
            gone[n] = True
    return gone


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
    """逐句過濾串流輸出：含無出處金額或個案判定的句子不送給使用者。

    逐句而非逐段：中文句子短，緩衝一句對體感影響小，但足以在送出前判斷。句子被
    丟棄時不做改寫（改寫等於再讓 LLM 產生內容），只在結尾附上說明。

    上游串流的例外在此吞掉並記錄，而不是往外傳：否則尾段 flush 與結尾說明都不會
    執行，使用者會拿到一個「看起來完整、實際被刪過內容」的答案。

    強度取決於 sources 的範圍：RAG 路徑只給檢索命中的幾條，判別很銳利；fullcontext
    路徑的依據是整包語料，幾乎任何看似合理的金額都能在某處找到，此時只擋得住純
    算術結果。這個不對稱是 fullcontext 模式的固有限制，不是實作缺陷。
    """
    haystack = source_values(sources)
    buf = ""
    suppressed = 0
    emitted = 0

    def _problems(text: str) -> list[str]:
        return _ungrounded_against(text, haystack) + case_specific_claims(text)

    def check(text: str) -> str | None:
        nonlocal suppressed
        if not _problems(text):
            return text
        kept: list[str] = []
        for part in re.split("(?<=；)", text):  # 分號隔開的是不同的事
            clauses = [clause for clause in _CLAUSE_SPLIT.split(part) if clause]
            found = [_problems(clause) for clause in clauses]
            for clause, problems in zip(clauses, found, strict=True):
                if problems:
                    logger.warning("略去一個子句：有 %d 處數字或個案判定沒有出處", len(problems))
                    logger.debug("略去的子句（%s）：%s", "、".join(problems), clause.strip()[:60])
            bad = [bool(problems) for problems in found]
            gone = _dropped(clauses, bad)
            if more := sum(gone) - sum(bad):
                logger.warning("連帶略去 %d 個子句：只留下它們，意思會變", more)
            suppressed += sum(gone)
            kept += [clause for clause, out in zip(clauses, gone, strict=True) if not out]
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
        logger.warning("串流生成中斷：%s", logs.failure(exc))
    if buf.strip():
        kept = check(buf)
        if kept:
            emitted += 1
            yield kept
    if suppressed:
        yield SUPPRESSED_NOTE if emitted else NOTHING_NOTE
