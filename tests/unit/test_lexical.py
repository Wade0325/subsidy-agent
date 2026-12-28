"""中文 BM25 稀疏向量（lexical.py）。"""

from __future__ import annotations

from app.chat.lexical import encode_documents, encode_query, tokens


def test_tokens_are_unigrams_plus_bigrams_after_normalization():
    toks = tokens("第十四條 不得記載")
    assert "不" in toks and "得" in toks  # 單字：單字查詢也找得到
    assert "不得" in toks and "記載" in toks  # 雙字：排序不被同字的無關文件搶走
    assert "14" in toks or "1" in toks  # 中文數字先轉成阿拉伯數字，查「14條」也對得上


def test_query_weights_are_uniform_and_deduplicated():
    indices, values = encode_query("不得 不得 記載")
    assert len(indices) == len(set(indices))
    assert set(values) == {1.0}


def test_document_weights_saturate_repeated_terms():
    (idx_once, w_once), (idx_many, w_many) = encode_documents(["租金補貼", "租金補貼租金補貼租金補貼租金補貼"])
    once = dict(zip(idx_once, w_once, strict=True))
    many = dict(zip(idx_many, w_many, strict=True))
    shared = set(once) & set(many)
    assert shared
    # 重複出現加分但會飽和：出現四次的權重不到出現一次的四倍
    assert all(many[i] < 4 * once[i] for i in shared)
