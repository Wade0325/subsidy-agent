import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def check(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "subsidy_tools_check", ROOT / "tools" / "check.py")
    module = importlib.util.module_from_spec(spec)
    # dataclass 解析字串型別註記時，要在 sys.modules 找得到模組
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def _fake(check, tmp_path, name, code=0):
    log = tmp_path / "ran.txt"
    script = (f"open({str(log)!r}, 'a', encoding='utf-8').write({name!r}); "
              f"raise SystemExit({code})")
    return check.Check(name, (sys.executable, "-c", script), tmp_path)


def _ran(tmp_path):
    log = tmp_path / "ran.txt"
    return log.read_text(encoding="utf-8") if log.exists() else ""


def test_checks_are_uploads_lint_typecheck_test_ratchet_in_order(check):
    assert [c.name for c in check.CHECKS] == [
        "folders", "personal-data", "ruff", "basedpyright", "pytest", "eslint", "tsc", "vitest", "playwright",
        "ratchet"]


def test_python_checks_use_running_interpreter_from_repo_root(check):
    by_name = {c.name: c for c in check.CHECKS}
    for name in ("folders", "personal-data", "ruff", "basedpyright", "pytest", "ratchet"):
        assert by_name[name].cmd[0] == sys.executable
        assert by_name[name].cwd == ROOT
    assert by_name["eslint"].cwd == ROOT / "frontend"
    assert by_name["tsc"].cwd == ROOT / "frontend"


def test_vitest_runs_once_with_node_from_frontend(check):
    # 不加 run 時，vitest 在終端機裡會進監看模式，check.py 就停不下來
    vitest = {c.name: c for c in check.CHECKS}["vitest"]
    assert vitest.cmd[0] == "node"
    assert vitest.cmd[-1] == "run"
    assert vitest.cwd == ROOT / "frontend"


def test_playwright_runs_browser_tests_with_node_from_frontend(check):
    playwright = {c.name: c for c in check.CHECKS}["playwright"]
    assert playwright.cmd[0] == "node"
    assert playwright.cmd[-1] == "test"
    assert playwright.cwd == ROOT / "frontend"


def test_browser_tests_start_the_backend_with_the_running_interpreter(check, monkeypatch, tmp_path):
    out = tmp_path / "python.txt"
    script = f"import os; open({str(out)!r}, 'w', encoding='utf-8').write(os.environ['PYTHON'])"
    monkeypatch.setattr(check, "CHECKS", (check.Check("x", (sys.executable, "-c", script), tmp_path),))
    assert check.main([]) == 0
    assert out.read_text(encoding="utf-8") == sys.executable


def test_browser_tests_need_the_backend_requirements(check, monkeypatch):
    playwright = {c.name: c for c in check.CHECKS}["playwright"]
    monkeypatch.setattr(check.importlib.util, "find_spec", lambda name: None)
    assert "backend/requirements.txt" in playwright.missing()


def test_no_arguments_runs_every_check(check, monkeypatch, tmp_path):
    monkeypatch.setattr(check, "CHECKS", tuple(
        _fake(check, tmp_path, name) for name in "abc"))
    assert check.main([]) == 0
    assert _ran(tmp_path) == "abc"


def test_named_checks_run_alone_in_list_order(check, monkeypatch, tmp_path):
    monkeypatch.setattr(check, "CHECKS", tuple(
        _fake(check, tmp_path, name) for name in "abc"))
    assert check.main(["c", "a", "c"]) == 0
    assert _ran(tmp_path) == "ac"


def test_failure_exits_nonzero_and_remaining_checks_still_run(check, monkeypatch, tmp_path):
    monkeypatch.setattr(check, "CHECKS", (
        _fake(check, tmp_path, "a", code=1), _fake(check, tmp_path, "b")))
    assert check.main([]) == 1
    assert _ran(tmp_path) == "ab"


def test_missing_tool_fails_with_remedy(check, monkeypatch, tmp_path, capsys):
    tool_missing = check.Check(
        "x", (sys.executable, "-c", "pass"), tmp_path, missing=lambda: "先安裝 x 再重跑")
    monkeypatch.setattr(check, "CHECKS", (tool_missing, _fake(check, tmp_path, "b")))
    assert check.main([]) == 1
    assert "先安裝 x 再重跑" in capsys.readouterr().out
    assert _ran(tmp_path) == "b"


def test_command_that_cannot_start_is_a_failure(check, monkeypatch, tmp_path):
    monkeypatch.setattr(check, "CHECKS", (
        check.Check("x", ("subsidy-agent-no-such-command",), tmp_path),))
    assert check.main([]) == 1


