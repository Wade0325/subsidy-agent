"""生成端數字接地檢查測試。"""

from __future__ import annotations

import pytest

from app.chat.verify import cn_to_number, normalize_numbers, ungrounded_amounts

SOURCES = [
    "附表一 臺北市：一般 六萬一千一百三十七元；新婚或育有未成年子女家庭 七萬一千三百二十七元。",
    "附表五 單身青年：一點二倍。新婚家庭，一百十四年十二月三十一日前登記結婚：一點三倍。",
    "試算引擎結果：每月 6,500 元\n- 基礎金額：臺北市 第 2 級每月最高基礎補貼 = 5,000 元",
]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("六萬一千一百三十七", 61137),
        ("七萬一千三百二十七", 71327),
        ("一點三", 1.3),
        ("一點二", 1.2),
        ("五千", 5000),
        ("三", 3),
    ],
)
def test_中文數字轉換(text, expected):
    assert cn_to_number(text) == expected


def test_正規化把中文數字換成阿拉伯數字():
    out = normalize_numbers("臺北市：一般 六萬一千一百三十七元")
    assert "61137元" in out


def test_有出處的數字不報警():
    answer = "臺北市門檻 61,137 元，新婚加碼 1.3 倍，基礎 5,000 元，每月約 6,500 元。"
    assert ungrounded_amounts(answer, SOURCES) == []


def test_憑空生出的金額被抓出():
    """回歸：實測模型曾在使用者說「月收 4 萬」時寫出「8.4 萬」。"""
    answer = "你每月可領 9,999 元。"
    assert ungrounded_amounts(answer, SOURCES) == ["9999元"]


def test_倍數也在檢查範圍():
    assert ungrounded_amounts("加碼 2.5 倍", SOURCES) == ["2.5倍"]


def test_沒有單位的數字不檢查():
    """條號、年份、人數錯了不直接造成金錢損失，且誤判率高，刻意不驗。"""
    assert ungrounded_amounts("依第 4 點規定，家庭成員 2 人", SOURCES) == []


def test_空答案不報警():
    assert ungrounded_amounts("", SOURCES) == []


@pytest.mark.parametrize("text", ["三點", "五點五萬"])
def test_點不是小數點時不轉換(text):
    """「第三點」是條號、「五點五萬」小數後還有位數單位——寧可漏判也不要算錯。"""
    assert cn_to_number(text) is None


def test_條號不被當成數字破壞():
    assert normalize_numbers("依第三點辦理") == "依第三點辦理"


def test_大額不使用科學記號():
    """回歸：%g 對 1e6 以上輸出「1e+06」，下游正則會從中擷到「06元」＝6 元，
    導致正確引用被誤報、捏造的小額反被漂白。"""
    assert normalize_numbers("補助上限一百萬元") == "補助上限1000000元"
    assert ungrounded_amounts("可領 1,000,000 元", ["補助上限一百萬元"]) == []
    assert ungrounded_amounts("可領 6 元", ["補助上限一百萬元"]) == ["6元"]


def test_單字中文數字緊接單位時要轉換():
    """回歸：{2,} 會漏掉「一倍」「三元」這種單字寫法，製造假警報。"""
    assert normalize_numbers("以一倍計") == "以1倍計"
    assert ungrounded_amounts("加碼 1 倍", ["以一倍計"]) == []


@pytest.mark.parametrize("text", ["一二三", "三五萬", "一兩萬"])
def test_相鄰數字字元不轉換(text):
    """「數千」「上百」這類概數與列舉不是合法中文數字寫法；
    原本會靜默取最後一個數字，讓概數變成確切金額。"""
    assert cn_to_number(text) is None


def test_概數不得漂白捏造金額():
    """回歸：依據寫「數千元」被轉成「1000元」後，模型捏造的「可領 1,000 元」
    會被判定為有出處——這種漂白比漏報危險得多。"""
    sources = ["補助金額為數千元不等"]
    assert normalize_numbers(sources[0]) == "補助金額為數千元不等"
    assert ungrounded_amounts("你每月可領 1,000 元", sources) == ["1000元"]


# ---------- 串流逐句強制接地 ----------

LAW = ["三百億元中央擴大租金補貼專案計畫作業規定 附表四\n新北市（板橋區…）：五千元／四千元／二千四百元。",
       "同規定 附表五\n單身青年：一點二倍。"]


def _run(chunks, sources=LAW):
    from app.chat.verify import stream_grounded
    return "".join(stream_grounded(iter(chunks), sources))


def test_引述法規金額照常送出():
    out = _run(["新北市板橋等區第三級上限為 2,400 元", "，單身青年加碼 1.2 倍。"])
    assert "2,400 元" in out and "1.2 倍" in out
    assert "略去" not in out


def test_模型自行算出的金額整句被攔下():
    """2,400 與 1.2 在條文中，2,880 不在——算術結果必然不在法規原文裡。"""
    out = _run(["上限 2,400 元。", "所以你每月可領 2,880 元。"])
    assert "2,400 元" in out
    assert "2,880" not in out
    assert "試算問卷" in out  # 結尾附上說明


def test_跨delta的句子仍被正確切分():
    out = _run(["你每月", "可領 2,8", "80 元。", "加碼 1.2 倍。"])
    assert "2,880" not in out and "1.2 倍" in out


def test_沒有金額的句子不受影響():
    out = _run(["申請時應檢附申請書與租賃契約影本。"])
    assert out == "申請時應檢附申請書與租賃契約影本。"


def test_全部有據時不附加說明():
    out = _run(["上限 2,400 元。"])
    assert "略去" not in out and "試算問卷" not in out
