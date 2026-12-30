"""官方來源的連結：點開就是那一條，不是整部法規的開頭。

- 每一條有自己網頁的網站（全國法規資料庫、勞動部勞動法令查詢系統）：連到那一條的網頁。
- 整份文件放在同一頁的網站（例如內政部主管法規）：網址後面加「跳到這一句」（Text Fragments，
  https://developer.mozilla.org/en-US/docs/Web/URI/Reference/Fragment/Text_fragments），
  瀏覽器會捲到那裡並標色。瀏覽器不支援，或官方改了網頁而找不到這一句時，只是停在頁首。
"""

from __future__ import annotations

import re
from urllib.parse import quote

# (整部法規的網址, 單一條文的網址)；兩個網站的條號都寫成「19」「19-2」
_ARTICLE_PAGES = (
    ("https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=",
     "https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode={law}&flno={no}"),
    ("https://laws.mol.gov.tw/FLAW/FLAWDAT0202.aspx?id=",
     "https://laws.mol.gov.tw/FLAW/FLAWDOC01.aspx?id={law}&flno={no}"),
)

_ARTICLE_LINE = re.compile(r"第[ 　]?[\d一二三四五六七八九十百]+(?:-\d+)?[ 　]?條(?:[ 　]?之[ 　]?[\d一二三四五六七八九十]+)?")
# 行首的編號（「一、」「（一）」「1.」）：有的網站把編號和文字放在不同格，連在一起就找不到
_NUMBERING = re.compile(r"^(?:[一二三四五六七八九十百]+、|[（(][一二三四五六七八九十百\d]+[）)]|\d+[.、])\s*")
_PUNCTUATION = re.compile(r"[，、。；：？！（）()「」『』]")
_BLANK = re.compile(r"[\s_＿□]")  # 契約範本的空格：網頁上是底線或方塊，寫法和語料不同

_MIN_LINE = 5  # 整行（小標題）至少幾個字
_MIN_CLAUSE = 9  # 半句至少幾個字：太短的詞（機關名稱）網頁的選單也會有
_MAX_PHRASE = 50  # 官方網頁一行大約 50 個字就換行，跨行的句子瀏覽器找不到


def open_at(url: str, no: str, body: str, document: str) -> str:
    """官方網址 → 打開就看到這一段的網址。

    no 是官方網站寫法的條號或點次（「19-2」），沒有編號的段落是空字串。
    body 是這一段的文字、document 是整份文件的文字，用來找一句只出現一次的話。
    已經指到某一處的網址（有「#」）原樣傳回。
    """
    if "#" in url:
        return url
    for whole, single in _ARTICLE_PAGES:
        if no and url.startswith(whole):
            return single.format(law=url.removeprefix(whole), no=no)
    phrase = _unique_phrase(body, document)
    return jump_to(url, phrase) if phrase else url


def jump_to(url: str, phrase: str) -> str:
    """網址加上「跳到這一句」。「-」在這個語法裡另有意思（前後文），要自己編碼。"""
    return f"{url}#:~:text={quote(phrase, safe='').replace('-', '%2D')}"


def _unique_phrase(body: str, document: str) -> str | None:
    """這一段最前面、整份文件只出現一次的一句。

    從行首取到標點為止：瀏覽器只認得完整的字詞，停在詞的中間會找不到；從行首取才不會跨到
    官方網頁換行的地方。
    """
    for line in body.split("\n"):
        line = line.strip()
        if _ARTICLE_LINE.fullmatch(line):
            candidates = [line]
        else:
            text = _NUMBERING.sub("", line)
            clauses = [text[:m.start()] for m in _PUNCTUATION.finditer(text) if m.start() >= _MIN_CLAUSE]
            whole = [t for t in (text, line) if len(t) >= _MIN_LINE]
            candidates = [c for c in clauses + whole if len(c) <= _MAX_PHRASE and not _BLANK.search(c)]
        for phrase in candidates:
            if document.count(phrase) == 1:
                return phrase
    return None
