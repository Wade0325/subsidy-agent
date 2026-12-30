"""句段：把一段條文切成可逐一引用的句子、款目或表格列。

引用精準度取決於能指到多細。以整條為單位時，只能把整條標黃，或請模型照抄一句
原文——實測模型常抄錯、加省略號，或只抄開頭那句「應檢附下列書件：」。切成句段後，
模型只需寫出句段編號，系統依編號取回原文：編號不是對就是錯，沒有「抄得差不多」
的模糊地帶。做法同 Anthropic Citations 先把文件切成句子、讓模型指出引用哪幾句
（https://platform.claude.com/docs/en/build-with-claude/citations）。

切點：
- 行首的條列記號開始新句段：（一）、一、1.、(1)、第 X 條、附表、【類別】、照顧組合代碼…
- 句末標點（。！？）結束一個句段。分號不切：「臺北市：一般…；新婚…」的後半句
  切開後會失去「臺北市」這個主詞
- 同一行接在句子後面的括號註記（「…者。（公告指定時間為115年8月）」）屬於前一句，不切
- 版面折行不切（PDF 轉出的文字常在句子中間斷行）
- 太長的句段（沒有句號的表格殘文）再依分號、換行、逗號細分
"""

from __future__ import annotations

import re
from itertools import pairwise

_LIST_MARK = re.compile(
    r"(?m)^[ \t　]*(?="
    r"（[一二三四五六七八九十百]+）|\([一二三四五六七八九十百]+\)"
    r"|[一二三四五六七八九十百]+、"
    r"|\d{1,2}\s*[.．、](?!\d)"
    r"|[(（]\d{1,2}[)）]"
    r"|第\s*[\d一二三四五六七八九十百千零〇]+\s*[條項款點級]"
    r"|[壹貳參肆伍陸柒捌玖拾]+、"
    r"|附表|附件|備註|◎|【"
    r"|[A-Z]{2}\d{2}[a-z0-9-]*\s"
    r")"
)
_SENTENCE_END = re.compile(r"[。！？][」』）)]*")
_NOTE = re.compile(r"[（(][^（）()\n]*[）)]")

MAX_SEGMENT_CHARS = 160
_MIN_CHARS = 4  # 非空白字數更少的是殘渣（孤立的括號、編號），併入前一句段
_HEADING_CHARS = 16  # 沒有句末標點的短行（「第 15 條」「一、內容：」）是標題，併入下一句段

_CJK = re.compile(r"[　-〿一-鿿＀-￯]")


def _visible(text: str) -> int:
    return len(re.sub(r"\s", "", text))


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _split_long(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """過長句段依分號、換行、逗號依序找切點，湊成不超過上限的幾段。"""
    if end - start <= MAX_SEGMENT_CHARS:
        return [(start, end)]
    for pattern in (r"[；;]", r"\n", r"[，,、]"):
        cuts = [m.end() + start for m in re.finditer(pattern, text[start:end])]
        if not cuts:
            continue
        pieces: list[tuple[int, int]] = []
        head = start
        last = start
        for cut in cuts + [end]:
            if cut - head > MAX_SEGMENT_CHARS and last > head:
                pieces.append((head, last))
                head = last
            last = cut
        pieces.append((head, end))
        out: list[tuple[int, int]] = []
        for a, b in pieces:
            a, b = _trim(text, a, b)
            if b > a:
                out.extend(_split_long(text, a, b) if b - a > MAX_SEGMENT_CHARS * 2 else [(a, b)])
        return out
    return [(start, end)]


def split_segments(text: str) -> list[tuple[int, int]]:
    """回傳各句段在 text 中的 (起, 迄) 位置；句段首尾不含空白，依序且互不重疊。"""
    cuts = {0, len(text)}
    cuts.update(m.start() for m in _LIST_MARK.finditer(text))
    cuts.update(m.end() for m in _SENTENCE_END.finditer(text))
    spans: list[tuple[int, int]] = []
    points = sorted(cuts)
    for a, b in pairwise(points):
        a, b = _trim(text, a, b)
        if b > a:
            spans.extend(_split_long(text, a, b))

    # 標題（無句末標點的短行）併入下一句段：「第 15 條」「一、內容：」單獨成段沒有意義
    merged: list[tuple[int, int]] = []
    carry: int | None = None
    for a, b in spans:
        if (
            carry is None and merged and _NOTE.fullmatch(text, a, b)
            and not _LIST_MARK.match(text[a:b])
            and "\n" not in text[merged[-1][1]:a]
        ):
            merged[-1] = (merged[-1][0], b)
            continue
        if carry is not None:
            a, carry = carry, None
        piece = text[a:b]
        if _visible(piece) < _HEADING_CHARS and not _SENTENCE_END.search(piece[-2:]):
            carry = a
            continue
        merged.append((a, b))
    if carry is not None:  # 結尾的標題沒有下一段可併，併回前一段或自成一段
        if merged:
            merged[-1] = (merged[-1][0], len(text.rstrip()))
        else:
            merged.append(_trim(text, carry, len(text)))

    # 殘渣併入前一句段
    out: list[tuple[int, int]] = []
    for a, b in merged:
        if out and _visible(text[a:b]) < _MIN_CHARS:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def flatten(text: str) -> str:
    """句段原文攤平成一行，給模型讀：接回版面折行，中文字之間不留空白。"""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    out = ""
    for line in lines:
        if out and not (_CJK.match(out[-1]) or _CJK.match(line[0])):
            out += " "
        out += line
    return out


def render_numbered(text: str, spans: list[tuple[int, int]], n: int) -> str:
    """以「[n.k] 句段」逐行列出一段條文，n 為來源編號、k 為句段序號（1 起算）。"""
    return "\n".join(
        f"[{n}.{k}] {flatten(text[a:b])}" for k, (a, b) in enumerate(spans, start=1)
    )
