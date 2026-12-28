"""日誌可以寫什麼。

視窗的訊息會被貼到公開的 Issue：填的內容在任何等級都不寫，提問與模型的輸出只寫在 DEBUG（ADR 0005）。
"""

from __future__ import annotations

import logging
import os
import traceback
from pathlib import Path

from pydantic import BaseModel

APP_DIR = Path(__file__).resolve().parent


def setup() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-5s | %(name)s | %(message)s",
    )
    logging.getLogger("rent").setLevel((os.environ.get("RENT_LOG_LEVEL") or "INFO").upper())
    logging.getLogger("uvicorn.error").addFilter(_without_exception_message)


def filled(payload: BaseModel) -> list[str]:
    """填了哪些欄位，只有名稱。"""
    return [name for name, value in payload.model_dump().items() if value is not None]


def failure(exc: BaseException) -> str:
    """例外的型別與發生的位置。

    訊息裡可能有填的內容（例如 Pydantic 的 input_value），只有系統與網路的錯誤才寫出來。
    """
    frames = traceback.extract_tb(exc.__traceback__)
    ours = [frame for frame in frames[:-1] if Path(frame.filename).is_relative_to(APP_DIR)]
    where = " → ".join(f"{Path(frame.filename).name}:{frame.lineno}" for frame in [*ours, *frames[-1:]])
    reason = f"：{exc}" if isinstance(exc, OSError) else ""
    return f"{type(exc).__name__}（{where}）{reason}"


def _without_exception_message(record: logging.LogRecord) -> bool:
    """沒接住的例外由 uvicorn 印，會連訊息一起印出來。"""
    if record.exc_info and record.exc_info[1]:
        record.msg = f"{record.getMessage().strip()}：{failure(record.exc_info[1])}"
        record.args = None
        record.exc_info = None
    return True
