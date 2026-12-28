import logging
import urllib.error

import pytest
from app import logs
from app.calc import loader
from app.calc.schemes import loader as scheme_loader
from app.main import app  # noqa: F401 — 啟動時設定日誌
from pydantic import BaseModel


def _raised(error: Exception) -> Exception:
    try:
        raise error
    except Exception as exc:
        return exc


@pytest.fixture
def rent_logger():
    logger = logging.getLogger("rent")
    level = logger.level
    yield logger
    logger.setLevel(level)


@pytest.mark.parametrize("value, level", [("", logging.INFO), ("DEBUG", logging.DEBUG), ("debug", logging.DEBUG)])
def test_the_level_comes_from_the_environment(value, level, rent_logger, monkeypatch):
    monkeypatch.setenv("RENT_LOG_LEVEL", value)
    logs.setup()
    assert rent_logger.level == level


def test_an_error_shows_where_it_happened_but_not_its_message():
    # 例外的訊息常帶著填的內容，例如 float("38765 元") 與 Pydantic 的 input_value
    text = logs.failure(_raised(ValueError("could not convert string to float: '38765 元'")))
    assert text.startswith("ValueError（test_logs.py:")
    assert "38765" not in text


@pytest.mark.parametrize("error, reason", [
    (urllib.error.URLError("[WinError 10061] 目標電腦拒絕連線"), "拒絕連線"),
    (TimeoutError("timed out"), "timed out"),
])
def test_connection_errors_keep_the_reason(error, reason):
    # 嵌入、重排或 LLM 服務連不到時，要看得出原因
    assert reason in logs.failure(_raised(error))


def test_the_reason_is_found_inside_the_errors_around_it():
    # 連不到 Qdrant server 時，qdrant-client 與 httpx 包了三層；外層的訊息可能有填的內容
    def request():
        try:
            raise ConnectionRefusedError(10061, "目標電腦拒絕連線")
        except OSError as exc:
            raise RuntimeError("月薪 38765 元") from exc

    with pytest.raises(LookupError) as caught:
        try:
            request()
        except RuntimeError as exc:
            raise LookupError(exc)  # noqa: B904 — qdrant-client 也沒有寫 from
    text = logs.failure(caught.value)
    assert text.startswith("LookupError（test_logs.py:")
    assert "目標電腦拒絕連線" in text
    assert "38765" not in text


def test_errors_that_point_at_each_other_do_not_hang():
    first, second = ValueError("1"), ValueError("2")
    first.__cause__, second.__cause__ = second, first
    assert logs.failure(_raised(first)).startswith("ValueError（")


@pytest.mark.parametrize("read", [
    lambda: open(loader.RULES_DIR / "沒有這個檔.yaml"),
    lambda: loader.load_ruleset("0000-00-00"),
    lambda: scheme_loader.load_scheme_rules("沒有這個方案", BaseModel),
])
def test_a_missing_file_does_not_show_its_folder(read):
    # 完整的路徑裡有電腦的使用者名稱
    with pytest.raises(FileNotFoundError) as caught:
        read()
    text = logs.failure(caught.value)
    assert "：" in text  # 原因還是看得到
    for folder in (loader.RULES_DIR, scheme_loader.RULES_DIR):
        assert str(folder) not in text.replace("\\\\", "\\")


def test_the_server_reports_an_uncaught_error_without_its_message(caplog):
    # 沒接住的例外由 uvicorn 印，原本會連訊息一起印出來
    error = _raised(ValueError("壞掉了：我月薪 38765 元"))
    logging.getLogger("uvicorn.error").error("Exception in ASGI application\n", exc_info=error)
    assert "Exception in ASGI application：ValueError（test_logs.py:" in caplog.text
    assert "38765" not in caplog.text


def test_other_server_messages_are_left_alone(caplog):
    with caplog.at_level(logging.INFO, "uvicorn.error"):
        logging.getLogger("uvicorn.error").info("Uvicorn running on %s", "http://127.0.0.1:8000")
    assert "Uvicorn running on http://127.0.0.1:8000" in caplog.text
