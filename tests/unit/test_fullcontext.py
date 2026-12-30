"""全語料直塞模式測試（不打真 API）。語料按主題分包：rent／ltc／career。"""

from __future__ import annotations

from app.chat.citations import build, parse_marks
from app.chat.fullcontext import _corpus, corpus_chunks, corpus_sources
from app.chat.guard import RENT_PRECEDENCE_RULE, SYSTEM_PROMPT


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
    # 每個句段前標 [n.k]，模型據此寫引用；編號與 [來源 n] 一致
    assert "\n[1.1] " in system and f"\n[{len(chunks)}.1] " in system
    assert "《土地法》" in system and "《住宅法》" in system
    # 名詞定義來源：「怎樣算特殊境遇家庭」須能引用其第4條認定標準
    assert "《特殊境遇家庭扶助條例》" in system
    assert system.startswith("你是台灣「補貼查詢助手」")  # 規則在前、語料在後


# 各主題的代表性法規（滲漏檢查用）與規則區應出現的範圍句；新增主題時各加一筆
_TOPIC_SIGNATURES: dict[str, set[str]] = {
    "rent": {"土地法", "三百億元中央擴大租金補貼專案計畫作業規定"},
    "ltc": {"長照十年計畫3.0 政策總覽", "長期照顧十年計畫3.0核定本", "長期照顧服務法"},
    "career": {
        "產業新尖兵計畫", "失業青年職前訓練獎勵要點", "就業保險法",
        "失業給付與就保給付（勞保局彙整）", "勞工保險投保薪資分級表（115年適用）",
    },
}
_TOPIC_SCOPE_PHRASES = {
    "rent": "租金補貼與租屋法規",
    "ltc": "長照十年計畫3.0與長期照顧法規",
    "career": "產業新尖兵計畫與失業給付",
}


def test_主題語料互不滲漏():
    """各主題包須含自己的代表法規，且不得混入其他主題的——跨主題干擾是 context rot 主因。"""
    law_sets = {t: {c.law_name for c in corpus_chunks(t)} for t in _TOPIC_SIGNATURES}
    for topic, signature in _TOPIC_SIGNATURES.items():
        assert signature <= law_sets[topic], f"{topic} 包缺代表法規"
        for other in _TOPIC_SIGNATURES.keys() - {topic}:
            leaked = signature & law_sets[other]
            assert not leaked, f"{topic} 的法規滲漏進 {other} 包：{leaked}"
    # 各主題規則只提自己的範圍
    for topic, phrase in _TOPIC_SCOPE_PHRASES.items():
        _, system = _corpus(topic)
        assert phrase in system.split("【法規全文】")[0]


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


def test_兩種問答模式都寫明受理申請公告優先於作業規定():
    """作業規定第七點寫依評點排序，116 年公告寫「尚不需進行評點程序」，兩段都在語料裡：
    提示要講清楚以哪一份為準，不然模型會照作業規定答成要評點。"""
    _, system = _corpus("rent")
    rules, corpus = system.split("\n\n【法規全文】\n", 1)
    assert "依評點" in corpus and "尚不需進行評點程序" in corpus
    assert "公告對該年度案件另有規定時，依公告" in RENT_PRECEDENCE_RULE
    assert RENT_PRECEDENCE_RULE in rules  # 全語料模式
    assert RENT_PRECEDENCE_RULE in SYSTEM_PROMPT  # 檢索模式
    assert "一律以《三百億元" not in rules


def test_引用對應回全語料來源與句段():
    sources = corpus_sources()
    total = len(sources)
    answer = f"押金上限二個月 [3.1]【12.1】，另見 [3.1] 與 [來源 7]；[0.1] 與 [{total + 1}.1] 無效。"
    rewritten, cited = build(answer, parse_marks(answer), sources)
    # 依首次出現順序重編為 1..m、去重、越界刪除；只寫來源的標記保留為 [m]
    assert [c.law_name + c.ref for c in cited] == [
        sources[n].law_name + sources[n].ref for n in (3, 12, 7)
    ]
    assert rewritten.startswith("押金上限二個月 [1.1][2.1]，另見 [1.1] 與 [3]；")
    assert "無效。" in rewritten and "[0.1]" not in rewritten
    first = cited[0]
    seg = first.segments[0]
    assert first.text[seg.start:seg.end] == first.text[seg.start:seg.end].strip()


def test_引用依主題語料對應():
    ltc = corpus_sources("ltc")
    _, cited = build("長照3.0 [1.1]。", parse_marks("長照3.0 [1.1]。"), ltc)
    assert cited and cited[0].law_name == ltc[1].law_name and cited[0].ref == ltc[1].ref


def test_無引用回空():
    assert build("查無相關規定。", parse_marks("查無相關規定。"), corpus_sources()) == ("查無相關規定。", [])