def test_unknown_check_name_is_rejected(check):
    with pytest.raises(SystemExit) as exc:
        check.main(["no-such-check"])
    assert exc.value.code == 2


@pytest.mark.parametrize("name", ["eslint", "tsc", "vitest", "playwright"])
def test_missing_frontend_tool_names_the_fix_for_that_checkout(check, tmp_path, name):
    tool = {c.name: c for c in check.checks(tmp_path)}[name]
    remedy = tool.missing()
    assert remedy is not None
    assert "npm ci" in remedy
    assert str(tmp_path / "frontend") in remedy


def _init_repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)


@pytest.fixture
def stage(check, monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    monkeypatch.setattr(check, "ROOT", repo)

    def add(*paths):
        for path in paths:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text("x", encoding="utf-8")
        subprocess.run(["git", "add", *paths], cwd=repo, check=True)
    return add


def _covering(check, tmp_path, name, suffix, *, pre_commit, code=0):
    fake = _fake(check, tmp_path, name, code)
    return check.Check(name, fake.cmd, fake.cwd, runs_for=lambda p: p.endswith(suffix),
                       pre_commit=pre_commit)


def test_staged_runs_fast_checks_covering_staged_paths(check, monkeypatch, tmp_path, stage):
    monkeypatch.setattr(check, "CHECKS", (
        _covering(check, tmp_path, "a", ".py", pre_commit=True),
        _covering(check, tmp_path, "b", ".py", pre_commit=False),
        _covering(check, tmp_path, "c", ".js", pre_commit=True),
    ))
    stage("backend/x.py", "README.md")
    assert check.main(["--staged"]) == 0
    assert _ran(tmp_path) == "a"


def test_staged_with_nothing_relevant_passes_without_running(check, monkeypatch, tmp_path, stage):
    monkeypatch.setattr(check, "CHECKS", (
        _covering(check, tmp_path, "a", ".py", pre_commit=True),))
    stage("docs/x.md")
    assert check.main(["--staged"]) == 0
    assert _ran(tmp_path) == ""


def test_staged_failure_blocks_the_commit(check, monkeypatch, tmp_path, stage):
    monkeypatch.setattr(check, "CHECKS", (
        _covering(check, tmp_path, "a", ".py", pre_commit=True, code=1),))
    stage("x.py")
    assert check.main(["--staged"]) == 1


def test_only_the_tests_are_left_to_ci(check):
    assert [c.name for c in check.CHECKS if not c.pre_commit] == ["pytest", "vitest", "playwright"]


def test_python_change_triggers_ruff_and_frontend_change_triggers_eslint(check):
    by_name = {c.name: c for c in check.CHECKS}
    assert by_name["ruff"].runs_for("backend/requirements.txt")
    assert by_name["ruff"].runs_for("ruff.toml")
    assert not by_name["ruff"].runs_for("README.md")
    assert by_name["eslint"].runs_for("frontend/src/main.ts")
    assert not by_name["eslint"].runs_for("frontend/dist/index.js")
    assert by_name["playwright"].runs_for("frontend/src/main.ts")
    assert by_name["playwright"].runs_for("frontend/e2e/scan.spec.ts")
    assert not by_name["playwright"].runs_for("backend/app/main.py")


def test_upload_checks_run_before_every_commit_whatever_is_staged(check):
    by_name = {c.name: c for c in check.CHECKS}
    assert by_name["folders"].cmd[1:] == (str(ROOT / "tools" / "folders.py"),)
    assert by_name["personal-data"].cmd[1:] == ("-m", "tools.personal_data")
    for upload in (by_name["folders"], by_name["personal-data"]):
        assert upload.pre_commit
        for path in ("docs/x.md", "README.md", "backend/.env", "backend/qdrant_data/meta.json"):
            assert upload.runs_for(path)


def test_type_checks_run_when_their_config_changes(check):
    by_name = {c.name: c for c in check.CHECKS}
    assert by_name["basedpyright"].runs_for("backend/app/main.py")
    assert by_name["basedpyright"].runs_for("pyrightconfig.json")
    assert by_name["basedpyright"].runs_for(".basedpyright/baseline.json")
    assert not by_name["basedpyright"].runs_for("frontend/src/main.ts")
    assert by_name["tsc"].runs_for("frontend/tsconfig.json")
    assert by_name["tsc"].runs_for("frontend/src/main.ts")
    assert not by_name["tsc"].runs_for("backend/app/main.py")
    assert by_name["ratchet"].runs_for("frontend/src/main.ts")
    assert by_name["ratchet"].runs_for(".basedpyright/baseline.json")
    assert not by_name["ratchet"].runs_for("backend/app/main.py")
