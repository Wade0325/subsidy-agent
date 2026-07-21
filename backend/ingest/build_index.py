"""建庫：解析 reference/ 法規 → 切塊 → 嵌入 → 存入 Qdrant。

離線執行；請於後端 server 未啟動時執行（本地 Qdrant 為檔案鎖單例）。
未設 RENT_EMBED_URL 時會用 mock 嵌入，建出來的庫只有詞彙相似度。
"""

from __future__ import annotations

from collections import Counter

from app.chat.embed import get_embedder
from app.chat.parse import build_chunks
from app.chat.store import build_collection, get_client
from app.envfile import load_env


def main() -> None:
    load_env()  # 讀 backend/.env（RENT_EMBED_URL 等）
    chunks = build_chunks()
    print(f"切出 {len(chunks)} 個 chunk")
    for name, count in Counter(c.law_name for c in chunks).items():
        print(f"  - {name}: {count}")

    embedder = get_embedder()
    print(f"嵌入模型：{embedder.name}")
    embeddings = embedder.embed([c.text for c in chunks])

    client = get_client()
    build_collection(client, chunks, embeddings)
    print(f"已建入 Qdrant（collection=rent_laws, dim={len(embeddings[0])}）")
    client.close()


if __name__ == "__main__":
    main()
