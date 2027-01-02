"""官方來源的連結：點開要是那一條，不是整部法規的開頭。"""

from __future__ import annotations

import re
from collections import defaultdict
from urllib.parse import unquote

import pytest

from app.chat.links import open_at
from app.chat.parse import CORPUS, build_chunks, source_text

MOJ = "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=B0000001"
MOL = "https://laws.mol.gov.tw/FLAW/FLAWDAT0202.aspx?id=FL023221"
GLRS = "https://glrs.moi.gov.tw/LawContent.aspx?id=GL000315"


@pytest.mark.parametrize("url,no,expected", [
    (MOJ, "422-1", "https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=B0000001&flno=422-1"),
    (MOL, "19-2", "https://laws.mol.gov.tw/FLAW/FLAWDOC01.aspx?id=FL023221&flno=19-2"),
])
def test_sites_with_one_page_per_article_open_that_article(url, no, expected):
    assert open_at(url, no, "條文", "條文") == expected


def test_whole_document_pages_jump_to_the_article_heading():
    law = "第 4 條\n社會住宅應提供一定比率。\n第 19-1 條\n主管機關得委託專業機構辦理。"
    link = open_at(GLRS, "19-1", "第 19-1 條\n主管機關得委託專業機構辦理。", law)
    assert _jump(link) == "第 19-1 條"
    assert "-" not in link.partition("#:~:text=")[2]  # 沒編碼的「-」會被當成前後文的記號


def test_heading_that_appears_twice_falls_back_to_the_first_sentence():
    # 「第 1 條」也是「第 1 條之 1」的開頭：用它會停在哪一條不一定
    law = "第 1 條\n本細則依住宅法第六十四條規定訂定之。\n第 1 條之 1\n本法所稱社會福利團體，指下列各款。"
    first = "第 1 條\n本細則依住宅法第六十四條規定訂定之。"
    assert _jump(open_at(GLRS, "1", first, law)) == "本細則依住宅法第六十四條規定訂定之"


def test_phrase_starts_after_the_numbering_and_stops_at_punctuation():
    # 有的網站把「四、」放在另一格；停在詞的中間，瀏覽器會找不到
    body = "四、申請本專案計畫租金補貼者，應符合下列各款條件：\n（一）中華民國國民。"
    assert _jump(open_at(GLRS, "4", body, body)) == "申請本專案計畫租金補貼者"


def test_form_blanks_are_not_used_as_the_phrase():
    body = "租賃住宅門牌__縣市__鄉鎮市區，權利範圍如下。\n住宅所有權人委託書如附件所示。"
    assert _jump(open_at(GLRS, "2", body, body)) == "住宅所有權人委託書如附件所示"


def test_keeps_the_page_when_there_is_nothing_to_point_at():
    assert open_at(GLRS, "3", "（刪除）", "（刪除）\n（刪除）") == GLRS


def test_links_that_already_point_somewhere_are_left_alone():
    page = "https://law.moj.gov.tw/LawClass/LawGetFile.ashx?FileId=0000398331#page=33"
    assert open_at(page, "", "交通接送服務", "交通接送服務") == page


def test_every_article_and_point_in_the_corpus_opens_at_itself():
    whole = {url for _rel, _name, url, *_ in CORPUS}
    texts = defaultdict(list)
    for rel, name, *_ in CORPUS:
        texts[name].append(source_text(rel))
    opened: dict[str, str] = {}
    for c in build_chunks():
        if not re.search(r"第[\d一二三四五六七八九十百]+(?:-\d+)?[條點]", c.ref):
            continue
        where = f"《{c.law_name}》{c.ref}"
        assert c.source_url not in whole, f"{where} 只開到整部法規"
        phrase = _jump(c.source_url)
        assert phrase or "至" not in c.ref, f"{where} 是好幾點併成一段，單一點的網頁看不到後面幾點"
        if phrase:
            assert phrase in c.text, f"{where} 會跳到別條"
            assert 1 in {t.count(phrase) for t in texts[c.law_name]}, f"{where} 的「{phrase}」不只一處"
        article = f"{c.law_name} {c.ref.partition('·')[0]}"  # 太長的條文切成「第4條·1」「第4條·2」，開同一頁
        assert opened.setdefault(c.source_url, article) == article, f"{where} 和 {opened[c.source_url]} 連到同一處"


def _jump(url: str) -> str:
    """網址裡「跳到這一句」的那一句；沒有時是空字串。"""
    return unquote(url.partition("#:~:text=")[2])
