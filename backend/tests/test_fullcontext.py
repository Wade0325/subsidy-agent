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
    assert system.startswith("你是台灣「租金補貼」查詢助手")  # 規則在前、語料在後


def test_引用解析_順序去重與無效編號():
    total = len(corpus_chunks())
    answer = f"押金上限二個月 [3]【12】，另見 [3] 與 [來源 7]；[0] 與 [{total + 1}] 無效。"
    cited = cited_chunks(answer)
    assert [n for n, _ in cited] == [3, 12, 7]  # 首次出現順序、去重、越界忽略
    chunks = corpus_chunks()
    assert cited[0][1] is chunks[2]  # n 為 1-indexed


def test_無引用回空():
    assert cited_chunks("查無相關規定。") == []
