"""瀏覽器測試與錄影比對用的 app（tools/recording_app.py）不能碰到使用者的金鑰、服務與資料。"""

import pytest

from tools import recording_app


def test_drops_the_users_keys_and_services(tmp_path):
    environ = {
        "PATH": "x", "DASHSCOPE_API_KEY": "secret", "RENT_LLM_API_KEY": "secret",
        "RENT_EMBED_URL": "http://gpu:8080", "QDRANT_URL": "http://qdrant:6333", "RENT_RAG_AGENTIC": "1",
    }
    recording_app.configure_environment(environ, tmp_path, {"RENT_LLM_API_KEY": "fake"}, "rag")
    assert environ == {
        "PATH": "x", "RENT_LLM_API_KEY": "fake", "QDRANT_PATH": str(tmp_path / "qdrant_data"),
        "RENT_CHAT_MODE": "rag", "RENT_RATE_LIMIT": "1000", "RENT_LOG_LEVEL": "WARNING",
    }


def test_refuses_a_folder_that_has_something_in_it(tmp_path):
    recording_app.check_data_dir(tmp_path)
    recording_app.check_data_dir(tmp_path / "new")
    (tmp_path / "qdrant_data").mkdir()
    with pytest.raises(SystemExit, match="--data"):
        recording_app.check_data_dir(tmp_path)


def test_refuses_a_file(tmp_path):
    (tmp_path / "x").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="--data"):
        recording_app.check_data_dir(tmp_path / "x")
