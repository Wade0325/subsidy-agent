import io
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools import folders, release_zip

ROOT = Path(__file__).resolve().parents[2]
ZERO = "0" * 40


@pytest.mark.parametrize("path", [
    "backend/app/main.py",
    "backend/app/calc/rules/v2026-07-08.yaml",
    "backend/.env.example",
    "frontend/src/main.ts",
    "tests/cases/llm-fills-question-subject/README.md",
    "tools/folders.py",
    "docs/adr/0001-amounts-come-from-the-rule-engine.md",
    "reference/laws/GL000315_住宅法.html",
    "reference/作業規定附表_115.pdf",
    ".github/workflows/ci.yml",
    ".githooks/pre-push",
    ".claude/settings.json",
    ".devcontainer/devcontainer.json",
    "README.md",
    "start.sh",
    "research/12-embedding-models.md",
    "pr-assets/01-scan.png",
])
def test_files_in_upload_folders_pass(path):
    assert folders.problem(path) is None


@pytest.mark.parametrize("path, reason", [
    ("docs/demo.MP4", "錄音或錄影"),
    ("pr-assets/screen.webm", "錄音或錄影"),
    (".env", "環境變數檔"),
    ("backend/.env", "環境變數檔"),
    ("frontend/.env.local", "環境變數檔"),
    ("backend/app.db", "資料庫"),
    ("tests/app.sqlite3", "資料庫"),
    ("backend/app.log", "日誌"),
    ("backend/embedding.gguf", "模型權重"),
    (".claude/settings.local.json", "個人設定"),
    ("backend/.claude/settings.local.json", "個人設定"),
    ("models/embedding/config.json", "models/ 只留本機"),
    ("build/subsidy-agent-ci.zip", "build/ 只留本機"),
    ("lab/eval/answers.json", "lab/ 只留本機"),
    ("frontend/dist/index.html", "frontend/dist/ 只留本機"),
    (".claude/worktrees/x/README.md", ".claude/worktrees/ 只留本機"),
    ("backend/qdrant_data/meta.json", "qdrant_data/ 只留本機"),
    (".playwright-mcp/page.png", ".playwright-mcp/ 只留本機"),
    ("backend/app/__pycache__/x.cpython-312.pyc", "__pycache__/ 只留本機"),
    ("frontend/node_modules/vite/index.js", "node_modules/ 只留本機"),
    ("backend/.venv/pyvenv.cfg", ".venv/ 只留本機"),
    ("scripts/run.py", "scripts/ 還沒分類"),
    ("Backend/main.py", "Backend/ 還沒分類"),
    ("notes.txt", "根目錄的檔案，還沒分類"),
    ("01-scan.png", "根目錄的檔案，還沒分類"),
])
def test_local_and_unclassified_files_are_blocked(path, reason):
    assert reason in (folders.problem(path) or "")


def test_every_classified_entry_is_where_the_table_says():
    assert all(f.endswith("/") and f.count("/") == 1 for f in folders.UPLOAD_FOLDERS)
    assert all("/" not in name for name in folders.UPLOAD_ROOT_FILES)
    assert all(f.endswith("/") for f in folders.LOCAL_FOLDERS)
    assert not set(folders.LOCAL_FOLDERS) & set(folders.UPLOAD_FOLDERS)
    assert [f for f in folders.UPLOAD_FOLDERS if folders.problem(f"{f}x.py")] == []
    assert [name for name in folders.UPLOAD_ROOT_FILES if folders.problem(name)] == []


def test_runtime_data_kept_out_of_the_release_zip_is_blocked_too():
    assert set(release_zip.RUNTIME_DIRS) <= set(folders.LOCAL_DIR_NAMES)
    assert [path for path in release_zip.PLANTED if folders.problem(path) is None] == []


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
         *args],
        cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def _commit(repo: Path, files: dict[str, str] | None = None, *, remove: tuple[str, ...] = ()) -> str:
    files = files or {}
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text, encoding="utf-8")
    if files:
        _git(repo, "add", "-f", "--", *files)
    if remove:
        _git(repo, "rm", "-q", "--", *remove)
    _git(repo, "commit", "-q", "-m", "c")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commit(repo, {"README.md": "x"})
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(folders, "ROOT", repo)
    return repo


def _push(*lines: str) -> int:
    return folders.main(["push"], stdin=io.StringIO("".join(f"{line}\n" for line in lines)))


def _new_branch(sha: str) -> str:
    return f"refs/heads/topic {sha} refs/heads/topic {ZERO}"


class TestIndex:
    def test_blocks_a_staged_local_file(self, repo, capsys):
        (repo / "backend").mkdir()
        (repo / "backend" / "app.db").write_text("x", encoding="utf-8")
        _git(repo, "add", "-f", "backend/app.db")
        assert folders.main([]) == 1
        out = capsys.readouterr().out
        assert "backend/app.db：資料庫" in out
        assert "git rm --cached" in out

    def test_checks_files_already_in_the_repo_too(self, repo, capsys):
        _commit(repo, {"scripts/run.py": "x"})
        assert folders.main([]) == 1
        out = capsys.readouterr().out
        assert "scripts/ 還沒分類" in out
        assert "UPLOAD_FOLDERS" in out

    def test_passes_when_everything_is_classified(self, repo, capsys):
        (repo / "backend").mkdir()
        (repo / "backend" / "main.py").write_text("x", encoding="utf-8")
        _git(repo, "add", "backend/main.py")
        assert folders.main([]) == 0
        assert "2 個檔案都可以上傳" in capsys.readouterr().out

    def test_lists_at_most_max_listed_files(self, repo, capsys):
        _commit(repo, {f"frontend/node_modules/m{i}.js": "x" for i in range(folders.MAX_LISTED + 5)})
        assert folders.main([]) == 1
        assert "還有 5 個" in capsys.readouterr().out


