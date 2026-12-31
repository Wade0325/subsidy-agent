"""RAG 檢索測試（使用 mock 嵌入/重排，建入暫時的 Qdrant 本地庫）。"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("QDRANT_PATH", tempfile.mkdtemp(prefix="qdrant_test_"))

import pytest  # noqa: E402

from app.chat.embed import get_embedder  # noqa: E402
from app.chat.parse import build_chunks  # noqa: E402
from app.chat.retrieve import retrieve  # noqa: E402
from app.chat.store import MAX_PER_ARTICLE, build_collection, get_client, scroll_by_ref  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _index():
    chunks = build_chunks()
    embeddings = get_embedder().embed([c.text for c in chunks])
    build_collection(get_client(), chunks, embeddings)
    yield


def test_chunks_built_from_all_laws():
    chunks = build_chunks()
    assert len(chunks) > 100
    names = {c.law_name for c in chunks}
    assert "土地法" in names and "民法（債編·租賃）" in names


def test_deposit_query_hits_two_months_rule():
    hits = retrieve("押金最多可以收幾個月", n=5)
    assert hits
    text = " ".join(h.chunk.text for h in hits)
    assert "二個月" in text  # 土地法99/租賃條例7/定型化契約 皆規範二個月


def test_results_carry_source_and_metadata():
    hits = retrieve("租金補貼申請資格", n=3)
    assert hits
    for h in hits:
        assert h.chunk.source_url.startswith("http")
        assert h.chunk.law_name and h.chunk.ref


def test_ranked_by_descending_score():
    hits = retrieve("租賃契約 修繕", n=5)
    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_低於相關性門檻一律過濾(monkeypatch):
    """離題問題防護：重排分數全低於門檻時回空，不硬湊 top-n。"""

    class GarbageReranker:
        name = "stub-garbage"

        def rerank(self, query, docs):
            return [1.7e-05] * len(docs)  # 真模型對無關文本的典型分數

    monkeypatch.setattr("app.chat.retrieve.get_reranker", lambda: GarbageReranker())
    assert retrieve("python跟java的差異?") == []


def test_門檻可由環境變數調整(monkeypatch):
    class FixedReranker:
        name = "stub-fixed"

        def rerank(self, query, docs):
            return [0.5] * len(docs)

    monkeypatch.setattr("app.chat.retrieve.get_reranker", lambda: FixedReranker())
    monkeypatch.setenv("RENT_RERANK_MIN_SCORE", "0.9")
    assert retrieve("押金上限") == []  # 門檻拉高到 0.9 → 0.5 全被濾掉
    monkeypatch.setenv("RENT_RERANK_MIN_SCORE", "0.1")
    assert retrieve("押金上限")  # 門檻降回 → 有結果


def test_附表語料涵蓋加碼與級距_bug回歸_65歲弱勢加碼答不出():
    """附表一/四/五 必須在語料中，否則「弱勢加碼多少」「各縣市補多少」類問題
    會因語料不含答案而由 LLM 拼湊出錯誤回答。"""
    chunks = build_chunks()
    tables = {
        c.ref: c.text
        for c in chunks
        if c.ref.startswith("附表") and c.law_name == "三百億元中央擴大租金補貼專案計畫作業規定"
    }  # 長照給付辦法也有附表五，須以法規名區分
    assert set(tables) >= {"附表一", "附表四", "附表五"}
    assert "社會弱勢：一點二倍" in tables["附表五"]
    assert "擇高補貼" in tables["附表五"]
    assert "未具有經濟或社會弱勢身分者" in tables["附表四"]  # 第三級條件
    assert "八千元" in tables["附表四"]  # 臺北市第一級


def test_主題過濾只回傳該主題語料():
    ltc_hits = retrieve("長照 3.0 服務 對象", topic="ltc")
    assert ltc_hits and all(h.chunk.topic == "ltc" for h in ltc_hits)
    rent_hits = retrieve("押金 上限 個月", topic="rent")
    assert rent_hits and all(h.chunk.topic == "rent" for h in rent_hits)
    career_hits = retrieve("失業給付 請領 資格", topic="career")
    assert career_hits and all(h.chunk.topic == "career" for h in career_hits)


def test_chunk長度不超過上限():
    from app.chat.parse import MAX_CHUNK_CHARS

    chunks = build_chunks()
    oversized = [(c.law_name, c.ref, len(c.text)) for c in chunks if len(c.text) > MAX_CHUNK_CHARS]
    assert not oversized, f"超長 chunk 會打爆重排服務：{oversized[:5]}"


def test_列點清單合併不拆散():
    # 核定本「八大目標」清單須在同一 chunk（拆成八個迷你塊誰也檢索不全）
    chunks = build_chunks("ltc")
    assert any("營造共生社區" in c.text and "發展人力專業" in c.text for c in chunks)


def test_重建索引可沿用本文未變段落的向量():
    """GPU 主機大量嵌入時曾多次失去回應：只改切法、網址或 BM25 時沿用既有向量。"""
    from ingest.build_index import existing_vectors

    vectors = existing_vectors(get_client())
    chunks = build_chunks()
    assert all(c.text in vectors for c in chunks)
    assert len({len(v) for v in vectors.values()}) == 1


@pytest.mark.parametrize(("question", "topic", "refs"), [
    ("第四條的規定是什麼", "career", {"第4條"}),
    ("第四條和第五條的規定是什麼", "career", {"第4條", "第5條"}),
    ("第四條的規定是什麼", None, {"第4條"}),
])
def test_每一部法規的那一條都取出來(question, topic, refs):
    """曾經總共只取前幾段：收的法規越多，登記在後面的那幾部越取不到。"""
    wanted = {(c.law_name, c.ref) for c in build_chunks(topic) if c.ref.split("·")[0] in refs}
    assert len(wanted) > 8
    found = scroll_by_ref(get_client(), question, topic)
    assert {(c.law_name, c.ref) for c in found} == wanted


@pytest.mark.parametrize(("question", "topic", "wanted"), [
    ("身心障礙者權益保障法第四十三條在講什麼", "career", {("身心障礙者權益保障法", "第43條")}),
    ("就業保險法第十九條之一的眷屬加給", "career", {("就業保險法", "第19-1條")}),
    ("促進新住民就業補助作業要點第三點", "career", {("促進新住民就業補助作業要點", "第二點至第四點")}),
    ("長期照顧服務申請及給付辦法附表二", "ltc", {("長期照顧服務申請及給付辦法附表", "附表二")}),
    # 一部寫全名、另一部寫簡稱
    ("民法第450條和租賃專法第11條", "rent",
     {("民法（債編·租賃）", "第450條"), ("租賃住宅市場發展及管理條例", "第11條")}),
    ("參加產業新尖兵計畫期間，就保法第16條的失業給付還能領嗎", "career", {("就業保險法", "第16條")}),
])
def test_條號怎麼寫都取得到那一條(question, topic, wanted):
    found = scroll_by_ref(get_client(), question, topic)
    assert wanted <= {(c.law_name, c.ref.split("·")[0]) for c in found}


def test_很長的附表只取前面幾段():
    whole = [c for c in build_chunks("ltc") if c.ref.split("·")[0] == "附表四"]
    assert len(whole) > MAX_PER_ARTICLE
    assert len(scroll_by_ref(get_client(), "附表四有哪些服務", "ltc")) == MAX_PER_ARTICLE
