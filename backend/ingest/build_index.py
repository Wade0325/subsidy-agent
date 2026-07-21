"""建庫：解析 reference/ 法規 → 切塊 → 嵌入 → 存入 Qdrant。

離線執行；請於後端 server 未啟動時執行（本地 Qdrant 為檔案鎖單例）。
未設 RENT_EMBED_URL 時會用 mock 嵌入，建出來的庫只有詞彙相似度。

加 -v 可看逐塊 DEBUG log（每塊的 ref、字數、開頭預覽、合併與細分過程）。
"""

from __future__ import annotations

import logging
import sys
from collections import Counter

from app.chat.embed import get_embedder
from app.chat.parse import build_chunks
from app.chat.store import COLLECTION, build_collection, get_client
from app.envfile import load_env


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
    embeddings = embedder.embed([c.text for c in chunks])

    client = get_client()
    build_collection(client, chunks, embeddings)
    print(f"已建入 Qdrant（collection=rent_laws, dim={len(embeddings[0])}）")

    # 讀回驗證：直接印出 Qdrant 實際儲存的紀錄（每點＝向量＋Chunk 全欄位 payload）
    print("\n--- 入庫讀回抽樣（Qdrant 實際儲存的內容）---")
    points, _ = client.scroll(COLLECTION, limit=2, with_payload=True, with_vectors=True)
    for p in points:
        print(f"point id={p.id}")
        print(f"  vector：{len(p.vector)} 維，前 4 維 {[round(x, 4) for x in p.vector[:4]]}…")
        for key, value in p.payload.items():
            text = str(value)
            print(f"  payload.{key} = {text[:60]}{'…' if len(text) > 60 else ''}")
    client.close()


if __name__ == "__main__":
    main()
