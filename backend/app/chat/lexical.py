"""中文 BM25 稀疏向量：與向量檢索並用，補足「字面要對上」的查詢。

嵌入模型擅長語意相近，但法規問答常卡在特定用詞（「不得記載」「公益出租人」「GA05」）；
BM25 對這類字面比對較穩。Qdrant 內建的 BM25 以空白斷詞，對中文幾乎無效
（MIRACL-zh 的 Recall@10 只有 0.05%，https://github.com/qdrant/qdrant/issues/8014），
所以在這裡自己斷詞：單字加雙字（兩個相鄰字）——只用雙字時單字查詢會找不到、
只用單字時排序會被無關的同字文件搶走，兩者並用召回與排序都好
（https://github.com/deepset-ai/haystack/issues/12867）。

詞頻套 BM25 的飽和公式；IDF 交給 Qdrant 的 IDF 修正在伺服器端依整個 collection 計算
（https://qdrant.tech/blog/qdrant-1.10.x/）。詞以雜湊轉成索引，不需要維護詞彙表。
"""

from __future__ import annotations

import re
import zlib
from collections import Counter

from app.chat.cite_check import normalize

_WORD = re.compile(r"\w")
K1 = 1.2
B = 0.75


def tokens(text: str) -> list[str]:
    chars = _WORD.findall(normalize(text).lower())
    return chars + [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]


def _index(token: str) -> int:
    return zlib.crc32(token.encode("utf-8")) & 0x7FFFFFFF


def _sparse(weights: dict[int, float]) -> tuple[list[int], list[float]]:
    items = sorted(weights.items())
    return [i for i, _ in items], [w for _, w in items]


def encode_documents(texts: list[str]) -> list[tuple[list[int], list[float]]]:
    """文件端：BM25 詞頻權重（依文件長度正規化）。"""
    counts = [Counter(tokens(t)) for t in texts]
    lengths = [sum(c.values()) for c in counts]
    avg = (sum(lengths) / len(lengths)) if lengths else 1.0
    out = []
    for c, length in zip(counts, lengths, strict=True):
        norm = K1 * (1 - B + B * length / avg)
        weights: dict[int, float] = {}
        for tok, tf in c.items():
            idx = _index(tok)
            weights[idx] = weights.get(idx, 0.0) + tf * (K1 + 1) / (tf + norm)
        out.append(_sparse(weights))
    return out


def encode_query(text: str) -> tuple[list[int], list[float]]:
    """查詢端：每個詞權重 1，分數由文件端權重與 IDF 決定。"""
    return _sparse({_index(tok): 1.0 for tok in set(tokens(text))})
