"""答案中的引用標記 → 來源句段。

生成時每個來源以「[n.k] 句段」逐行列出，模型在句尾寫 [n.k] 指出依據。這裡把標記
解析回來源與句段，產生前端要的 Citation（附被引用句段的位置），並把答案改寫成
統一格式：
- 依首次出現順序把來源重編為 1..m（全語料模式的原始編號可達三位數）
- 同一來源的多個句段合寫成 [m.k1,k2]（緊鄰的標記也合併）；只寫來源沒寫句段的標記保留為 [m]
- 不存在的來源編號、超出範圍的句段編號刪除

句段內容一律由系統依編號取回，模型不必照抄原文（照抄常抄錯、加省略號，
或只抄開頭那句），這是本模組相對「模型抄引句再逐字驗證」做法的差別。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.chat.models import Chunk
from app.chat.segments import split_segments
from app.schemas.chat_io import Citation, CitedSegment

# 方括號內容先整段取出再逐項解析：[3.2]、[來源 3]、【3.2】、[3.2, 3.4]、[3.2][4.1]、[3.2-4]
_BRACKET = re.compile(r"[\[【]([^\[\]【】\n]{1,40})[\]】]")
_ITEM = re.compile(
    r"^(?:來源\s*)?(?P<n>\d{1,3})"
    r"(?:\s*[.．]\s*(?P<k>\d{1,3})(?:\s*[-~～至]\s*(?:(?P<n2>\d{1,3})\s*[.．]\s*)?(?P<k2>\d{1,3}))?)?$"
)
_SEPARATOR = re.compile(r"\s*[,，、;；]\s*")
# 緊鄰的改寫後標記（[1.2][1.3][2.1]）：同一來源合成一個，畫面上才不會出現一串相同的 chip
_ADJACENT_MARKS = re.compile(r"\[\d+(?:\.\d+(?:,\d+)*)?\](?:[ \t]*\[\d+(?:\.\d+(?:,\d+)*)?\])+")
_ONE_MARK = re.compile(r"\[(\d+)(?:\.(\d+(?:,\d+)*))?\]")


def _merge_adjacent(match: re.Match) -> str:
    merged: dict[int, list[int]] = {}
    for m in _ONE_MARK.finditer(match.group(0)):
        ks = merged.setdefault(int(m.group(1)), [])
        for k in (m.group(2) or "").split(","):
            if k and int(k) not in ks:
                ks.append(int(k))
    return "".join(
        f"[{n}.{','.join(str(k) for k in sorted(ks))}]" if ks else f"[{n}]"
        for n, ks in merged.items()
    )


# 模型自己加的來源清單行（「資料來源：[1.2][3.1]」）：標記撤掉後只剩標籤，整行刪除
# （頁面本來就會列出來源）。後面接著條列的標籤（「參考來源：」＋清單）是正文，不刪
_SOURCE_LABEL = re.compile(r"^[ \t]*(?:[-•*][ \t]*)?(?:\*\*)?(?:資料|參考|引用)?來源(?:\*\*)?[：:][ \t]*(?:\*\*)?[ \t]*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-•*]|\d+[.、])\s")


def _drop_empty_source_lines(text: str) -> str:
    lines = text.split("\n")
    kept = []
    for i, line in enumerate(lines):
        if _SOURCE_LABEL.match(line):
            following = next((ln for ln in lines[i + 1:] if ln.strip()), "")
            if not _LIST_ITEM.match(following):
                continue
        kept.append(line)
    return "\n".join(kept)
_MAX_RANGE = 12  # 範圍寫法（3.2-3.9）最多展開幾個句段，防止「3.1-3.999」這種失控輸出

Item = tuple[int, int | None]  # (來源編號, 句段編號；None＝只指來源)


@dataclass
class Mark:
    start: int  # 標記在答案中的位置（含方括號）
    end: int
    items: list[Item] = field(default_factory=list)


def segments_of(chunk: Chunk) -> list[tuple[int, int]]:
    """chunk 的句段位置；舊索引的 payload 沒有 segments 欄位時當場切。"""
    return chunk.segments or split_segments(chunk.text)


def _parse_items(body: str) -> list[Item] | None:
    items: list[Item] = []
    for token in _SEPARATOR.split(body.strip()):
        m = _ITEM.match(token.strip())
        if not m:
            return None  # 不是引用標記（例如「[規則查詢結果]」），整段不動
        n = int(m["n"])
        if m["k"] is None:
            items.append((n, None))
            continue
        k = int(m["k"])
        if m["k2"] is not None and (m["n2"] is None or int(m["n2"]) == n):
            k2 = int(m["k2"])
            if k <= k2 < k + _MAX_RANGE:
                items.extend((n, i) for i in range(k, k2 + 1))
                continue
        items.append((n, k))
    return items


def parse_marks(answer: str) -> list[Mark]:
    """找出答案中所有引用標記，依出現順序回傳。"""
    marks = []
    for m in _BRACKET.finditer(answer):
        items = _parse_items(m.group(1))
        if items:
            marks.append(Mark(m.start(), m.end(), items))
    return marks


def build(
    answer: str, marks: list[Mark], sources: dict[int, Chunk]
) -> tuple[str, list[Citation]]:
    """依標記改寫答案、組出只含實際引用來源的 Citation。

    sources：生成時的來源編號 → chunk。回傳（改寫後的答案, citations），
    citations 的 n 為重編後的顯示編號，segments 為該來源被引用過的所有句段。
    """
    display: dict[int, int] = {}  # 原始來源編號 → 顯示編號
    cited: dict[int, set[int]] = {}  # 原始來源編號 → 被引用的句段
    pieces: list[str] = []
    cursor = 0
    for mark in marks:
        groups: dict[int, list[int]] = {}
        for n, k in mark.items:
            chunk = sources.get(n)
            if chunk is None:
                continue
            ks = groups.setdefault(n, [])
            if k is not None and 1 <= k <= len(segments_of(chunk)) and k not in ks:
                ks.append(k)
        text = answer[cursor:mark.start]
        if not groups:
            text = text.rstrip(" ")  # 刪掉無效標記時一併去掉它前面的空白
        pieces.append(text)
        for n, ks in groups.items():
            display.setdefault(n, len(display) + 1)
            cited.setdefault(n, set()).update(ks)
            suffix = "." + ",".join(str(k) for k in sorted(ks)) if ks else ""
            pieces.append(f"[{display[n]}{suffix}]")
        cursor = mark.end
    pieces.append(answer[cursor:])
    rewritten = _drop_empty_source_lines("".join(pieces))
    rewritten = _ADJACENT_MARKS.sub(_merge_adjacent, rewritten)  # [1.2][1.3] → [1.2,3]

    citations = []
    for n, shown in sorted(display.items(), key=lambda pair: pair[1]):
        chunk = sources[n]
        spans = segments_of(chunk)
        citations.append(
            Citation(
                n=shown, law_name=chunk.law_name, ref=chunk.ref, url=chunk.source_url,
                revised=chunk.revised, text=chunk.text,
                segments=[
                    CitedSegment(k=k, start=spans[k - 1][0], end=spans[k - 1][1])
                    for k in sorted(cited[n])
                ],
            )
        )
    return rewritten, citations
