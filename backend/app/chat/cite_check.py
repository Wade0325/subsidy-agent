"""生成後核對引用：每句答案的標記，是否真的指到支持這句話的句段。

模型寫出的 [n.k] 仍可能指錯：同一條標到開頭句而非講到內容的那一款、標到隔壁來源，
或把沒有依據的推論也掛上編號。CiteFix 的實測指出，答案中無法查證的內容約八成
不是模型亂編，而是「引錯來源」，生成後重新對應即可修正
（https://arxiv.org/html/2504.15629v2）。這裡用純程式判斷，不再呼叫 LLM：

- 數字：句中的數字（中文數字先轉成阿拉伯數字）要出現在句段裡——法規問答最可靠的訊號
- 字詞：句子與句段共有的雙字（兩個相鄰字），以語料中的罕見程度（IDF）加權，
  「租金補貼」這類到處都有的詞幾乎不加分

依分數處理每個標記：
- 夠吻合：保留
- 不吻合，但同一來源或其他來源有吻合的句段：改指過去
- 只寫來源沒寫句段（[n]）：補上該來源中最吻合的句段
- 怎麼找都不吻合：撤掉這個標記（寧可少標，也不要把使用者帶到無關的條文）
- 句子本身沒有內容（模型自己加的「資料來源：」清單行）：撤掉
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from app.chat.citations import Item, Mark, segments_of
from app.chat.models import Chunk
from app.chat.verify import normalize_numbers

logger = logging.getLogger("rent.cite_check")

_FULLWIDTH = str.maketrans("０１２３４５６７８９，．％", "0123456789,.%")
_MARKDOWN = re.compile(r"[*#>|`]|^\s*[-•]\s*", re.M)
_BRACKET = re.compile(r"[\[【][^\[\]【】\n]{1,40}[\]】]")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD = re.compile(r"\w")  # 中文字、英數字；標點與空白不算
_CLAIM_BREAK = "。！？\n"

# 門檻依評測集的 LLM 判讀校準：判為「不支持」的標記分數中位數 0.02、四分之三在 0.07
# 以下；判為「支持」的中位數 0.73。分數範圍 0～1
KEEP = 0.20  # 至少這麼高就保留
REPOINT = 0.45  # 改指的新句段至少要這麼高，且比原句段高出 MARGIN
MARGIN = 0.15
DROP = 0.10  # 低於這個、又找不到可改指的句段才撤掉；介於 DROP 與 KEEP 之間的不確定，保留
MIN_CLAIM_WORDS = 4  # 句子少於這麼多字（「資料來源：」）視為沒有內容

# 單一中文數字接在單位前也轉成阿拉伯數字（「前六個月」→「前6個月」），只用於比對。
# verify.normalize_numbers 刻意不轉單字（避免「數千元」被當成 1000 元），這裡只是
# 算相似度，轉錯頂多少一點分數，不會讓無出處的金額過關
_CN_SINGLE = {"一": "1", "二": "2", "兩": "2", "三": "3", "四": "4", "五": "5",
              "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}
_CN_BEFORE_UNIT = re.compile(r"(?<![一二兩三四五六七八九十百千萬])([一二兩三四五六七八九十])(?=個月|個|歲|日|天|年|人|級|類|區|組|倍|元|小時|週|次|成|%)")


def normalize(text: str) -> str:
    """比對用文字：全形轉半形、中文數字轉阿拉伯數字、去千分位、去 markdown 與方括號標註。"""
    text = normalize_numbers(text.translate(_FULLWIDTH))
    text = _CN_BEFORE_UNIT.sub(lambda m: _CN_SINGLE[m.group(1)], text)
    text = _BRACKET.sub(" ", text)
    text = _MARKDOWN.sub(" ", text)
    return _THOUSANDS.sub("", text)


def _bigrams(text: str) -> set[str]:
    chars = _WORD.findall(text)
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def _numbers(text: str) -> set[float]:
    return {float(x) for x in _NUMBER.findall(text)}


@dataclass(frozen=True)
class _Features:
    bigrams: frozenset[str]
    numbers: frozenset[float]


def _features(text: str) -> _Features:
    norm = normalize(text)
    return _Features(frozenset(_bigrams(norm)), frozenset(_numbers(norm)))


class Scorer:
    """一批候選句段的評分器：IDF 以這批句段計算（同一次問答共用）。"""

    def __init__(self, sources: dict[int, Chunk]) -> None:
        self.sources = sources
        self.segments: dict[Item, _Features] = {}
        self.texts: dict[Item, str] = {}  # 正規化後的句段文字：不同來源的同一句話視為重複
        for n, chunk in sources.items():
            for k, (a, b) in enumerate(segments_of(chunk), start=1):
                self.segments[(n, k)] = _segment_features(chunk.text[a:b])
                self.texts[(n, k)] = _compact(chunk.text[a:b])
        df: Counter[str] = Counter()
        for f in self.segments.values():
            df.update(f.bigrams)
        total = max(len(self.segments), 1)
        self.idf = {b: math.log((total + 1) / (c + 0.5)) for b, c in df.items()}
        self._default_idf = math.log((total + 1) / 0.5)

    def _covered(self, whole: _Features, part: _Features) -> float:
        """whole 的內容有多少出現在 part 裡（字詞以 IDF 加權，數字另算一半）。"""
        if not whole.bigrams:
            return 0.0
        weight = lambda b: self.idf.get(b, self._default_idf)  # noqa: E731
        total = sum(weight(b) for b in whole.bigrams)
        lexical = sum(weight(b) for b in whole.bigrams & part.bigrams) / total
        if not whole.numbers:
            return lexical
        numeric = len(whole.numbers & part.numbers) / len(whole.numbers)
        return 0.5 * lexical + 0.5 * numeric

    def score(self, claim: _Features, item: Item) -> float:
        """這個句段支撐這段話的程度：這段話的內容有多少出現在句段裡。"""
        seg = self.segments.get(item)
        return 0.0 if seg is None else self._covered(claim, seg)

    def share(self, claim: _Features, item: Item) -> float:
        """一段話由好幾個句段共同支撐時，每個句段只涵蓋一部分，改問句段的內容有多少
        出現在這段話裡（兩個方向取高者）。"""
        seg = self.segments.get(item)
        return 0.0 if seg is None else max(self._covered(claim, seg), self._covered(seg, claim))

    def head_in(self, claim_text: str, item: Item) -> bool:
        """句段的開頭片語（去掉款目編號，到第一個標點為止）是否原樣出現在這段話裡。

        「1.已成年（無完全行為能力者，得由法定代理人代為申請）。」對「並已成年」：
        整句只有三個字重疊，兩個方向的比例都很低，但開頭「已成年」正是這句的重點。"""
        head = _head(self.texts.get(item, ""))
        return len(head) >= 3 and head in claim_text

    def best(self, claim: _Features, items) -> tuple[Item | None, float]:
        best_item, best_score = None, 0.0
        for item in items:
            s = self.score(claim, item)
            if s > best_score:
                best_item, best_score = item, s
        return best_item, best_score

    def items_of(self, n: int) -> list[Item]:
        return [(n, k) for k in range(1, len(segments_of(self.sources[n])) + 1)]


@lru_cache(maxsize=16384)
def _segment_features(text: str) -> _Features:
    return _features(text)


_LIST_PREFIX = re.compile(
    r"^(?:第\d+(?:-\d+)?條(?:之\d+)?|[（(]?[一二三四五六七八九十百]+[）)、]|[（(]?\d{1,2}[）).、．]|【[^】]*】)+"
)
_HEAD_END = re.compile(r"[，。；：、（(]")


def _compact(text: str) -> str:
    """正規化並去掉所有空白，供比對開頭片語與判斷兩句是否相同。"""
    return re.sub(r"\s", "", normalize(text))


def _head(compact: str) -> str:
    """去掉款目編號（（一）、1.、第 N 條）後，到第一個標點為止的片語。"""
    body = _LIST_PREFIX.sub("", compact)
    cut = _HEAD_END.search(body)
    return body[: cut.start()] if cut else body


def _groups(answer: str, marks: list[Mark]) -> list[tuple[str, list[int]]]:
    """把標記分組：緊鄰的標記（[1.2][1.3]，中間只有空白）共同支撐同一段話。
    回傳 [(那段話, [標記索引])]；那段話從前一個句界（或前一組標記）到這組第一個標記，
    標記單獨成一行時則是前面整段（例如整張表格）。"""
    groups: list[tuple[str, list[int]]] = []
    prev_end = 0
    for i, mark in enumerate(marks):
        if groups and not answer[marks[i - 1].end:mark.start].strip():
            groups[-1][1].append(i)
        else:
            start = max(answer.rfind(ch, 0, mark.start) for ch in _CLAIM_BREAK) + 1
            text = answer[max(start, prev_end):mark.start]
            if not text.strip():
                # 標記單獨成行：模型常把整張表格的依據寫在表格下一行，
                # 這時它支撐的是前面整段（到上一個空行為止）
                before = answer[prev_end:mark.start].rstrip()
                text = before[before.rfind("\n\n") + 1:]
            groups.append((text, [i]))
        prev_end = mark.end
    return groups


FILL = 0.50  # 模型完全沒標時，句子與句段分數至少這麼高才補標
_SENTENCE = re.compile(r"[^。！？\n]+[。！？]?")


def fill_missing(answer: str, sources: dict[int, Chunk], scorer: Scorer | None = None) -> list[Mark]:
    """模型整段都沒寫標記時，替有明確依據的句子補上標記（插在句末標點前）。

    只在「完全沒標」時做，做法同 RAGFlow 的備援：模型有標的答案不另外加，
    避免把泛泛的句子也掛上編號。"""
    scorer = scorer or Scorer(sources)
    candidates = [item for n in sources for item in scorer.items_of(n)]
    marks: list[Mark] = []
    for m in _SENTENCE.finditer(answer):
        text = m.group(0)
        if len(_WORD.findall(normalize(text))) < 8:
            continue
        best, s = scorer.best(_features(text), candidates)
        if best and s >= FILL:
            at = m.end() - 1 if text[-1] in "。！？" else m.end()
            marks.append(Mark(at, at, [best]))
    if marks:
        logger.info("答案沒有引用標記，依句段吻合度補上 %d 個", len(marks))
    return marks


def _rate(scorer: Scorer, item: Item, claim: _Features, claim_compact: str, grouped: bool) -> float:
    # 一段話掛好幾個句段時，每個句段只涵蓋其中一部分：改看句段的內容有多少
    # 出現在這段話裡（share）；開頭片語原樣出現在話裡也算有貢獻
    s = scorer.share(claim, item) if grouped else scorer.score(claim, item)
    return max(s, KEEP) if scorer.head_in(claim_compact, item) else s


def _remaining(scorer: Scorer, claim: _Features, used: set[Item]) -> _Features:
    """這段話還沒被已保留句段涵蓋的部分（改指時新句段要補的是這些）。"""
    done = [scorer.segments[item] for item in used if item in scorer.segments]
    return _Features(
        claim.bigrams - frozenset().union(*(f.bigrams for f in done)),
        claim.numbers - frozenset().union(*(f.numbers for f in done)),
    )


def check_marks(
    answer: str, marks: list[Mark], sources: dict[int, Chunk], scorer: Scorer | None = None
) -> list[Mark]:
    """逐一核對標記，回傳修正後的標記（位置不變，items 可能被改指、補句段或清空）。
    答案完全沒有標記時改為補標（fill_missing）。"""
    if not sources or os.environ.get("RENT_CITE_CHECK", "1") == "0":
        return marks  # RENT_CITE_CHECK=0 關閉核對（評測比較用，也可當緊急開關）
    scorer = scorer or Scorer(sources)
    if not marks:
        return fill_missing(answer, sources, scorer)
    cited_sources = {n for m in marks for n, _ in m.items if n in sources}
    stats: Counter[str] = Counter()
    result = [Mark(m.start, m.end, []) for m in marks]
    for claim_text, idxs in _groups(answer, marks):
        if len(_WORD.findall(normalize(claim_text))) < MIN_CLAIM_WORDS:
            stats["無內容"] += sum(len(marks[i].items) for i in idxs)
            continue
        claim = _features(claim_text)
        claim_compact = _compact(claim_text)
        entries = [(i, item) for i in idxs for item in marks[i].items if item[0] in sources]
        grouped = len(entries) > 1

        scores = {
            e: _rate(scorer, e[1], claim, claim_compact, grouped) for e in entries if e[1][1] is not None
        }
        # 組內各句段只要有貢獻（≥ DROP）就保留；單一標記要夠吻合（≥ KEEP）才直接保留
        bar = DROP if grouped else KEEP
        used = {item for (_, item), s in scores.items() if s >= bar}
        covered_texts = {scorer.texts[item] for item in used}

        for i, (n, k) in entries:
            if k is None:  # 只寫來源：補上該來源中最吻合、且這段話還沒標過的句段
                best, s = scorer.best(claim, [it for it in scorer.items_of(n) if it not in used])
                if best and s >= KEEP:
                    used.add(best)
                    covered_texts.add(scorer.texts[best])
                    result[i].items.append(best)
                    stats["補句段"] += 1
                else:
                    result[i].items.append((n, None))
                    stats["只標來源"] += 1
                continue
            current = scores[(i, (n, k))]
            if current >= bar:
                result[i].items.append((n, k))
                stats["保留"] += 1
                continue
            # 改指：先找同一來源的其他句段，再找答案已引用的其他來源，最後才找全部候選。
            # 新句段要補上這段話還沒被涵蓋的部分，且不能與已保留的句段同一句話
            # （住宅法第 15、23 條都有「每屋每月…一萬五千元」，曾被改成重複的兩個標記）
            target = _remaining(scorer, claim, used) if grouped else claim
            pools = [
                scorer.items_of(n),
                [it for m in sorted(cited_sources - {n}) for it in scorer.items_of(m)],
                [it for m in sorted(set(sources) - cited_sources) for it in scorer.items_of(m)],
            ]
            moved = None
            if len(target.bigrams) >= 3 or target.numbers:
                for pool in pools:
                    candidates = [it for it in pool
                                  if it not in used and scorer.texts[it] not in covered_texts]
                    best, s = scorer.best(target, candidates)
                    if best and s >= REPOINT and s >= current + MARGIN:
                        moved = best
                        break
            if moved:
                used.add(moved)
                covered_texts.add(scorer.texts[moved])
                result[i].items.append(moved)
                stats["改指"] += 1
            elif not grouped and current >= DROP:
                result[i].items.append((n, k))  # 不確定：保留
                stats["保留（分數偏低）"] += 1
            else:
                stats["撤掉"] += 1
    for mark in result:
        mark.items = list(dict.fromkeys(mark.items))
    if stats:
        logger.info("引用核對：%s", "、".join(f"{k} {v}" for k, v in stats.items()))
    return result
