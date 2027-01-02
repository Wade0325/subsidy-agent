"""生成端數字出處核對測試。"""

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
    ],
)
def test_純規則說明不得誤擋(answer):
    from app.chat.verify import case_specific_claims
    assert case_specific_claims(answer) == []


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


# ---------- 條件和它後面的話要一起留、一起拿掉 ----------

CLAWBACK = ["確定申請人不符失業給付請領規定時，應於確定之日起十五日內，將已領之失業給付返還。"]


@pytest.mark.parametrize(
    "answer",
    [
        "如果爭議結果確定你不符合請領資格，要在十五日內把領到的錢還回去。",  # 實測誤擋案例
        "要是你不符合條件，錢要還回去。",
        "你如果不符合資格，錢要還回去。",
        "你不符合條件的話，錢要還回去。",
        "你不符合請領條件時，錢要還回去。",
        "只要你符合資格就可以申請。",
        "如果你不符合就業保險法的請領資格，要把領到的錢還回去。",  # 「就業」的「就」不是結論
        "如果屬於第二級，要附身分證明。",
        "如果你目前不符合資格，錢要還回去。",
        "如果你之後不符合請領條件，要把領到的錢還回去。",
        "如果你不符合就業保險法、勞工保險條例的請領資格，要把領到的錢還回去。",
    ],
)
def test_講的是條件時整句照常送出(answer):
    """回歸：「要是你不符合條件，錢要還回去」只拿掉前半句，就變成不管符不符合都要還錢。"""
    assert _run([answer], CLAWBACK) == answer


@pytest.mark.parametrize(
    "answer",
    [
        "如果你家四個人就屬於第二級。",     # 結論在「就」後面
        "如果你家四個人，就屬於第二級。",
        "只要你符合資格就可領補貼。",
        "28歲單身若無弱勢身分屬第三級。",
        "如果你今年三十歲，你符合申請資格。",
        "如果你家四個人即屬於第二級。",
        "如果你家四個人,你屬於第二級。",     # 半形逗號
        "28歲單身若您無弱勢身分屬第三級。",
        "只要你是單身青年即可領加碼。",
        "你每月可使用居家喘息最多 10 小時。",  # 「小時」的「時」不是條件
        "如果家裡有四個人的話你屬於第二級。",   # 條件和結論寫在同一個子句，中間沒有「就」
        "28歲單身若無弱勢身分您屬於第三級。",
        "如果你是單身青年每月可領 2,400 元。",
        "只要你符合資格都能領補貼。",
        "如果你符合單身青年資格，適用第二級。",
    ],
)
def test_條件後面的結論仍是判定(answer):
    from app.chat.verify import case_specific_claims
    assert case_specific_claims(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "你符合申請資格，可以領到補貼。",            # 認定拿掉了，靠它推出來的也不能留
        "如果你家收入低於 18,618 元，可以申請。",    # 條件的數字沒有出處，只留「可以申請」就變成誰都可以
        "如果你是單身青年，每月補貼 2,880 元。",     # 結論拿掉了，不留下只有一半的條件
        "提出申請後，每月補貼 2,880 元。",
        "如果你在就業期間月薪低於 18,618 元，可以繼續領。",
        "如果你是單身青年，且年收入低於 18,618 元，可以申請。",    # 條件有兩項，拿掉一項就放寬了
        "如果你是單身青年，且沒有自有住宅，每月補貼 2,880 元。",
        "如果你是單身青年、新婚家庭，每月補貼 2,880 元。",
        "可以申請補貼，只要年收入低於 18,618 元。",                # 條件寫在後面
        "可以申請補貼，如果年收入低於 18,618 元。",
        "租屋族都可以申請，只要年收入低於 18,618 元，不限年齡。",    # 條件夾在中間
        "可以繼續領失業給付，除非月薪超過 18,618 元，期間最長六個月。",
        "如果你行動不便，且年收入低於 18,618 元，可以申請。",       # 「不便」的「便」不是結論
        "如果你行動不便，每月補助 2,880 元。",
        "如果你要就近照顧，且年收入低於 18,618 元，可以申請。",
        "如果你是單身青年，年收入低於 18,618 元，可以申請。",       # 兩項條件之間沒有寫「且」
        "如果你屬於第二級，加碼後每月 4,800 元，第三級上限 2,400 元。",  # 條件不能接到不相干的話上
    ],
)
def test_拿掉條件或結論時不留下另一半(answer):
    from app.chat.verify import NOTHING_NOTE
    assert _run([answer]) == NOTHING_NOTE


