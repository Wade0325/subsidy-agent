import re
import shutil
import socket
import sys
import threading
from pathlib import Path

import pytest

from app.envfile import load_env
from tools.release import start

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "subsidy-agent"
    for rel in start.NEEDED:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x\n", encoding="utf-8")
    (root / "backend" / "VERSION").write_text("v0.1.1.106\n", encoding="utf-8")
    return root


class Commands:
    """記下跑過的指令；建虛擬環境時放一個假的 python，建索引時建出向量庫的資料夾（連 Qdrant server 時沒有）。"""

    def __init__(self, root, fail=None, index_folder="qdrant_data"):
        self.root = root
        self.fail = fail
        self.index_folder = index_folder
        self.ran = []

    def __call__(self, cmd, cwd):
        step = "venv" if "venv" in cmd[1:] else "pip" if "pip" in cmd else "index"
        self.ran.append(step)
        if step == self.fail:
            return 1
        if step == "venv":
            start.venv_python(self.root).parent.mkdir(parents=True)
            start.venv_python(self.root).write_bytes(b"")
        if step == "index" and self.index_folder:
            (cwd / self.index_folder).mkdir(parents=True, exist_ok=True)
        return 0


class TestProvision:
    def test_first_time_installs_then_never_again(self, package, capsys):
        run = Commands(package)

        assert start.provision(package, run) and start.provision(package, run)
        assert run.ran == ["venv", "pip"]
        out = capsys.readouterr().out
        assert out.count(start.PROVISION_BANNER) == 1 and start.PROVISION_DONE in out

    def test_changed_requirements_install_again(self, package):
        run = Commands(package)
        start.provision(package, run)
        (package / "backend" / "requirements.txt").write_text("fastapi==1\n", encoding="utf-8")

        assert start.provision(package, run)
        assert run.ran == ["venv", "pip", "venv", "pip"]

    def test_interrupted_install_starts_over_next_time(self, package, capsys):
        assert not start.provision(package, Commands(package, fail="pip"))
        assert "執行環境安裝失敗（結束代碼 1）" in capsys.readouterr().out

        run = Commands(package)
        assert start.provision(package, run)
        assert run.ran == ["venv", "pip"]


class TestIndex:
    @pytest.fixture(autouse=True)
    def provisioned(self, package):
        start.provision(package, Commands(package))

    @pytest.mark.parametrize(("setting", "folder"), [
        ({}, "qdrant_data"),
        ({"QDRANT_PATH": "../elsewhere/index"}, "../elsewhere/index"),
        ({"QDRANT_URL": "http://127.0.0.1:6333"}, None),
    ])
    def test_built_once_wherever_the_index_is_kept(self, package, setting, folder):
        run = Commands(package, index_folder=folder)

        assert start.build_index(package, setting, run) and start.build_index(package, setting, run)
        assert run.ran == ["index"]

    @pytest.mark.parametrize(("setting", "folder"), [
        ({"QDRANT_PATH": "../elsewhere/index"}, "../elsewhere/index"),
        ({"QDRANT_URL": "http://127.0.0.1:6333"}, None),
    ])
    def test_built_again_after_moving_to_another_place(self, package, setting, folder):
        start.build_index(package, {}, Commands(package))

        run = Commands(package, index_folder=folder)
        assert start.build_index(package, setting, run)
        assert run.ran == ["index"]

    def test_built_again_after_the_folder_is_deleted(self, package):
        run = Commands(package)
        start.build_index(package, {}, run)
        shutil.rmtree(package / "backend" / "qdrant_data")

        assert start.build_index(package, {}, run)
        assert run.ran == ["index", "index"]

    @pytest.mark.parametrize("change", ["version", "embedding"])
    def test_rebuilt_when_it_no_longer_fits(self, package, change):
        run = Commands(package)
        start.build_index(package, {}, run)
        if change == "version":
            (package / "backend" / "VERSION").write_text("v0.1.2.120\n", encoding="utf-8")
        else:
            (package / "backend" / ".env").write_text("RENT_EMBED_URL=http://127.0.0.1:8080\n", encoding="utf-8")

        assert start.build_index(package, {}, run)
        assert run.ran == ["index", "index"]

    def test_failed_rebuild_is_not_mistaken_for_the_old_index(self, package, capsys):
        start.build_index(package, {}, Commands(package))
        (package / "backend" / ".env").write_text("RENT_EMBED_URL=http://127.0.0.1:8080\n", encoding="utf-8")
        assert not start.build_index(package, {}, Commands(package, fail="index"))
        assert "RENT_EMBED_URL" in capsys.readouterr().out
        (package / "backend" / ".env").unlink()

        run = Commands(package)
        assert start.build_index(package, {}, run)
        assert run.ran == ["index"]


