"""條號、點次與附表號的寫法：切塊用它找每一條的開頭，官方來源的連結用它認出「第 19 條」這種標題行，
檢索用它把問題裡的寫法和語料的寫法對起來。

「第四十三條」和「第43條」是同一條，「第19條之1」和「第19-1條」也是；語料把很短的幾點合成
一段時（「第二點至第四點」），問第三點也要找得到。
"""

from __future__ import annotations

import re

# (條／點／附表, 號, 之幾)：「第19條之1」是 ("條", 19, 1)，「附表四」是 ("附表", 4, 0)
Ref = tuple[str, int, int]

_NUM = r"[\d〇○零一二三四五六七八九十百千]+"

# 只認「整行就是條號」的標題：內文提到「依第 18 條規定」不能被當成條文開頭
# （勞保局彙整檔曾因此整份被切成「第18條·1、第18條·2…」）
ARTICLE_HEAD = re.compile(
    rf"^[ \t　]*第\s*(?P<num>{_NUM})(?:-(?P<dash>\d+))?\s*條"
    rf"(?:\s*之\s*(?P<sub>{_NUM}))?[ \t　]*(?:（[^）\n]*）)?[ \t　]*$",
    re.M,
)
# 句子裡提到的條號、點次與附表號
_REF = re.compile(
    rf"第\s*(?P<num>{_NUM})(?:-(?P<dash>\d+))?\s*(?P<kind>[條點])(?:\s*之\s*(?P<sub>{_NUM}))?"
    rf"|附表\s*(?P<table>{_NUM})(?:\s*之\s*(?P<table_sub>{_NUM}))?"
)
_RANGE = re.compile(r"[條點]至第")

_CN_DIGIT = {"〇": 0, "○": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}


def cn_int(text: str) -> int:
    """條號數字轉整數：「二十三」→ 23，逐位寫的「四二五」→ 425；阿拉伯數字原樣轉換。"""
    if text.isdigit():
        return int(text)
    total, current = 0, 0
    for ch in text:
        if ch in _CN_DIGIT:
            current = current * 10 + _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            total += (current or 1) * _CN_UNIT[ch]
            current = 0
    return total + current


def refs_in(text: str) -> list[Ref]:
    """一段文字裡提到的條號、點次與附表號，依出現的順序。"""
    found: list[Ref] = []
    for m in _REF.finditer(text):
        if m["table"]:
            found.append(("附表", cn_int(m["table"]), cn_int(m["table_sub"] or "0")))
        else:
            found.append((m["kind"], cn_int(m["num"]), cn_int(m["dash"] or m["sub"] or "0")))
    return list(dict.fromkeys(found))


def refs_covered(ref: str) -> set[Ref]:
    """語料的一段（Chunk.ref）涵蓋哪些條號或點次；「第二點至第四點」含中間的第三點。"""
    found = refs_in(ref)
    if len(found) == 2 and _RANGE.search(ref):
        (kind, first, _), (_, last, _) = found
        return {(kind, n, 0) for n in range(first, last + 1)}
    return set(found)