def test_只拿掉靠那個條件的話():
    out = _run(["第三級上限 2,400 元；如果你家收入低於 18,618 元，可以申請；單身青年加碼 1.2 倍。"])
    assert "2,400 元" in out and "1.2 倍" in out
    assert "18,618" not in out and "可以申請" not in out


def test_只有一半的條件不會接到分號後面的話():
    """「如果你是單身青年，第三級上限 2,400 元」是把兩件事接在一起，原文沒有這樣說。"""
    out = _run(["如果你是單身青年，每月補貼 2,880 元；第三級上限 2,400 元。"])
    assert out.startswith("第三級上限 2,400 元。")


@pytest.mark.parametrize(
    "answer, kept",
    [
        ("這項補貼主要是給單身青年，每月補貼 2,880 元。", "這項補貼主要是給單身青年"),
        ("上限六萬一千一百三十七元，每月補貼 2,880 元。", "上限六萬一千一百三十七元"),
        ("第三級上限 2,400 元，每月補貼 2,880 元，除非另有規定。", "除非另有規定"),
        ("居家喘息單日上限 10 小時，每月可補助 2,880 元。", "居家喘息單日上限 10 小時"),
        ("可以繼續領補貼，除非搬離原租屋處，每月補貼 2,880 元。", "可以繼續領補貼，除非搬離原租屋處"),
        ("租屋族都可以申請，只要家裡沒有人有自有住宅，所以你符合申請資格。", "租屋族都可以申請，只要家裡沒有人有自有住宅"),
        ("你是否符合申請資格，要看家庭年所得、不動產價值和租約內容。", "要看家庭年所得、不動產價值和租約內容"),
        ("你可領多少要看級別，第二級上限 4,000 元，第三級 2,400 元。", "第二級上限 4,000 元，第三級 2,400 元"),
        ("你能不能領，要看家庭年所得和租約內容。", "要看家庭年所得和租約內容"),
        ("你可領的金額依級別而定，第二級 4,000 元，第三級 2,400 元。", "第二級 4,000 元，第三級 2,400 元"),
        ("第三級上限 2,400 元，若加碼 1.2 倍為 2,880 元。", "第三級上限 2,400 元"),  # 這個「若」有自己的結論，不是在管前面
        ("第三級上限 2,400 元，如果是單身青年可領 2,880 元。", "第三級上限 2,400 元"),
        ("第三級上限 2,400 元，只要年收入低於 18,618 元，就可以申請。", "第三級上限 2,400 元"),  # 「就」表示條件管的是後面
    ],
)
def test_不是條件的話照樣留著(answer, kept):
    assert kept in _run([answer], [*LAW, SOURCES[0]])


def test_條件還有別的結論時只拿掉算出來的那一個():
    out = _run(["如果你是單身青年，加碼 1.2 倍，每月補貼 2,880 元。"])
    assert "如果你是單身青年，加碼 1.2 倍" in out and "2,880" not in out


def test_日誌只寫找不到出處的數字有幾個(caplog):
    from app.chat.verify import log_ungrounded
    assert log_ungrounded("你的月薪 38,765 元。", LAW_SOURCES)
    assert "1 個" in caplog.text
    assert "38765" not in caplog.text.replace(",", "")
