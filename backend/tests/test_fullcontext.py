"""全語料直塞模式測試（不打真 API）。語料按主題分包：rent／ltc／career。"""

from __future__ import annotations

from app.chat.fullcontext import _corpus, cited_chunks, corpus_chunks


def test_語料提示確定性組裝():
    """同主題 system 前綴必須跨呼叫位元組級相同（隱式 context cache 的命中前提）。"""
    for topic in ("rent", "ltc", "career"):
        chunks_a, system_a = _corpus(topic)
        _corpus.cache_clear()
        chunks_b, system_b = _corpus(topic)
        assert system_a == system_b
        assert len(chunks_a) == len(chunks_b) > 50


def test_租補主題語料提示含來源編號與法規名():
    chunks, system = _corpus("rent")
    assert "[來源 1]" in system
    assert f"[來源 {len(chunks)}]" in system
    assert "《土地法》" in system and "《住宅法》" in system
    # 名詞定義來源：「怎樣算特殊境遇家庭」須能引用其第4條認定標準
    assert "《特殊境遇家庭扶助條例》" in system
    assert system.startswith("你是台灣「補貼查詢助手」")  # 規則在前、語料在後


def test_主題語料互不滲漏():
    """rent 包不得含長照文件、ltc 包不得含租屋法規——跨主題干擾是 context rot 主因。"""
    rent_laws = {c.law_name for c in corpus_chunks("rent")}
    ltc_laws = {c.law_name for c in corpus_chunks("ltc")}
    assert "長期照顧服務法" not in rent_laws
    assert "長期照顧十年計畫3.0核定本" not in rent_laws
    assert "土地法" not in ltc_laws
    assert "三百億元中央擴大租金補貼專案計畫作業規定" not in ltc_laws
    career_laws = {c.law_name for c in corpus_chunks("career")}
    assert "就業保險法" not in rent_laws and "就業保險法" not in ltc_laws
    assert "產業新尖兵計畫" not in rent_laws and "產業新尖兵計畫" not in ltc_laws
    assert "土地法" not in career_laws and "長期照顧服務法" not in career_laws
    # ltc 包內容齊備
    assert {"長照十年計畫3.0 政策總覽", "長期照顧十年計畫3.0核定本", "長期照顧服務法"} <= ltc_laws
    # career 包內容齊備（計畫本文＋獎勵金要點＋就保法系列＋勞保局實務彙整）
    assert {
        "產業新尖兵計畫", "失業青年職前訓練獎勵要點", "就業保險法",
        "失業給付與就保給付（勞保局彙整）", "勞工保險投保薪資分級表（115年適用）",
    } <= career_laws
    # 各主題規則只提自己的範圍
    _, rent_system = _corpus("rent")
    _, ltc_system = _corpus("ltc")
    _, career_system = _corpus("career")
    assert "租金補貼與租屋法規" in rent_system.split("【法規全文】")[0]
    assert "長照十年計畫3.0與長期照顧法規" in ltc_system.split("【法規全文】")[0]
    assert "產業新尖兵計畫與失業給付" in career_system.split("【法規全文】")[0]


def test_career主題關鍵數字齊備():
    """職涯問答的高頻答案必須在語料內：缺了語料，模型只能答「查無相關規定」。"""
    corpus = "\n".join(c.text for c in corpus_chunks("career"))
    assert "十萬元" in corpus  # 產業新尖兵訓練費補助上限（計畫第八點）
    assert "八千元" in corpus and "九萬六千元" in corpus  # 學習獎勵金（獎勵要點第五點）
    assert "百分之六十" in corpus  # 失業給付 60%（就保法第16條）
    assert "九個月" in corpus  # 45歲以上/身障給付期間（就保法第16條）
    assert "45,800" in corpus  # 115年投保薪資上限（分級表第11級）


def test_career規則含修法草案警示():
    """就保法修正草案（等待期7日等）未三讀生效，主題規則須提醒模型勿當現行制度。"""
    _, career_system = _corpus("career")
    rules = career_system.split("\n\n【法規全文】\n", 1)[0]  # 規則內文本身含「以下【法規全文】…」字樣，須用完整分隔符
    assert "尚未生效" in rules and "等待期" in rules


def test_語料不含舊制來源():
    """舊制《住宅補貼作業規定》已被 300 億專案取代，須排除於語料之外；
    若未來誤加回（或新增其他非 current 來源），提示須自動帶〔舊制〕降級標記。"""
    chunks, system = _corpus("rent")
    assert all(c.status == "current" for c in chunks)
    assert all(c.law_name != "住宅補貼作業規定" for c in chunks)
    corpus_part = system.split("\n\n【法規全文】\n", 1)[1]  # 規則區的〔舊制〕約束文字不算
    assert "〔舊制〕" not in corpus_part
    assert "三百億元中央擴大租金補貼專案計畫作業規定》為準" in system  # 規則層防線仍在


def test_引用解析_順序去重與無效編號():
    total = len(corpus_chunks())
    answer = f"押金上限二個月 [3]【12】，另見 [3] 與 [來源 7]；[0] 與 [{total + 1}] 無效。"
    cited = cited_chunks(answer)
    assert [n for n, _ in cited] == [3, 12, 7]  # 首次出現順序、去重、越界忽略
    chunks = corpus_chunks()
    assert cited[0][1] is chunks[2]  # n 為 1-indexed


def test_引用解析_依主題語料對應():
    ltc = corpus_chunks("ltc")
    cited = cited_chunks("長照3.0自2026年實施 [1]。", "ltc")
    assert cited and cited[0][1] is ltc[0]


def test_無引用回空():
    assert cited_chunks("查無相關規定。") == []
