"""生成端數字出處核對測試。"""

from __future__ import annotations

import re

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


# ---------- 串流逐句強制出處核對 ----------

LAW_SOURCES = ["臺北市：八千元／五千元／三千元。", "單身青年：一點二倍。"]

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


# ---------- 金額擷取的繞過（回歸） ----------

@pytest.mark.parametrize(
    "answer",
    [
        "你每月可領 2,880 元。",
        "你每月可領 2,880 至 3,000 元。",   # 區間：前項不接單位
        "你每月可領 2,880、上限 3,000 元。",  # 列舉
        "你每月可領新臺幣 2,880。",           # 完全不接單位
        "你每月可領 2,880 塊。",              # 口語單位
        "你每月可領 3 萬元。",                # 萬
        "你每月可領２，８８０元。",            # 全形
    ],
)
def test_捏造金額的各種寫法都要擋下(answer):
    """回歸：舊版只驗「緊接元/倍」的數字，區間與列舉寫法整句放行——
    而「X 至 Y 元」是補貼問答最常見的句式。"""
    assert ungrounded_amounts(answer, LAW_SOURCES)


@pytest.mark.parametrize(
    "answer",
    [
        "臺北市上限為 3,000 元。",
        "加碼 1.2 倍。",
        "第一級 8,000 元、第二級 5,000 元、第三級 3,000 元。",
        "114年12月31日前登記結婚為 1.2 倍。",   # 年月日不是金額
        "依第 9 點與第 4 點辦理，家庭成員 2 人。",  # 條號與人數不驗
    ],
)
def test_正確引述法規數字不得誤擋(answer):
    assert ungrounded_amounts(answer, LAW_SOURCES) == []


def test_整段無句號時不會全滅():
    """回歸：整段當一句，一個壞數字會讓正確的法規引述一起消失。"""
    from app.chat.verify import stream_grounded
    text = "依附表四，臺北市第三級上限 3,000 元，加碼 1.2 倍後每月可領 3,600 元，實際以審核為準"
    out = "".join(stream_grounded(iter([text]), LAW_SOURCES))
    assert "3,000 元" in out and "3,600" not in out


def test_串流中途例外仍送出結尾說明():
    """回歸：例外往外傳會讓尾段與說明都不執行，使用者拿到看似完整、
    實際被刪過內容的答案。"""
    from app.chat.verify import stream_grounded

    def boom():
        yield "臺北市第三級上限 3,000 元。"
        yield "你每月可領 3,600 元。"
        raise RuntimeError("上游斷線")

    out = "".join(stream_grounded(boom(), LAW_SOURCES))
    assert "3,000 元" in out and "3,600" not in out and "試算問卷" in out


def test_全部被攔下時文案要說清楚():
    from app.chat.verify import NOTHING_NOTE, stream_grounded
    out = "".join(stream_grounded(iter(["你每月可領 3,600 元。"]), LAW_SOURCES))
    assert out == NOTHING_NOTE


def test_說明只叫人去用算得出來的工具():
    """問長照、外籍看護的人也會看到同一段說明，而試算問卷只算得出租金補貼：
    要講清楚哪個工具算哪幾項，其他的請他問主管機關。"""
    from app.calc.schemes import ALL_SCHEMES
    from app.chat.verify import NOTHING_NOTE, SUPPRESSED_NOTE
    for note in (SUPPRESSED_NOTE, NOTHING_NOTE):
        assert "租金補貼可以用試算問卷" in note and "補助健檢" in note and "主管機關" in note
        assert [s.name for s in ALL_SCHEMES if s.name not in note] == []


# ---------- 個案化判定（級距／資格／倍數也是「算」的一部分） ----------

