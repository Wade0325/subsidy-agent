"""條號與附表號的比對（refs.py）。"""

import pytest

from app.chat.refs import cn_int, refs_covered, refs_in


@pytest.mark.parametrize(("text", "value"), [
    ("43", 43), ("四十三", 43), ("十", 10), ("十九", 19), ("二十", 20), ("一百零五", 105),
    ("四二五", 425), ("一〇五", 105), ("一○五", 105), ("二〇", 20),
])
def test_cn_int(text, value):
    assert cn_int(text) == value


@pytest.mark.parametrize(("question", "refs"), [
    ("身心障礙者權益保障法第四十三條", [("條", 43, 0)]),
    ("身心障礙者權益保障法第 43 條第 2 項", [("條", 43, 0)]),
    ("就業保險法第19-1條", [("條", 19, 1)]),
    ("就業保險法第十九條之一", [("條", 19, 1)]),
    ("民法第四二五條", [("條", 425, 0)]),
    ("身心障礙者權益保障法第一○三條", [("條", 103, 0)]),
    ("作業規定第4點和附表四", [("點", 4, 0), ("附表", 4, 0)]),
    ("附表四之一", [("附表", 4, 1)]),
    ("押金最多幾個月", []),
])
def test_same_article_written_differently(question, refs):
    assert refs_in(question) == refs


@pytest.mark.parametrize(("ref", "covered"), [
    ("第43條", {("條", 43, 0)}),
    ("第4條·2", {("條", 4, 0)}),
    ("第1條之1", {("條", 1, 1)}),
    ("第19-1條", {("條", 19, 1)}),
    ("第二點至第四點", {("點", 2, 0), ("點", 3, 0), ("點", 4, 0)}),
    ("應記載事項第五點", {("點", 5, 0)}),
    ("附表四·AA01", {("附表", 4, 0)}),
    ("附表四之一·EI05", {("附表", 4, 1)}),
    ("問答3", set()),
])
def test_refs_a_passage_covers(ref, covered):
    assert refs_covered(ref) == covered
