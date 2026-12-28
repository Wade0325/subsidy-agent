"""生成後的引用核對（cite_check.py）：保留、改指、補句段、撤掉。"""

from __future__ import annotations

from app.chat.cite_check import check_marks, normalize
from app.chat.citations import build, parse_marks
from app.chat.models import Chunk
from app.chat.segments import split_segments


def _chunk(cid: str, name: str, ref: str, text: str) -> Chunk:
    return Chunk(id=cid, law_name=name, ref=ref, text=text, source_url="https://example.gov.tw",
                 revised="現行", status="current", segments=split_segments(text))


DOCS = _chunk("1", "作業規定", "第六點", (
    "六、申請本專案計畫租金補貼者，應於公告申請期間內，檢附下列書件，向地方主辦機關申請：\n"
    "（一）申請書。申請書應由申請人簽名或蓋章。但申請人採線上申請者，免附。\n"
    "（二）於申請日已起租之定期租賃契約影本或電子契約。\n"
    "（三）載有申請人戶名及帳號之金融機構帳戶證明文件。"
))
REWARD = _chunk("2", "獎勵要點", "第五點", (
    "五、青年參加訓練課程，發給學習獎勵金，其額度如下：\n"
    "（一）本部公告之政策性產業課程：每月發給新臺幣八千元，合計不得超過新臺幣九萬六千元。\n"
    "（二）前款以外之其他課程：每月發給新臺幣三千元，合計不得超過新臺幣三萬六千元。"
))
LIMIT = _chunk("3", "獎勵要點", "第四點", (
    "四、青年依法領取失業給付或職業訓練生活津貼期間，不得領取本要點之學習獎勵金。\n"
    "本要點之學習獎勵金，每人以領取一次為限。"
))
SOURCES = {1: DOCS, 2: REWARD, 3: LIMIT}


def _check(answer: str) -> str:
    marks = check_marks(answer, parse_marks(answer), SOURCES)
    rewritten, _ = build(answer, marks, SOURCES)
    return rewritten


def test_normalize_converts_numbers_for_matching():
    assert normalize("前六個月平均月投保薪資百分之六十；第二級至第八級；45,800 元") == (
        "前6個月平均月投保薪資百分之60；第2級至第8級；45800 元"
    )


def test_supported_marker_is_kept():
    assert _check("政策性產業課程每月 8,000 元 [2.2]。") == "政策性產業課程每月 8,000 元 [1.2]。"


def test_lead_in_segment_is_repointed_to_the_item_that_says_it():
    # 模型標了第六點的開頭句 [1.1]，真正講到帳戶證明的是第三款（第 6 個句段）
    answer = "要附載有申請人戶名及帳號的金融機構帳戶證明文件 [1.1]。"
    assert _check(answer) == "要附載有申請人戶名及帳號的金融機構帳戶證明文件 [1.6]。"


def test_wrong_source_is_repointed_when_another_source_says_it():
    # 「每人以領取一次為限」在第四點（來源 3），模型標成第五點（來源 2）
    answer = "學習獎勵金每人以領取一次為限 [2.2]。"
    assert _check(answer) == "學習獎勵金每人以領取一次為限 [1.2]。"


def test_marker_nothing_supports_is_dropped():
    answer = "房東是否報稅不影響申請 [1.3]。"
    assert _check(answer) == "房東是否報稅不影響申請。"


def test_source_only_marker_gets_its_best_segment():
    answer = "其他課程每月三千元，合計三萬六千元 [2]。"
    assert _check(answer) == "其他課程每月三千元，合計三萬六千元 [1.3]。"


def test_source_list_line_without_content_is_removed():
    answer = "政策性產業課程每月 8,000 元 [2.2]。\n資料來源：[2.2][3.1]\n以上。"
    assert _check(answer) == "政策性產業課程每月 8,000 元 [1.2]。\n以上。"


def test_answer_without_any_marker_gets_markers_filled():
    answer = "本部公告之政策性產業課程，每月發給新臺幣八千元。請記得準時上課。"
    assert _check(answer) == "本部公告之政策性產業課程，每月發給新臺幣八千元[1.2]。請記得準時上課。"