class TestPush:
    def test_blocks_a_file_that_a_later_commit_deleted(self, repo, capsys):
        added = _commit(repo, {"backend/app.db": "x"})
        head = _commit(repo, remove=("backend/app.db",))
        assert _push(_new_branch(head)) == 1
        out = capsys.readouterr().out
        assert "backend/app.db：資料庫" in out
        assert _git(repo, "rev-parse", "--short", added) in out
        assert "push 已經取消" in out

    def test_passes_clean_commits(self, repo):
        head = _commit(repo, {"backend/main.py": "x", "docs/x.md": "y"})
        assert _push(_new_branch(head)) == 0

    def test_checks_an_existing_branch_the_same_way(self, repo):
        base = _git(repo, "rev-parse", "HEAD")
        head = _commit(repo, {"backend/qdrant_data/meta.json": "x"})
        assert _push(f"refs/heads/main {head} refs/heads/main {base}") == 1

    def test_skips_commits_a_remote_already_has(self, repo):
        old = _commit(repo, {"lab/notes.md": "x"})
        _git(repo, "update-ref", "refs/remotes/origin/old", old)
        head = _commit(repo, {"backend/main.py": "x"})
        assert _push(_new_branch(head)) == 0

    def test_checks_files_added_while_resolving_a_merge(self, repo, capsys):
        _git(repo, "checkout", "-q", "-b", "side")
        _commit(repo, {"backend/a.py": "a"})
        _git(repo, "checkout", "-q", "main")
        _commit(repo, {"backend/b.py": "b"})
        _git(repo, "merge", "-q", "--no-commit", "--no-ff", "side")
        _commit(repo, {"backend/app.db": "x"})
        assert _push(_new_branch(_git(repo, "rev-parse", "HEAD"))) == 1
        assert "backend/app.db" in capsys.readouterr().out

    def test_deleting_a_remote_branch_uploads_nothing(self, repo):
        head = _git(repo, "rev-parse", "HEAD")
        assert _push(f"(delete) {ZERO} refs/heads/topic {head}") == 0

    def test_input_it_cannot_read_blocks_the_push(self, repo, capsys):
        assert _push("refs/heads/topic") == 1
        assert "看不懂" in capsys.readouterr().out


class TestCommits:
    def test_checks_every_commit_of_the_pr(self, repo, capsys):
        base = _git(repo, "rev-parse", "HEAD")
        _commit(repo, {"backend/qdrant_data/meta.json": "x"})
        head = _commit(repo, remove=("backend/qdrant_data/meta.json",))
        assert folders.main(["commits", base, head]) == 1
        out = capsys.readouterr().out
        assert "backend/qdrant_data/meta.json" in out
        assert "撤銷" in out

    def test_passes_when_every_commit_is_clean(self, repo):
        base = _git(repo, "rev-parse", "HEAD")
        head = _commit(repo, {"backend/x.py": "x"})
        assert folders.main(["commits", base, head]) == 0

    def test_unknown_revision_blocks(self, repo, capsys):
        assert folders.main(["commits", "no-such-base", "HEAD"]) == 1
        assert "git 失敗" in capsys.readouterr().out


def test_unknown_command_is_a_usage_error():
    assert folders.main(["bogus"]) == 2


def test_every_hook_is_executable_in_git():
    # Linux 與 macOS 上，git 不執行沒有執行權限的 hook，只印一行提示就放行
    listed = subprocess.run(["git", "ls-files", "-s", "--", ".githooks"], cwd=ROOT, check=True,
                            capture_output=True, text=True, encoding="utf-8").stdout
    modes = {line.split("\t")[1]: line.split()[0] for line in listed.splitlines()}
    assert ".githooks/pre-push" in modes
    assert {path for path, mode in modes.items() if mode != "100755"} == set()


def _git_push(work: Path) -> tuple[int, str]:
    pushed = subprocess.run(["git", "push", "origin", "main"], cwd=work, capture_output=True)
    return pushed.returncode, (pushed.stdout + pushed.stderr).decode("utf-8", errors="replace")


def test_pre_push_hook_stops_the_push(tmp_path):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    _git(tmp_path, "init", "-q", "-b", "main", str(work))
    for name in (".githooks/pre-push", "tools/folders.py"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, work / name)
    (work / ".githooks" / "pre-push").chmod(0o755)
    python = work / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n',
                      encoding="utf-8", newline="\n")
    python.chmod(0o755)
    _git(work, "config", "core.hooksPath", ".githooks")
    _git(work, "remote", "add", "origin", str(remote))
    first = _commit(work, {"README.md": "x"})
    code, output = _git_push(work)
    assert code == 0, output

    _commit(work, {"backend/app.db": "x"})
    code, output = _git_push(work)
    assert code != 0, output
    assert "backend/app.db" in output
    assert _git(remote, "rev-parse", "main") == first
