"""要上 GitHub 的是哪些檔案與 commit：暫存區的、要推的，或 PR 裡的。tools/folders.py 與 tools/personal_data.py 共用。"""

from __future__ import annotations

import functools
import itertools
import subprocess
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_LISTED = 30

# git log 列出每個 commit 新增或改過的檔案：合併時才改的也算，改名的當成新檔案。
# 找問題與查是哪個 commit 放進來的要用同一組，才對得起來
CHANGED_FILES = ("-m", "--no-renames", "--diff-filter=ACMRT", "--no-show-signature")


def git(*args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, input=stdin, capture_output=True, check=True).stdout


def fields(out: bytes) -> list[str]:
    """git 的 -z 用 NUL 隔開的欄位。"""
    return [field for field in out.decode("utf-8", errors="replace").split("\0") if field]


def pushed_shas(refs: str) -> list[str]:
    """pre-push 從標準輸入收到的 ref，一行一個。刪除遠端分支時 SHA 全是 0，沒有東西要上傳。"""
    shas = []
    for line in refs.splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 4:
            raise ValueError(f"看不懂 git 給 pre-push 的這一行：{line!r}")
        if set(parts[1]) != {"0"}:
            shas.append(parts[1])
    return shas


def missing_on(remote: str, shas: Sequence[str]) -> list[str]:
    """git log 的範圍：那個遠端還沒有的 commit。不看其他遠端，私有的備份 repo 也可能是其中一個。"""
    return [*shas, "--not", f"--remotes={remote}"]


def commits_touching(path: str, revs: Sequence[str]) -> str:
    out = git("--literal-pathspecs", "log", "--format=%h", *CHANGED_FILES, *revs, "--", path)
    return "、".join(dict.fromkeys(out.decode().split()))


def print_listed(lines: Iterable[str], total: int) -> None:
    """只取用要印的那幾行：每一行都可能要問 git 是哪個 commit。"""
    for line in itertools.islice(lines, MAX_LISTED):
        print(line)
    if total > MAX_LISTED:
        print(f"  ……還有 {total - MAX_LISTED} 個")


def fail_closed(check: str) -> Callable[[Callable[..., int]], Callable[..., int]]:
    """檢查自己出錯時，當作不能上傳。"""
    def wrap(main: Callable[..., int]) -> Callable[..., int]:
        @functools.wraps(main)
        def run(*args, **kwargs) -> int:
            try:
                return main(*args, **kwargs)
            except subprocess.CalledProcessError as e:
                stderr = (e.stderr or b"").decode("utf-8", errors="replace").strip()
                print(f"{check}：git 失敗，當作不能上傳：{' '.join(map(str, e.cmd))}\n{stderr}")
            except (OSError, ValueError) as e:
                print(f"{check}：{e}，當作不能上傳")
            return 1
        return run
    return wrap
