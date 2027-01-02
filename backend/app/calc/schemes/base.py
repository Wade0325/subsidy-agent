"""方案掃描的共用底座。

- FieldSpec／collect_missing：各方案宣告必要欄位，缺欄收集成 MissingField。
- Citer：引用記錄器。各方案在「判定當下」記引用 key，結束時解析成
  EstimateCitation——不像舊 cite.py 回頭比對 reason 字串（文案一改引用就
  默默消失的坑）。QUOTES 的引句必須逐字存在於語料 chunk 原文，由
  tests/unit/test_scheme_cite.py 把關。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from app.chat.models import Chunk
from app.chat.parse import build_chunks
from app.schemas.calc_io import EstimateCitation
from app.schemas.profile import Profile
from app.schemas.scan_io import MissingField, SchemeResult

logger = logging.getLogger("rent.schemes")


@dataclass(frozen=True)
class FieldSpec:
    field: str  # Profile 欄位名
    label: str  # 前端顯示的短標籤
    hint: str | None = None


class Scheme(Protocol):
    """一個補助方案：宣告需要哪些欄位、依 Profile 評估三態結果。"""

    id: str
    name: str
    topic: str

    def required_fields(self, profile: Profile) -> list[FieldSpec]: ...

    def evaluate(self, profile: Profile) -> SchemeResult: ...


def collect_missing(profile: Profile, specs: list[FieldSpec]) -> list[MissingField]:
    """未填（None）的必要欄位 → MissingField 清單。"""
    return [
        MissingField(field=s.field, label=s.label, hint=s.hint)
        for s in specs
        if getattr(profile, s.field) is None
    ]


@lru_cache(maxsize=4)
def _topic_chunks(topic: str) -> tuple[Chunk, ...]:
    """依主題切塊語料（每主題只切一次；rent 另有 cite.py 自己的快取，互不影響）。"""
    return tuple(build_chunks(topic))


# key → (法規名, 條/附表 ref 前綴, 逐字引句)
Quote = tuple[str, str, str]


class Citer:
    """判定當下 add(key)，build() 時把 key 解析成帶原文與逐字引句的 EstimateCitation。

    chunk 定位：同法規名中「引句逐字存在」的塊，優先取 ref 符合前綴者
    （長附表會被切成「附表四·1」等子塊，故用前綴比對）。
    """

    def __init__(self, topic: str, quotes: dict[str, Quote]):
        self._topic = topic
        self._quotes = quotes
        self._keys: list[str] = []

    def add(self, key: str) -> None:
        if key not in self._keys:
            self._keys.append(key)

    def cite(self, key: str) -> str | None:
        """記下引用，並回傳那一句所在的官方網頁：試算步驟的「來源」點開就是依據的那一條。"""
        self.add(key)
        chunk = self._find(*self._quotes[key])
        return chunk.source_url if chunk else None

    def build(self) -> list[EstimateCitation]:
        citations: list[EstimateCitation] = []
        for key in self._keys:
            law_name, ref, quote = self._quotes[key]
            chunk = self._find(law_name, ref, quote)
            if chunk is None:
                # 語料改版可能讓引句消失：掃描不因此失敗，但要留下痕跡
                logger.warning("引用 %s 在《%s·%s》找不到逐字引句，略過", key, law_name, ref)
                continue
            citations.append(
                EstimateCitation(
                    n=len(citations) + 1,
                    law_name=chunk.law_name,
                    ref=chunk.ref,
                    url=chunk.source_url,
                    revised=chunk.revised,
                    text=chunk.text,
                    quote=quote,
                )
            )
        return citations

    def _find(self, law_name: str, ref: str, quote: str) -> Chunk | None:
        hits = [
            c
            for c in _topic_chunks(self._topic)
            if c.law_name == law_name and quote in c.text
        ]
        for c in hits:
            if c.ref.startswith(ref):
                return c
        return hits[0] if hits else None