@pytest.mark.parametrize(
    "answer",
    [
        "您符合單身青年（1.2倍加碼）及板橋區第二級上限（4,000元）資格。",  # 實測案例
        "您30歲單身，若無弱勢身分，屬第三級。",
        "28歲單身若無弱勢身分屬第三級。",   # 主語省略
        "您屬第三級，臺北市上限為3,000元。",
        "您適用1.2倍加碼。",
        "您符合申請資格。",
        "你每月可領補貼。",
        "您非屬第一級。",
        "30歲已婚、無弱勢身分，非屬第一級及第三級條件者。",
        "令堂屬長照需要等級第 2 級至第 8 級。",
    ],
)
def test_個案化判定要被攔下(answer):
    """級距、資格、適用倍數的判定同樣是「算」，只是算出來的是分類不是金額。
    它能通過數字出處核對——引述的數字確實在條文裡——所以需要獨立的偵測。"""
    from app.chat.verify import case_specific_claims
    assert case_specific_claims(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "第三級：家庭成員一人且未滿四十歲，且未具有經濟或社會弱勢身分者。",
        "臺北市第一級 8,000 元、第二級 5,000 元、第三級 3,000 元。",
        "新婚家庭加碼倍數依登記日期而定：114年前為1.3倍。",
        "級距條件如下：第一級須家庭成員二人以上且具低收入戶身分。",
        "請使用本站試算問卷取得精確金額。",
        "申請時應檢附申請書與租賃契約影本。",
        "無法直接計算個人金額，補貼依實際租金、身分級距及加碼倍數決定。",
        "依附表四，各縣市上限分為三級。",
        "- **第二級**：非屬第一級及第三級條件者[1.4]",
        "| 第二級 | 非屬第一級及第三級條件者 |",
        "第二級則是非屬第一級及第三級條件者。",
        "- **第二級**：「非屬第一級及第三級條件者」。",
        "被照顧者屬長照需要等級第 2 級至第 8 級，就可以申請。",
        "經評估屬長照需要等級第 2 級至第 8 級者，可以申請。",
    ],
)
def test_純規則說明不得誤擋(answer):
    from app.chat.verify import case_specific_claims
    assert case_specific_claims(answer) == []


@pytest.mark.parametrize("topic", ["rent", "ltc", "career"])
def test_條文照抄出來一個字都不會少(topic):
    """回歸：附表四的「第二級：非屬第一級及第三級條件者」加上粗體就被當成個案判定刪掉，
    問分級的人看不到第二級是什麼。"""
    from app.chat.parse import build_chunks
    from app.chat.verify import stream_grounded
    lost = []
    for chunk in build_chunks(topic):
        bold = re.sub(r"^(第.級)", r"- **\1**", chunk.text, flags=re.M)
        for text in {chunk.text, bold}:
            if "".join(stream_grounded(iter([text]), [text])) != text:
                lost.append(f"{chunk.law_name}・{chunk.ref}")
    assert lost == []


@pytest.mark.parametrize(
    ("kept", "verdict", "rest"),
    [
        ("您的家庭成員二人且無弱勢身分，", "非屬第一級及第三級條件者。", ""),
        ("您母親經照管中心評估後，", "屬長照需要等級第 2 級至第 8 級，", "可以申請長照服務。"),
        ("長照需要等級第 2 級至第 8 級者可以申請，", "令堂屬於第 3 級。", ""),
        ("第二級是非屬第一級及第三級條件者，", "令堂屬於第二級。", ""),
    ],
)
def test_同一句裡只丟掉判定的那一段(kept, verdict, rest):
    """判定可能寫得很像條文，也可能接在條文後面：條文與其他部分留著，判定的那一段要丟掉。"""
    from app.chat.verify import SUPPRESSED_NOTE, stream_grounded
    answer = kept + verdict + rest
    assert "".join(stream_grounded(iter([answer]), [answer])) == kept + rest + SUPPRESSED_NOTE


def test_串流會丟掉個案化判定的句子():
    from app.chat.verify import stream_grounded
    out = "".join(stream_grounded(
        iter(["第三級為家庭成員一人且未滿四十歲。", "您屬第三級，上限 3,000 元。"]),
        LAW_SOURCES,
    ))
    assert "家庭成員一人" in out and "您屬第三級" not in out


@pytest.mark.parametrize(
    "answer",
    [
        "無法直接判定您可領金額。",          # 實測誤擋案例
        "無法直接告知您具體可領金額。",
        "須透過本站試算問卷確認條件後由規則引擎計算。",
        "請使用問卷取得屬於您的結果。",
        "建議您使用試算問卷確認可領金額。",
        "請用本站的「補助健檢」確認您可領多少。",
        "請用「補助健檢」確認您是否符合資格。",
        "建議您用補助健檢確認您可領的金額。",
    ],
)
def test_拒絕判定的免責句不得誤擋(answer):
    """「無法直接判定您可領金額」正是我們希望模型講的話，卻含有「您可領」。
    注意豁免的是「拒絕做判定」，不是「判定為否定」——「您不符合資格」照樣攔。"""
    from app.chat.verify import case_specific_claims
    assert case_specific_claims(answer) == []


def test_否定的判定仍是判定():
    from app.chat.verify import case_specific_claims
    assert case_specific_claims("您不符合申請資格。")


def test_日誌只寫找不到出處的數字有幾個(caplog):
    from app.chat.verify import log_ungrounded
    assert log_ungrounded("你的月薪 38,765 元。", LAW_SOURCES)
    assert "1 個" in caplog.text
    assert "38765" not in caplog.text.replace(",", "")