def test_claim_spanning_two_segments_keeps_both_markers():
    answer = "申請書應由申請人簽名或蓋章，但線上申請者免附 [1.3][1.4]。"
    assert _check(answer) == "申請書應由申請人簽名或蓋章，但線上申請者免附 [1.3,4]。"


def test_adjacent_markers_each_covering_part_of_the_claim_are_all_kept():
    # 前半句講申請書要簽名、後半句講線上免附：兩個句段各支撐一部分，都要保留，
    # 不能因為各自只對上一半就被改指成同一個句段
    answer = "申請書應由申請人簽名或蓋章；但申請人採線上申請者免附 [1.3][1.4]。"
    assert _check(answer) == "申請書應由申請人簽名或蓋章；但申請人採線上申請者免附 [1.3,4]。"


def test_irrelevant_marker_in_a_group_is_dropped_without_duplicating_others():
    answer = "政策性課程每月八千元、其他課程每月三千元 [2.2][2.3][1.5]。"
    assert _check(answer) == "政策性課程每月八千元、其他課程每月三千元 [1.2,3]。"


def test_repeated_markers_are_collapsed():
    answer = "政策性產業課程每月 8,000 元 [2.2][2.2]。"
    assert _check(answer) == "政策性產業課程每月 8,000 元 [1.2]。"


def test_markers_on_their_own_line_support_the_table_above():
    # 模型常把整張表格的依據寫在表格下一行；不能因為「這一行沒有字」就當成空句撤掉
    answer = (
        "| 課程 | 每月 |\n|---|---|\n| 政策性產業課程 | 8,000 元 |\n| 其他課程 | 3,000 元 |\n\n"
        "[2.2][2.3]\n\n以上。"
    )
    assert "[1.2,3]" in _check(answer)


ART15 = _chunk("15", "住宅法", "第15條", (
    "第 15 條\n公益出租人將住宅出租予依本法規定接受主管機關租金補貼者，於住宅出租期間所獲租金收入，"
    "免納綜合所得稅。但每屋每月租金收入免稅額度不得超過新臺幣一萬五千元。"
))
ART23 = _chunk("23", "住宅法", "第23條", (
    "第 23 條\n住宅所有權人將住宅出租予主管機關者，得減徵租金所得稅：一、所獲租金收入，免納綜合所得稅。"
    "但每屋每月租金收入免稅額度不得超過新臺幣一萬五千元。"
))
ELIGIBLE = _chunk("4", "作業規定", "第四點", (
    "四、申請者應符合下列各款條件：\n（一）中華民國國民在國內設有戶籍，且符合下列規定之一：\n"
    "1.已成年（無完全行為能力者，得由法定代理人代為申請）。\n2.未成年且已結束安置無法返家。"
))


def _check_with(sources: dict, answer: str) -> str:
    marks = check_marks(answer, parse_marks(answer), sources)
    return build(answer, marks, sources)[0]


def test_grouped_marker_is_not_repointed_to_the_same_sentence_in_another_source():
    # 第 15 條第一句講「租金補貼者的租金收入免稅」、第二句講上限；第 23 條也有同一句上限。
    # 第一句只涵蓋一部分，不能被改指成第 23 條那句（與第二個標記重複）
    answer = "房東將住宅出租予接受租金補貼者，租金收入免納綜合所得稅，每屋每月上限一萬五千元 [1.1][1.2]。"
    assert _check_with({1: ART15, 2: ART23}, answer) == (
        "房東將住宅出租予接受租金補貼者，租金收入免納綜合所得稅，每屋每月上限一萬五千元 [1.1,2]。"
    )


def test_segment_whose_leading_phrase_appears_in_the_claim_is_kept():
    # 「1.已成年（無完全行為能力者…）」只有開頭三個字對上，但那正是這句的重點
    # （四、的引導句較短，與「（一）…設有戶籍」併成第 1 句段；「已成年」是第 2、「未成年」是第 3）
    answer = "申請人須為中華民國國民且在國內設有戶籍，並已成年 [1.1][1.2][1.3]。"
    assert _check_with({1: ELIGIBLE}, answer) == "申請人須為中華民國國民且在國內設有戶籍，並已成年 [1.1,2]。"
