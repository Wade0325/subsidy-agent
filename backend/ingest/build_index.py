"""建庫：解析 reference/ 法規 → 切塊 → 嵌入 → 存入 Qdrant（向量＋中文 BM25 稀疏向量）。

離線執行；請於後端 server 未啟動時執行（本地 Qdrant 為檔案鎖單例）。
未設 RENT_EMBED_URL 時會用 mock 嵌入，建出來的庫只有詞彙相似度。

預設沿用既有索引中「段落文字完全相同」者的向量，只嵌入新增或改過的段落：遠端 GPU
主機在大量嵌入時曾多次失去回應，只改切法、網址或 BM25 時不必整包重算。換嵌入模型
或要整包重算時加 --full。

加 -v 可看逐塊 DEBUG log（每塊的 ref、字數、開頭預覽、合併與細分過程）。
"""

from __future__ import annotations

import logging
import sys
from collections import Counter

from app.chat.embed import get_embedder
from app.chat.parse import build_chunks
from app.chat.store import COLLECTION, SPARSE, build_collection, get_client
from app.envfile import load_env


def existing_vectors(client) -> dict[str, list[float]]:
    """既有索引的「段落文字 → 向量」；沒有索引時回空。"""
    if not client.collection_exists(COLLECTION):
        return {}
    vectors: dict[str, list[float]] = {}
    offset = None
    while True:
        points, offset = client.scroll(
            COLLECTION, limit=256, offset=offset, with_payload=["text"], with_vectors=True
        )
        for p in points:
            dense = p.vector.get("") if isinstance(p.vector, dict) else p.vector
            if dense:
                vectors[p.payload["text"]] = dense
        if offset is None:
            return vectors


def main() -> None:
    logging.basicConfig(
        level=logging.DEBUG if "-v" in sys.argv else logging.INFO,
        format="%(levelname)s %(name)s｜%(message)s",
    )
    load_env()  # 讀 backend/.env（RENT_EMBED_URL 等）
    chunks = build_chunks()
    print(f"\n切出 {len(chunks)} 個 chunk")
    for name, count in Counter(c.law_name for c in chunks).items():
        print(f"  - {name}: {count}")

    embedder = get_embedder()
    print(f"嵌入模型：{embedder.name}")
    client = get_client()
    cached = {} if "--full" in sys.argv else existing_vectors(client)
    todo = list(dict.fromkeys(c.text for c in chunks if c.text not in cached))
    print(f"沿用既有向量 {len(chunks) - len(todo)} 段，需要嵌入 {len(todo)} 段")
    fresh = dict(zip(todo, embedder.embed(todo), strict=True)) if todo else {}
    embeddings = [cached.get(c.text) or fresh[c.text] for c in chunks]
    if len({len(v) for v in embeddings}) != 1:
        raise SystemExit("沿用的向量與新嵌入的維度不同（換過嵌入模型？）：請加 --full 整包重算")

    build_collection(client, chunks, embeddings)
    print(f"已建入 Qdrant（collection=rent_laws, dim={len(embeddings[0])}）")

    # 讀回驗證：直接印出 Qdrant 實際儲存的紀錄（每點＝向量＋Chunk 全欄位 payload）
    print("\n--- 入庫讀回抽樣（Qdrant 實際儲存的內容）---")
    points, _ = client.scroll(COLLECTION, limit=2, with_payload=True, with_vectors=True)
    for p in points:
        print(f"point id={p.id}")
        dense, sparse = p.vector[""], p.vector[SPARSE]
        print(f"  vector：{len(dense)} 維，前 4 維 {[round(x, 4) for x in dense[:4]]}…")
        print(f"  BM25 稀疏向量：{len(sparse.indices)} 個詞")
        for key, value in p.payload.items():
            text = str(value)
            print(f"  payload.{key} = {text[:60]}{'…' if len(text) > 60 else ''}")
    client.close()


if __name__ == "__main__":
    main()
