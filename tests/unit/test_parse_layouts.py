"""切塊：依文件版面選切法，ref 要能對應到原文的條、點、附表或段落。"""

from __future__ import annotations

import re

from app.chat.parse import build_chunks, split_chunks, strip_header


def _refs(text: str, layout: str | None = None) -> list[str]:
    return [p.ref for p in split_chunks(text, layout)[1]]


def test_article_headings_with_chinese_numerals_and_sub_articles():
    body = "本條文字內容足夠長。"
    text = f"第一條\n{body}\n第三條之一\n{body}\n第 1 條之 1\n{body}\n第 422-1 條\n{body}"
    assert _refs(text) == ["第1條", "第3條之1", "第1條之1", "第422-1條"]


def test_article_mentioned_inside_prose_is_not_a_heading():
    # 勞保局彙整檔曾因內文「依第 18 條」被整份切成「第18條·1、第18條·2…」
    text = "◎ 提早就業獎助\n依就業保險法第 18 條規定請領。\n◎ 失業給付\n按月發給，最長六個月。"
    layout, pieces = split_chunks(text)
    assert layout == "section"
    assert [p.ref for p in pieces] == ["提早就業獎助", "失業給付"]


def test_excerpt_with_two_articles_uses_article_layout():
    text = "第 7 條（第一項節選）\n長照需要等級分為第一級至第八級。\n\n第 14 條（第一項節選）\n一、第一類：列冊之低收入戶。"
    assert _refs(text) == ["第7條", "第14條"]


def test_chapter_heading_between_articles_is_dropped():
    text = "第 1 條\n本法所稱主管機關為內政部。\n第 二 章 租賃\n第 2 條\n出租人應交付租賃物。"
    first = split_chunks(text)[1][0]
    assert "第 二 章" not in first.body


def test_points_restart_per_part_and_annex_is_its_own_chunk():
    item = "當事人應遵守之事項，內容足以單獨成段而不會被併入前一點的長度，所以這裡再多寫幾個字讓它超過六十字的合併下限。"
    text = (
        "壹、應記載事項\n一、契約審閱期\n" + item + "\n二、租賃標的\n" + item + "\n"
        "貳、不得記載事項\n一、不得記載拋棄審閱期間。\n十、不得記載承租人不得申請租金補貼。\n"
        "附件一\n租賃標的現況確認書\n一、建物型態：公寓\n二、是否有違建：否"
    )
    refs = _refs(text, "point")
    assert "應記載事項第一點" in refs and "應記載事項第二點" in refs
    # 不得記載事項的兩點都很短，併成一塊並以範圍表示
    assert "不得記載事項第一點至第十點" in refs
    # 附件自成一塊，附件內的「一、」不再切點、也不黏進前一點
    assert refs[-1] == "附件一"
    pieces = split_chunks(text, "point")[1]
    tenth = next(p for p in pieces if p.ref == "不得記載事項第一點至第十點")
    assert "現況確認書" not in tenth.body


def test_section_layout_takes_each_sections_own_source_url():
    text = (
        "◎ 失業給付：請領資格\n（來源：https://www.bli.gov.tw/0015717.html ；最後更新日期：2022-08-22）\n"
        "一、非自願離職。\n"
        "◎ 失業給付：給付標準\n（來源：https://www.bli.gov.tw/0005071.html ；最後更新日期：2023-01-17）\n"
        "按離職前六個月平均月投保薪資百分之六十發給。"
    )
    pieces = split_chunks(text, "section")[1]
    assert [(p.ref, p.url) for p in pieces] == [
        ("失業給付：請領資格", "https://www.bli.gov.tw/0015717.html"),
        ("失業給付：給付標準", "https://www.bli.gov.tw/0005071.html"),
    ]
    assert all("來源：" not in p.body for p in pieces)


def test_qa_numbers_must_be_consecutive():
    text = "項次 Q A\n1 本計畫目的為何？\n協助青年。\n2 青年資格為何？\n年滿十五歲至二十九歲\n5 歲以下不適用的說明行\n3\n課程在哪查詢？\n到網站查詢。"
    assert _refs(text, "qa") == ["問答1", "問答2", "問答3"]


def test_outline_refs_carry_chapter_and_section():
    goal = "營造共生社區，促進健康老化，這一行足夠長不會被當作殘渣。"
    text = (
        "第三章 計畫目標\n第二節 計畫目標\n為達成願景，應以下列目標作為方針：\n"
        f"一、 {goal}\n二、 {goal}\n"
        "第四章 執行策略及方法\n第一節 主要工作項目\n"
        "七、 喘息服務\n提供家庭照顧者喘息，內容足夠長而能自成一塊的說明文字，並且超過六十個字的下限以免被併入前一塊，再補一些字。"
    )
    refs = _refs(text, "outline")
    assert refs[0] == "第三章第二節 計畫目標"  # 短列點併回節的開頭，清單不拆散
    # 節標題緊接項目時接到項目開頭，不產生只有標題的空塊
    assert refs[1:] == ["第四章第一節 七、喘息服務"]


