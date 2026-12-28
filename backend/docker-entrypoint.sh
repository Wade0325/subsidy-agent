#!/bin/sh
# 還沒有法規索引，或換了嵌入服務（向量維度不同）、改連 Qdrant server 時，先建索引再啟動
set -e

marker=qdrant_data/.built
state="embed=${RENT_EMBED_URL:-} qdrant=${QDRANT_URL:-}"
if [ "$(cat "$marker" 2>/dev/null || true)" != "$state" ]; then
  python -m ingest.build_index --full
  mkdir -p qdrant_data # 連 Qdrant server 時，建索引不會建這個資料夾
  echo "$state" > "$marker"
fi

exec "$@"
