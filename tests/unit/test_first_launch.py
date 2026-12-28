import json
import os
from pathlib import Path

import pytest

from tools import first_launch, release_assets
from tools.first_launch import Answer, Check, Launch
from tools.release import start

VERSION = "v0.1.1.106"


def _json(data: object, status: int = 200) -> Answer:
    return Answer(status, json.dumps(data).encode())


def _answers(**overrides: Answer) -> dict[str, Answer]:
    events = [{"type": "citations", "citations": [{"n": 1}]}, {"type": "delta", "text": "找到 1 則"},
              {"type": "done", "generated": False}]
    answers = {
        "health": _json({"ok": True}),
        "openapi": _json({"info": {"version": VERSION}}),
        "meta": _json({"counties": ["x"] * 22}),
        "estimate": _json({"estimated_amount": 3600}),
        "scan": _json({"results": [{"scheme_id": key, "estimated_amount": value}
                                   for key, value in first_launch.SCAN_AMOUNTS.items()]}),
        "chat": Answer(200, "\n".join(json.dumps(event, ensure_ascii=False) for event in events).encode()),
        "home": Answer(200, b'<html><div id="app"></div></html>'),
    }
    return {**answers, **overrides}


def _failed(checks: list[Check]) -> list[str]:
    return [check.name for check in checks if not check.ok]


class TestEndpoints:
    def test_all_pass(self):
        assert _failed(first_launch.endpoint_checks(_answers(), VERSION)) == []

    @pytest.mark.parametrize("override, name", [
        ({"health": _json({"ok": True}, 500)}, "health"),
        ({"openapi": _json({"info": {"version": "dev"}})}, "版本號是這一版"),
        ({"meta": _json({"counties": []})}, "縣市清單"),
        ({"estimate": _json({"estimated_amount": 5000})}, "試算金額"),
        ({"scan": _json({"results": []})}, "補助健檢的金額"),
        ({"chat": _json({"type": "done"})}, "問答：沒有金鑰時列出法規原文"),
        ({"home": Answer(404, b"")}, "首頁"),
        ({"home": Answer(None, b"ConnectionRefusedError")}, "首頁"),
    ])
    def test_each_wrong_answer_fails_its_own_check(self, override, name):
        assert _failed(first_launch.endpoint_checks(_answers(**override), VERSION)) == [name]

    def test_chat_cut_off_in_the_middle_fails(self):
        cut = Answer(200, b'{"type": "citations", "citations": [{"n": 1}]}\n{"type": "del')

        assert _failed(first_launch.endpoint_checks(_answers(chat=cut), VERSION)) == ["問答：沒有金鑰時列出法規原文"]


class TestLaunches:
    READY = f"{start.READY}http://127.0.0.1:8123"

    def _launch(self, text: str) -> Launch:
        launch = Launch("first")
        first_launch.read_console(launch, text)
        return launch

    def test_reads_what_the_launcher_prints(self):
        first = self._launch(f"{start.PROVISION_BANNER}\n{first_launch.INDEXING}\n{self.READY}\n")
        second = self._launch(f"{self.READY}\n")

        assert first.url == second.url == "http://127.0.0.1:8123"
        assert _failed(first_launch.launch_checks(first, second)) == []

    def test_installing_again_the_second_time_fails(self):
        first = self._launch(f"{start.PROVISION_BANNER}\n{first_launch.INDEXING}\n{self.READY}\n")

        assert _failed(first_launch.launch_checks(first, first)) == ["第二次啟動：沒有重新安裝或重建索引"]

    def test_never_ready_says_why(self):
        stopped, slow = Launch("first", seconds=3, exit_code=1), Launch("first", seconds=600, timed_out=True)

        assert first_launch.ready_text(stopped, 480) == "在第 3 秒結束了（代碼 1），還沒就緒"
        assert first_launch.ready_text(slow, 480) == "8 分鐘內沒有就緒，停掉了"

    def test_the_index_message_is_the_one_start_py_prints(self):
        source = Path(start.__file__).read_text(encoding="utf-8")

        assert f'print("{first_launch.INDEXING}"' in source


class TestEnvironment:
    def test_developer_settings_do_not_leak_in(self):
        env = first_launch.clean_env({
            "PATH": "a", "PYTHONPATH": "x", "VIRTUAL_ENV": "x", "PIP_INDEX_URL": "x", "RENT_LLM_API_KEY": "x",
            "DASHSCOPE_API_KEY": "x", "QDRANT_URL": "x", "HOME": "h"}, Path("py"))

        assert env == {"PATH": f"py{os.pathsep}a", "HOME": "h"}

    def test_starts_the_way_a_user_does(self):
        root = Path("subsidy-agent")

        assert first_launch.launch_command(root, 8001, "win32")[:3] == ["cmd", "/c", str(root / "start.bat")]
        assert first_launch.launch_command(root, 8001, "linux")[:2] == ["python3", str(root / "start.py")]


class TestSums:
    def test_matching_and_changed_package(self, tmp_path):
        package = tmp_path / f"subsidy-agent-{VERSION}.zip"
        package.write_bytes(b"PK")
        sums = release_assets.write_sums(tmp_path, [package.name])
        assert first_launch.sums_check(package, sums).ok

        package.write_bytes(b"changed")
        assert not first_launch.sums_check(package, sums).ok

    def test_package_missing_from_the_list(self, tmp_path):
        package = tmp_path / "x.zip"
        package.write_bytes(b"PK")
        sums = tmp_path / "SHA256SUMS"
        sums.write_text(f"{'0' * 64}  y.zip\n", encoding="ascii")

        assert first_launch.sums_check(package, sums).detail == "SHA256SUMS 沒有列出 x.zip"


def test_summary_counts_failures_and_keeps_the_table_in_one_piece():
    text = first_launch.summary_markdown(VERSION, [Check("甲", True, "a|b"), Check("乙", False, "一\n二")], ["事實"])

    assert "1 項沒過（共 2 項）" in text
    assert "| 甲 | 通過 | a\\|b |" in text
    assert "| 乙 | **沒過** | 一 二 |" in text
    assert "- 事實" in text


def test_package_name_must_match_the_version(tmp_path, capsys):
    with pytest.raises(SystemExit):
        first_launch.main([str(tmp_path / "other.zip"), VERSION, "--sums", "x", "--out", str(tmp_path)])
    assert f"應該是 subsidy-agent-{VERSION}.zip" in capsys.readouterr().err
