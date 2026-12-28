"""答案引用標記 → 來源句段（citations.py）。"""

from __future__ import annotations

from app.chat.citations import build, parse_marks
from app.chat.models import Chunk
from app.chat.segments import split_segments


def _chunk(name: str, text: str) -> Chunk:
    return Chunk(id=name, law_name=name, ref="第一點", text=text, source_url="https://example.gov.tw",
                 revised="現行", status="current", segments=split_segments(text))


DOCS = _chunk("作業規定", "（一）申請書。\n（二）租賃契約。\n（三）帳戶證明。")
TAX = _chunk("住宅法", "第 15 條\n公益出租人免納綜合所得稅。但每屋每月免稅額度不得超過新臺幣一萬五千元。")
SOURCES = {197: DOCS, 35: TAX}


def _items(answer: str):
    return [m.items for m in parse_marks(answer)]


def test_parse_marker_variants():
    assert _items("甲 [3.2]。乙【來源 3.4】。丙 [3.2, 4.1]、[5]。") == [
        [(3, 2)], [(3, 4)], [(3, 2), (4, 1)], [(5, None)],
    ]


def test_parse_expands_ranges_but_caps_runaway_output():
    assert _items("[3.2-4]") == [[(3, 2), (3, 3), (3, 4)]]
    assert _items("[3.2-3.4]") == [[(3, 2), (3, 3), (3, 4)]]
    assert _items("[3.1-999]") == [[(3, 1)]]  # 失控的範圍只留起點


def test_non_citation_brackets_are_ignored():
    assert _items("[規則查詢結果] 與 [RULES] 與 [2024] 與 [附表五]") == []


def test_build_renumbers_merges_and_drops_invalid():
    answer = "申請書 [197.1]。帳戶與契約 [197.3][197.2]。上限一萬五千元 [35.2]。錯的 [999.1]。越界 [197.9]。"
    rewritten, cited = build(answer, parse_marks(answer), SOURCES)
    assert rewritten == "申請書 [1.1]。帳戶與契約 [1.2,3]。上限一萬五千元 [2.2]。錯的。越界 [1]。"
    assert [c.n for c in cited] == [1, 2]
    docs, tax = cited
    assert [(s.k, docs.text[s.start:s.end]) for s in docs.segments] == [
        (1, "（一）申請書。"), (2, "（二）租賃契約。"), (3, "（三）帳戶證明。"),
    ]
    assert [tax.text[s.start:s.end] for s in tax.segments] == ["但每屋每月免稅額度不得超過新臺幣一萬五千元。"]


def test_build_groups_multiple_segments_of_one_source_in_one_marker():
    rewritten, _ = build("文件 [197.1, 197.3]。", parse_marks("文件 [197.1, 197.3]。"), SOURCES)
    assert rewritten == "文件 [1.1,3]。"


def test_source_only_marker_keeps_source_without_segment():
    rewritten, cited = build("見住宅法 [35]。", parse_marks("見住宅法 [35]。"), SOURCES)
    assert rewritten == "見住宅法 [1]。"
    assert cited[0].law_name == "住宅法" and cited[0].segments == []


def test_chunk_without_stored_segments_is_split_on_the_fly():
    legacy = DOCS.model_copy(update={"segments": []})  # 舊索引的 payload 沒有 segments
    _, cited = build("[1.2]", parse_marks("[1.2]"), {1: legacy})
    seg = cited[0].segments[0]
    assert legacy.text[seg.start:seg.end] == "（二）租賃契約。"


def test_adjacent_markers_of_one_source_merge_into_one_chip():
    answer = "文件 [197.1][197.3] 與稅 [35.2][197.2]。"
    rewritten, _ = build(answer, parse_marks(answer), SOURCES)
    assert rewritten == "文件 [1.1,3] 與稅 [2.2][1.2]。"


def test_empty_source_label_line_is_removed_but_labels_before_lists_stay():
    answer = "上限一萬五千元 [35.2]。\n資料來源：[999.1]\n\n**法規依據：**\n- 住宅法第15條 [35.2]\n"
    rewritten, _ = build(answer, parse_marks(answer), SOURCES)
    assert "資料來源" not in rewritten
    assert "**法規依據：**\n- 住宅法第15條 [1.2]" in rewritten
