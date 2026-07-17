"""支撐句（===依據===）解析與逐字驗證的單元測試。"""

from app.chat.fullcontext import locate_quote, parse_quotes

LAW_TEXT = (
    "四、申請本專案租金補貼者，應符合下列規定：\n"
    "　　（一）申請人須為中華民國國民，在國內設有戶籍且已成年。\n"
    "　　（二）家庭成員均無自有住宅。但未成年子女以申請人或其配偶為該未成年\n"
    "　　　　　子女之權利義務行使或負擔者為限。"
)


def test_parse_quotes_basic():
    tail = "\n[4]｜申請人須為中華民國國民\n[6]｜應於公告期間內提出申請\n"
    assert parse_quotes(tail) == {4: "申請人須為中華民國國民", 6: "應於公告期間內提出申請"}


def test_parse_quotes_tolerates_variants():
    # 全形括號、半形分隔符、同編號重複取第一條
    tail = "【4】: 第一條引句\n[4]｜第二條引句\n12 | 半形引句"
    parsed = parse_quotes(tail)
    assert parsed[4] == "第一條引句"
    assert parsed[12] == "半形引句"


def test_locate_quote_exact():
    assert locate_quote(LAW_TEXT, "申請人須為中華民國國民") == "申請人須為中華民國國民"


def test_locate_quote_ignores_whitespace():
    # 原文因排版被全形空白與換行切開，引句連續抄錄仍應定位成功，
    # 且回傳「原文中實際存在的片段」（含原排版空白）供前端 indexOf
    got = locate_quote(LAW_TEXT, "但未成年子女以申請人或其配偶為該未成年子女之權利義務行使或負擔者為限")
    assert got is not None
    assert got in LAW_TEXT
    assert got.startswith("但未成年子女")


def test_locate_quote_rejects_hallucination():
    assert locate_quote(LAW_TEXT, "申請人年滿六十五歲可加碼兩成") is None


def test_locate_quote_rejects_overlong_and_empty():
    assert locate_quote(LAW_TEXT, "限" * 121) is None
    assert locate_quote(LAW_TEXT, "「」") is None
