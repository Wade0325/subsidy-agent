"""測試用的 git repo：不讀這台電腦的 git 設定，身分固定是 t@example.com。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(repo: Path, *args: str, email: str = "t@example.com") -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", f"user.email={email}", "-c", "commit.gpgsign=false", *args],
        cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def commit(repo: Path, files: dict[str, str] | None = None, *, remove: tuple[str, ...] = (),
           message: str = "c", email: str = "t@example.com") -> str:
    files = files or {}
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text, encoding="utf-8")
    if files:
        git(repo, "add", "-f", "--", *files)
    if remove:
        git(repo, "rm", "-q", "--", *remove)
    git(repo, "commit", "-q", "-m", message, email=email)
    return git(repo, "rev-parse", "HEAD")


def new_repo(folder: Path) -> Path:
    """有一個 commit，而且已經在 origin/main 上。"""
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    git(folder, "config", "user.name", "t")
    git(folder, "config", "user.email", "t@example.com")
    commit(folder, {"README.md": "x"})
    git(folder, "update-ref", "refs/remotes/origin/main", "HEAD")
    return folder


def with_push_hook(tmp_path: Path) -> tuple[Path, Path]:
    """裝了真的 pre-push hook 的工作目錄，和它要推過去的 repo。"""
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    for name in (".githooks/pre-push", "tools/folders.py", "tools/personal_data.py", "tools/uploads.py"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, work / name)
    (work / ".githooks" / "pre-push").chmod(0o755)
    python = work / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    python.chmod(0o755)
    git(work, "config", "core.hooksPath", ".githooks")
    git(work, "remote", "add", "origin", str(remote))
    return work, remote


def push(work: Path) -> tuple[int, str]:
    pushed = subprocess.run(["git", "push", "origin", "main"], cwd=work, capture_output=True)
    return pushed.returncode, (pushed.stdout + pushed.stderr).decode("utf-8", errors="replace")
