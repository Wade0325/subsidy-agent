"""瀏覽器測試與錄影比對用的 app：真的後端，LLM 換成假的（tests/support/fake_llm.py），法規索引建在暫存資料夾。

不讀 backend/.env，也不連嵌入、重排與 Qdrant 服務，所以不會用到使用者的金鑰，也不會碰到正在用的向量庫。
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import MutableMapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 夠看到「思考中」與逐字出現的畫面，又不拖慢測試
LLM_DELAY = 0.4
LLM_CHUNK_DELAY = 0.02

SETTINGS = ("RENT_", "QDRANT_", "DASHSCOPE_")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tools.recording_app",
                                     description="瀏覽器測試與錄影比對用的 app（真的後端＋假的 LLM）")
    parser.add_argument("--repo", default=str(ROOT), help="要啟動的 checkout（repo 根目錄）；預設是這一份")
    parser.add_argument("--port", required=True, type=int, help="只綁 127.0.0.1 的埠")
    parser.add_argument("--data", required=True, help="不存在或空的暫存資料夾，法規索引只寫在這裡")
    parser.add_argument("--static", help="建置好的前端（vite build 的輸出）；預設是 <repo>/frontend/dist，沒有就只有 API")
    parser.add_argument("--chat-mode", choices=("rag", "fullcontext"), default="rag", help="問答模式；預設 rag")
    return parser.parse_args(argv)


def check_data_dir(path: Path) -> None:
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise SystemExit(f"--data 要是不存在或空的資料夾，以免動到真的資料：{path}")


def configure_environment(environ: MutableMapping[str, str], data: Path, llm: dict[str, str], chat_mode: str) -> None:
    for name in [key for key in environ if key.startswith(SETTINGS)]:
        del environ[name]
    environ.update(llm)
    environ["QDRANT_PATH"] = str(data / "qdrant_data")
    environ["RENT_CHAT_MODE"] = chat_mode
    environ["RENT_RATE_LIMIT"] = "1000"
    environ["RENT_LOG_LEVEL"] = "WARNING"


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    repo = Path(args.repo).resolve()
    data = Path(args.data).resolve()
    check_data_dir(data)
    data.mkdir(parents=True, exist_ok=True)

    # 假的 LLM 一律用這份 checkout 的：錄影比對時兩邊才會收到同樣的回答，改前的版本也可能還沒有它
    sys.path.insert(0, str(ROOT))
    from tests.support.fake_llm import FakeLLM

    llm = FakeLLM(LLM_DELAY, LLM_CHUNK_DELAY).start()
    configure_environment(os.environ, data, llm.environ(), args.chat_mode)
    sys.path.insert(0, str(repo / "backend"))
    os.chdir(repo / "backend")

    logging.getLogger("rent").setLevel(logging.WARNING)  # 建索引時還沒有人讀 RENT_LOG_LEVEL

    from app import envfile
    envfile.ENV_PATH = data / "no-env-file"

    from app.chat import store
    from ingest import build_index
    build_index.main()
    store._client = None  # 建庫程式結束時關掉了連線，伺服器要開新的

    import uvicorn
    from app.main import app
    from fastapi.staticfiles import StaticFiles

    if args.static:
        app.router.routes[:] = [route for route in app.router.routes if getattr(route, "name", None) != "frontend"]
        app.mount("/", StaticFiles(directory=Path(args.static).resolve(), html=True), name="frontend")
    # 瀏覽器測試（frontend/playwright.config.ts）等 uvicorn 印出「Uvicorn running on」才開始，所以要留 info
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info", access_log=False)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
