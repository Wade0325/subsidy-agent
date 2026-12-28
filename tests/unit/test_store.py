"""向量庫連線（store.py）。"""

import time
from concurrent.futures import ThreadPoolExecutor

from app.chat import store


def test_concurrent_first_requests_share_one_client(monkeypatch):
    # 本地模式的資料夾有檔案鎖，開第二個連線會失敗
    created = []

    class SlowClient:
        def __init__(self, **_kwargs):
            time.sleep(0.05)
            created.append(self)

    monkeypatch.setattr(store, "QdrantClient", SlowClient)
    monkeypatch.setattr(store, "_client", None)

    with ThreadPoolExecutor(4) as pool:
        clients = list(pool.map(lambda _: store.get_client(), range(4)))

    assert clients == created * 4