def test_strip_header_removes_curation_notes_and_page_metadata():
    text = (
        "勞工保險投保薪資分級表\n來源：勞保局\n用途：月領最高45,800×60%=27,480元\n擷取日：2026-07-18\n\n"
        "◎ 分級表\n資料來源：長期照顧司\n更新時間：115-03-09\n第1級：月投保薪資 29,500 元。"
    )
    out = strip_header(text)
    assert "27,480" not in out and "擷取日" not in out
    assert "資料來源" not in out and "更新時間" not in out
    assert "第1級：月投保薪資 29,500 元。" in out


def test_corpus_has_no_curation_notes_and_every_chunk_has_segments():
    for c in build_chunks():
        assert "擷取日：" not in c.text, f"《{c.law_name}》{c.ref} 含整理說明"
        assert c.segments, f"《{c.law_name}》{c.ref} 沒有句段"
        assert all(0 <= a < b <= len(c.text) for a, b in c.segments)


def test_corpus_refs_are_unique_within_each_law():
    seen: dict[tuple[str, str], int] = {}
    for c in build_chunks():
        key = (c.law_name, c.ref)
        seen[key] = seen.get(key, 0) + 1
    # 同一份文件內 ref 重複＝切錯（曾有住宅法施行細則兩個「第1條」、長照附表兩個「附表二」）
    dup = [k for k, n in seen.items() if n > 1]
    assert not dup, dup[:5]


def test_ltc_tables_are_split_per_care_code_with_prices():
    chunks = {c.ref: c for c in build_chunks("ltc") if c.law_name == "長期照顧服務申請及給付辦法附表"}
    ga05 = chunks["附表四·GA05"]
    assert "機構住宿式喘息服務：給（支）付價格 2,310 元" in ga05.text
    assert "【喘息服務】" in ga05.text
    assert sum(ref.startswith("附表四·") and ref[4:6].isalpha() for ref in chunks) >= 150


def test_ltc_table_links_point_to_pages_that_show_the_numbers():
    chunks = {c.ref: c for c in build_chunks("ltc") if c.law_name == "長期照顧服務申請及給付辦法附表"}
    # 附表二各等級額度：1966「申請長照服務」頁直接列出
    assert chunks["附表二"].source_url.startswith("https://1966.gov.tw/LTC/cp-6533-70777-207.html#:~:text=")
    # 喘息、專業服務的代碼在 1966 服務頁連同價格列出
    assert chunks["附表四·GA05"].source_url == "https://1966.gov.tw/LTC/cp-6454-70075-207.html#:~:text=GA05"
    assert chunks["附表四·CB02"].source_url == "https://1966.gov.tw/LTC/cp-6451-70123-207.html#:~:text=CB02"
    # 輔具頁只列代碼沒有價格：開到附表 PDF 的那一頁
    pdf = "https://law.moj.gov.tw/LawClass/LawGetFile.ashx?FileId="
    assert chunks["附表四·EC11"].source_url == f"{pdf}0000398331#page=36"
    assert chunks["附表五"].source_url == f"{pdf}0000398333#page=1"


def test_ltc_table_records_open_the_pdf_page_they_are_printed_on():
    for c in build_chunks("ltc"):
        if c.law_name == "長期照顧服務申請及給付辦法附表" and "1966.gov.tw" not in c.source_url:
            assert re.fullmatch(r".*FileId=\d+#page=\d+", c.source_url), c.ref
            assert "（來源：" not in c.text, c.ref


def test_table_page_lines_apply_until_the_next_one():
    text = (
        "附表四 照顧組合\n（來源：https://example.gov.tw/a.pdf#page=1）\n"
        "【居家照顧】BA01 基本身體清潔：給（支）付價格 260 元\n【居家照顧】BA02 基本日常照顧：給（支）付價格 195 元\n"
        "（來源：https://example.gov.tw/a.pdf#page=2）\n【居家照顧】BA03 測量生命徵象：給（支）付價格 35 元"
    )
    _, pieces = split_chunks(text, "table")
    assert [(p.ref, p.url[-1]) for p in pieces] == [("附表四·BA01", "1"), ("附表四·BA02", "1"), ("附表四·BA03", "2")]
