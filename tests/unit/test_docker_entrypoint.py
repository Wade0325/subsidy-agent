"""Docker 的啟動腳本什麼時候建索引。用假的 python 記下次數，不需要 Docker。"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "backend" / "docker-entrypoint.sh"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="沒有 sh")


@pytest.fixture
def start(tmp_path):
    """啟動一次容器：回傳這一次有沒有建索引。"""
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "python"
    fake.write_text('#!/bin/sh\necho "$@" >> builds.txt\n', encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    builds = tmp_path / "builds.txt"

    def run(**settings):
        builds.unlink(missing_ok=True)
        environ = {k: v for k, v in os.environ.items() if not k.startswith(("RENT_", "QDRANT_"))}
        environ["PATH"] = os.pathsep.join((str(tmp_path / "bin"), environ["PATH"]))
        done = subprocess.run(["sh", str(SCRIPT), "echo", "started"], cwd=tmp_path, env={**environ, **settings},
                              capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        assert (done.returncode, done.stdout) == (0, "started\n"), done.stderr
        return builds.is_file()

    return run


def test_builds_the_index_only_the_first_time(start):
    assert start() is True
    assert start() is False


@pytest.mark.parametrize("setting", [
    {"RENT_EMBED_URL": "http://127.0.0.1:8080"},
    {"QDRANT_URL": "http://127.0.0.1:6333"},
])
def test_builds_again_when_the_index_no_longer_fits(start, setting):
    start()

    assert start(**setting) is True
    assert start(**setting) is False