@pytest.mark.parametrize("line", [
    "RENT_EMBED_URL=http://a:1", ' RENT_EMBED_URL = "http://a:1" ', "RENT_EMBED_URL='http://a:1'",
    "# RENT_EMBED_URL=http://a:1", "RENT_EMBED_URL=",
])
@pytest.mark.parametrize("environ", [{}, {"RENT_EMBED_URL": "http://b:2"}, {"RENT_EMBED_URL": ""}])
def test_reads_settings_the_way_the_backend_does(package, monkeypatch, line, environ):
    env_file = package / "backend" / ".env"
    env_file.write_text(f"{line}\n", encoding="utf-8")
    fake = dict(environ)
    monkeypatch.setattr("app.envfile.os.environ", fake)

    load_env(env_file)

    assert start.setting(package, "RENT_EMBED_URL", environ) == fake.get("RENT_EMBED_URL", "")


class TestPython:
    @pytest.mark.parametrize("version", [(3, 12), (3, 13), (3, 14)])
    def test_supported(self, version):
        assert start.python_problem(version) is None

    @pytest.mark.parametrize("version", [(3, 11), (3, 15), (4, 0)])
    def test_others_are_told_what_to_install(self, version):
        problem = start.python_problem(version)

        assert problem is not None
        assert f"目前是 {version[0]}.{version[1]}" in problem
        assert "https://www.python.org/downloads/latest/python3.14/" in problem

    def test_the_batch_file_and_the_readme_name_the_same_versions(self):
        low, high = (".".join(map(str, limit)) for limit in (start.MIN_PYTHON, start.MAX_PYTHON))
        batch = (ROOT / "tools" / "release" / "start.bat").read_text(encoding="ascii")
        tried = re.search(r"in \(([\d. ]+)\) do", batch)

        assert tried is not None
        assert tried[1].split() == [f"3.{minor}" for minor in range(start.MAX_PYTHON[1], start.MIN_PYTHON[1] - 1, -1)]
        assert f"Looking for Python {low} to {high}" in batch
        assert set(re.findall(r"python(3\.\d+)/", batch)) == {high}
        for readme in ("tools/release/README.txt", "README.md"):
            assert f"Python {start.PYTHON_RANGE}" in (ROOT / readme).read_text(encoding="utf-8"), readme


class TestMain:
    def test_incomplete_extraction_is_reported_before_anything_runs(self, package, capsys):
        (package / "reference" / "sources.yaml").unlink()

        assert start.main([], package) == 1
        assert "找不到 reference/sources.yaml，請確認 zip 已完整解壓" in capsys.readouterr().out
        assert not (package / ".venv").exists()

    def test_wrong_python_stops_first(self, package, monkeypatch, capsys):
        monkeypatch.setattr(start, "python_problem", lambda version: "請安裝 Python 3.14")

        assert start.main([], package) == 1
        assert capsys.readouterr().out == "請安裝 Python 3.14\n"

    def test_does_not_open_another_program_already_on_the_port(self, package, monkeypatch, capsys):
        # 舊版還開著時，問 /api/health 的會是舊版：看起來像就緒了，瀏覽器打開的卻是舊版
        monkeypatch.setattr(start, "python_problem", lambda version: None)
        monkeypatch.setattr(start, "provision", lambda root: pytest.fail("埠被占用時不該開始安裝"))
        with socket.create_server(("127.0.0.1", 0)) as other:
            port = other.getsockname()[1]

            assert start.main([str(port)], package) == 1

        assert f"埠 {port} 已經有程式在用" in capsys.readouterr().out


def test_server_only_listens_on_this_computer(package):
    command = start.server_command(package, 8001)

    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--port") + 1] == "8001"


def test_announces_once_the_server_answers(capsys, monkeypatch):
    opened = []
    monkeypatch.setattr(start.webbrowser, "open", opened.append)
    answers = iter([False, True])

    start.announce("http://127.0.0.1:8000", True, threading.Event(), ready=lambda url: next(answers))

    assert f"{start.READY}http://127.0.0.1:8000" in capsys.readouterr().out
    assert opened == ["http://127.0.0.1:8000"]


@pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 的視窗會等使用者按鍵")
def test_never_waits_for_a_key_without_a_window():
    # 標準輸入是 NUL 時 isatty() 也回 True；這時等按鍵會永遠停住
    import subprocess

    code = "from tools.release import start; start.pause(); print('done')"
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=30)

    assert done.stdout == "done\n"
