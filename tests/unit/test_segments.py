"""句段切分：引用的最小粒度（一句、一款或表格一列）。"""

from __future__ import annotations

from itertools import pairwise

from app.chat.segments import MAX_SEGMENT_CHARS, flatten, render_numbered, split_segments


def _texts(text: str) -> list[str]:
    return [text[a:b] for a, b in split_segments(text)]


def test_list_items_and_sentences_become_separate_segments():
    text = (
        "六、申請本專案計畫租金補貼者，應於公告申請期間內，檢附下列書件：\n"
        "（一）申請書。申請書應由申請人簽名或蓋章。但申請人採線上申請者，免附。\n"
        "（二）租賃契約影本。"
    )
    assert _texts(text) == [
        "六、申請本專案計畫租金補貼者，應於公告申請期間內，檢附下列書件：",
        "（一）申請書。",
        "申請書應由申請人簽名或蓋章。",
        "但申請人採線上申請者，免附。",
        "（二）租賃契約影本。",
    ]


def test_semicolon_does_not_split_so_row_keeps_its_subject():
    # 「臺北市：一般…；新婚…」切在分號會讓後半句失去「臺北市」
    text = "臺北市：一般 六萬一千一百三十七元；新婚或育有未成年子女家庭 七萬一千三百二十七元。"
    assert _texts(text) == [text]


def test_layout_line_breaks_inside_a_sentence_do_not_split():
    text = "契約內應記載出租人姓名、租賃金額及租賃期\n限等資料。"
    assert _texts(text) == [text]


def test_heading_line_merges_into_following_sentence():
    text = "第 15 條\n公益出租人出租住宅所獲租金收入，免納綜合所得稅。"
    assert _texts(text) == [text]


def test_short_list_heading_merges_forward():
    text = "一、內容：\n1. 承接照管中心轉介長照給付對象。\n2. 至案家擬訂照顧計畫。"
    assert _texts(text) == ["一、內容：\n1. 承接照管中心轉介長照給付對象。", "2. 至案家擬訂照顧計畫。"]


def test_句子後面的括號註記併回那一句():
    # 116 年度受理申請公告的原文：日期註記是在說明前一款，不能跑到下一款
    text = (
        "（１）指公告指定時間仍有核撥紀錄，並已檢附116年有效租賃契約者。（公告指定時間為115年8月）\n"
        "（２）於公告指定時間申請，經審查合格，並已檢附116年有效租賃契約者。"
        "（公告指定時間為115年9月1日至115年12月31日）"
    )
    assert _texts(text) == text.split("\n")


def test_另起一行的括號款次不併回前一句():
    text = "（一）申請書應由申請人簽名或蓋章。\n（二）\n租賃契約影本應記載出租人與承租人姓名。"
    assert _texts(text) == ["（一）申請書應由申請人簽名或蓋章。", "（二）\n租賃契約影本應記載出租人與承租人姓名。"]


def test_segments_cover_text_in_order_without_overlap():
    text = "第 1 條\n本法所稱主管機關為內政部。\n第二項之規定，準用之；其辦法另定之。\n（一）甲。（二）乙。"
    spans = split_segments(text)
    assert spans == sorted(spans)
    assert all(a < b for a, b in spans)
    assert all(prev[1] <= cur[0] for prev, cur in pairwise(spans))
    assert all(text[a:b] == text[a:b].strip() for a, b in spans)


def test_overlong_segment_is_split_under_the_cap():
    row = "、".join(f"{i:,} 元（{i - 999:,} 元至 {i:,} 元）" for i in range(13_000, 30_000, 1_000))
    spans = split_segments(row)
    assert len(spans) > 1
    assert all(b - a <= MAX_SEGMENT_CHARS * 2 for a, b in spans)


def test_flatten_joins_cjk_without_space_but_keeps_ascii_words_apart():
    assert flatten("租賃期\n限等資料") == "租賃期限等資料"
    assert flatten("EB01(單支拐杖\n-鋁製) FA08\nto FA44") == "EB01(單支拐杖-鋁製) FA08 to FA44"


def test_render_numbered_uses_source_and_segment_numbers():
    text = "（一）申請書。\n（二）租賃契約。"
    assert render_numbered(text, split_segments(text), 7) == "[7.1] （一）申請書。\n[7.2] （二）租賃契約。"
