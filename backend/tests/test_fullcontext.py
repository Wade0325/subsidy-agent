"""全語料直塞模式測試（不打真 API）。"""

from __future__ import annotations

from app.chat.fullcontext import _corpus, cited_chunks, corpus_chunks


def test_語料提示確定性組裝():
    """system 前綴必須跨呼叫位元組級相同（隱式 context cache 的命中前提）。"""
    chunks_a, system_a = _corpus()
    _corpus.cache_clear()
    chunks_b, system_b = _corpus()
    assert system_a == system_b
    assert len(chunks_a) == len(chunks_b) > 100


def test_語料提示含來源編號與法規名():
    chunks, system = _corpus()
    assert "[來源 1]" in system
    assert f"[來源 {len(chunks)}]" in system
    assert "《土地法》" in system and "《住宅法》" in system
    # 名詞定義來源：「怎樣算特殊境遇家庭」須能引用其第4條認定標準
    assert "《特殊境遇家庭扶助條例》" in system
    assert system.startswith("你是台灣「補貼查詢助手」")  # 規則在前、語料在後
    # 長照 3.0 主題語料已納入
    assert "《長期照顧十年計畫3.0核定本》" in system and "《長期照顧服務法》" in system


def test_語料不含舊制來源():
    """舊制《住宅補貼作業規定》已被 300 億專案取代，須排除於語料之外；
    若未來誤加回（或新增其他非 current 來源），提示須自動帶〔舊制〕降級標記。"""
    chunks, system = _corpus()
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


def test_無引用回空():
    assert cited_chunks("查無相關規定。") == []
