from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from typing import TextIO

from tools import personal_data, uploads

UPLOAD_FOLDERS = (
    "backend/", "frontend/", "tests/", "tools/", "docs/", "reference/",
    ".github/", ".githooks/", ".basedpyright/", ".claude/", ".vscode/", ".devcontainer/",
    "research/", "pr-assets/",
)

UPLOAD_ROOT_FILES = (
    ".gitattributes", ".gitignore", ".worktreeinclude",
    "CLAUDE.md", "CODING_STANDARDS.md", "GLOSSARY.md", "LICENSE", "NOTICE", "README.md",
    "dc.bat", "dc.ps1", "docker-compose.yml", "start.sh",
    "pyrightconfig.json", "pytest.ini", "ruff.toml",
)

LOCAL_FOLDERS = {
    "build/": "發布包的建置產物",
    "models/": "模型權重",
    "lab/": "研究區放在 repo 外，見 CLAUDE.md",
    "frontend/dist/": "前端的建置產物",
    "frontend/test-results/": "瀏覽器測試失敗時留下的結果",
    "frontend/playwright-report/": "瀏覽器測試的報告",
    ".claude/worktrees/": "Claude Code 的 worktree",
}

LOCAL_DIR_NAMES = {
    "qdrant_data": "本地向量庫（建庫產物，可重建）",
    ".playwright-mcp": "操作瀏覽器時留下的快照與截圖（可能拍到填入的個人資料）",
    ".venv": "虛擬環境",
    "venv": "虛擬環境",
    "node_modules": "前端的依賴",
    "__pycache__": "Python 的快取",
    ".pytest_cache": "pytest 的快取",
    ".ruff_cache": "ruff 的快取",
    ".cache": "下載快取（可能有模型權重）",
}

MEDIA_SUFFIXES = frozenset({
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".oga", ".opus", ".aac", ".wma", ".aif", ".aiff", ".amr",
    ".mka", ".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".wmv", ".3gp", ".mpg", ".mpeg", ".flv",
})

MODEL_SUFFIXES = (".gguf", ".safetensors", ".onnx")

DATABASE_SUFFIXES = (".db", ".db-journal", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")

UNCLASSIFIED = "還沒分類"


def local_file(path: str) -> str | None:
    parts = path.split("/")
    name = parts[-1]
    lower = name.lower()
    if os.path.splitext(lower)[1] in MEDIA_SUFFIXES:
        return "錄音或錄影（可能拍到填入的個人資料）"
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "環境變數檔（可能有 API 金鑰）"
    if lower.endswith(DATABASE_SUFFIXES):
        return "資料庫（本地向量庫之類的執行期資料）"
    if lower.endswith(MODEL_SUFFIXES):
        return "模型權重"
    if lower.endswith(".log"):
        return "日誌（可能有提問內容與個人資料）"
    if parts[-2:] == [".claude", "settings.local.json"]:
        return "Claude Code 的個人設定"
    return None


def problem(path: str) -> str | None:
    reason = local_file(path)
    if reason:
        return reason
    parts = path.split("/")
    for name in parts[:-1]:
        if name in LOCAL_DIR_NAMES:
            return f"{name}/ 只留本機：{LOCAL_DIR_NAMES[name]}"
    for folder, why in LOCAL_FOLDERS.items():
        if path.startswith(folder):
            return f"{folder} 只留本機：{why}"
    if len(parts) == 1:
        return None if path in UPLOAD_ROOT_FILES else f"根目錄的檔案，{UNCLASSIFIED}"
    folder = f"{parts[0]}/"
    return None if folder in UPLOAD_FOLDERS else f"{folder} {UNCLASSIFIED}"


def index_paths() -> list[str]:
    return list(dict.fromkeys(uploads.fields(uploads.git("ls-files", "-z"))))


def changed_paths(revs: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(uploads.fields(uploads.git(
        "log", "--format=", "--name-only", "-z", "-m", "--no-renames",
        "--diff-filter=ACMRT", "--no-show-signature", *revs))))


_INDEX_REMEDY = "只留本機的檔案移出暫存區：git rm --cached -- <檔案>（檔案留在本機），並加進 .gitignore。"

_PUSH_REMEDY = """這次 push 已經取消，什麼都還沒上傳。這些 commit 還沒推上去：改寫它們、拿掉這些檔案之後再 push。
檔案在後來的 commit 刪掉了也一樣要改寫：推上去的是每一個 commit。"""

_PR_REMEDY = """PR 的每一個 commit 都是公開的，合併之後也看得到：改寫這個分支的 commit，拿掉這些檔案之後再推。
這些檔案已經在 GitHub 上了：裡面有 API 金鑰之類的機密時，立刻撤銷、換新的。"""

_CLASSIFY_HINT = """還沒分類的資料夾或根目錄的檔案要上傳的話，先加進 tools/folders.py 的 UPLOAD_FOLDERS 或 UPLOAD_ROOT_FILES
（單向門，見 docs/agents/merging.md）。"""


def _report(paths: Sequence[str], where: str, remedy: str,
            revs: Sequence[str] | None = None) -> int:
    blocked = [(path, reason) for path in paths if (reason := problem(path))]
    if not blocked:
        print(f"資料夾分類：{len(paths)} 個檔案都可以上傳")
        return 0

    def describe(item: tuple[str, str]) -> str:
        path, reason = item
        line = "  " + personal_data.masked(f"{path}：{reason}")
        if revs is None:
            return line
        return f"{line}\n      新增或改過它的 commit：{uploads.commits_touching(path, revs)}"

    print(f"資料夾分類（tools/folders.py）：{where}裡有 {len(blocked)} 個檔案不能上傳")
    uploads.print_listed(map(describe, blocked), len(blocked))
    print(remedy)
    if any(UNCLASSIFIED in reason for _, reason in blocked):
        print(_CLASSIFY_HINT)
    return 1


@uploads.fail_closed("資料夾分類")
def main(argv: Sequence[str] | None = None, stdin: TextIO | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return _report(index_paths(), "暫存區（下一個 commit）", _INDEX_REMEDY)
    if args[0] == "push" and len(args) == 2:
        shas = uploads.pushed_shas((stdin or sys.stdin).read())
        if not shas:
            return 0
        revs = uploads.missing_on(args[1], shas)
        return _report(changed_paths(revs), "要推的 commit ", _PUSH_REMEDY, revs)
    if args[0] == "commits" and len(args) == 3:
        revs = [f"{args[1]}..{args[2]}"]
        return _report(changed_paths(revs), "這個 PR 的 commit ", _PR_REMEDY, revs)
    print("用法：python -m tools.folders [push <遠端> | commits <base> <head>]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
