"""發布包（subsidy-agent-<版本>.zip）：Windows、macOS、Linux 共用同一個檔案，使用者要自己裝 Python。

後端與語料只收 git 追蹤的檔案：開發環境裡的 .env、向量庫與虛擬環境不會被打包。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
FILES = ROOT / "tools" / "release"

PRODUCT = "補貼查詢助手"
NAME = "subsidy-agent"
ZIP_NAME = re.compile(rf"{NAME}-(?P<version>.+)\.zip")

TRACKED_PATHS = ("backend/app", "backend/ingest", "backend/requirements.txt", "backend/.env.example",
                 "reference", "LICENSE", "NOTICE")
STARTER_FILES = ("start.py", "start.bat", "README.txt")
DIST = "frontend/dist"
VERSION_FILE = "backend/VERSION"

REQUIRED = (
    *STARTER_FILES, "LICENSE", "NOTICE", VERSION_FILE,
    "backend/requirements.txt", "backend/.env.example", "backend/app/main.py", "backend/ingest/build_index.py",
    "reference/sources.yaml", f"{DIST}/index.html",
)

RUNTIME_DIRS = {
    "qdrant_data": "本地向量庫",
    ".venv": "虛擬環境",
    "node_modules": "前端的依賴",
    "__pycache__": "Python 的快取",
    ".pytest_cache": "pytest 的快取",
    ".cache": "下載快取",
}

PLANTED = (
    "backend/.env",
    "backend/qdrant_data/planted.json",
    "backend/.venv/planted.txt",
    "backend/app/planted.log",
    "backend/app/__pycache__/planted.cpython-312.pyc",
    "backend/ingest/.cache/planted.txt",
    "reference/laws/planted.sqlite",
)
PLANTED_CONTENT = b"planted by tools/release_zip.py: must not end up in the release zip\n"

MAX_LISTED = 30

# zip 的時間從 1980 年起算；用固定的時間，同一個 commit 建出來的 zip 內容才會相同
_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def runtime_data(path: str) -> str | None:
    parts = PurePosixPath(path).parts
    if not parts:
        return None
    for part in parts:
        if part in RUNTIME_DIRS:
            return RUNTIME_DIRS[part]
    name = parts[-1]
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "環境變數檔（可能有 API 金鑰）"
    if name.endswith((".sqlite", ".sqlite3", ".db")):
        return "資料庫"
    if name.endswith(".log"):
        return "日誌"
    if name.endswith(".pyc"):
        return "Python 的快取"
    return None


def _allowed(rel: str) -> bool:
    if rel in STARTER_FILES or rel == VERSION_FILE:
        return True
    return any(rel == path or rel.startswith(f"{path}/") for path in (*TRACKED_PATHS, DIST))


def zip_name(version: str) -> str:
    return f"{NAME}-{version}.zip"


def tracked_files(root: Path = ROOT) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *TRACKED_PATHS], cwd=root, capture_output=True,
                         check=True).stdout.decode("utf-8")
    return sorted(p for p in out.split("\0") if p)


def dist_files(root: Path = ROOT) -> list[str]:
    dist = root / DIST
    if not (dist / "index.html").is_file():
        raise ValueError(f"{dist} 沒有建置好的前端：先在 frontend/ 執行 npm run build")
    return sorted(path.relative_to(root).as_posix() for path in dist.rglob("*") if path.is_file())


def _starter(name: str, version: str) -> bytes:
    text = (FILES / name).read_text(encoding="utf-8").replace("{VERSION}", version)
    if name.endswith((".bat", ".txt")):
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    # 記事本之外的舊工具要有 BOM 才認得出 UTF-8；批次檔有 BOM 時 cmd 會把它當成第一行指令的一部分
    return text.encode("utf-8-sig" if name.endswith(".txt") else "utf-8")


def package_files(version: str, root: Path = ROOT) -> dict[str, bytes]:
    files = {rel: (root / rel).read_bytes() for rel in (*tracked_files(root), *dist_files(root))}
    files[VERSION_FILE] = f"{version}\n".encode()
    files.update({name: _starter(name, version) for name in STARTER_FILES})
    return dict(sorted(files.items()))


def write_zip(target: Path, files: dict[str, bytes]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for rel, data in files.items():
            info = zipfile.ZipInfo(f"{NAME}/{rel}", _TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)


def build(version: str, root: Path = ROOT, build_dir: Path = BUILD_DIR) -> Path:
    if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.-]*", version):
        raise ValueError(f"版本「{version}」不能當檔名：只能用英數字、點與連字號")
    target = build_dir / zip_name(version)
    write_zip(target, package_files(version, root))
    return target


def batch_file_problems(data: bytes) -> list[str]:
    problems = []
    if data.startswith(b"\xef\xbb\xbf"):
        problems.append("開頭有 BOM，cmd 會把它當成第一行指令的一部分")
    elif not data.isascii():
        problems.append("有 ASCII 以外的字元，cmd 會算錯下一行的位置、把後面的字當成指令執行")
    if data.replace(b"\r\n", b"").count(b"\n"):
        problems.append("換行不是 CRLF，cmd 可能讀錯行")
    return problems


def _name_problems(zip_path: Path, version: str | None) -> list[str]:
    match = ZIP_NAME.fullmatch(zip_path.name)
    if match is None:
        return [f"zip 的檔名應該是 {NAME}-<版本>.zip，實際是 {zip_path.name}"]
    if version is not None and match["version"] != version:
        return [f"zip 檔名的版本 {match['version']} 和 {NAME}/{VERSION_FILE} 的 {version} 不同"]
    return []


def check(zip_path: Path, required: Iterable[str] = REQUIRED) -> list[str]:
    with zipfile.ZipFile(zip_path) as archive:
        entries = {info.filename: info for info in archive.infolist() if not info.is_dir()}
        if not entries:
            return ["zip 是空的"]
        outside = sorted(name for name in entries if not name.startswith(f"{NAME}/"))
        if outside:
            return [f"zip 的檔案都應該放在最上層的 {NAME} 資料夾裡，實際還有：{'、'.join(outside[:MAX_LISTED])}"]
        version_entry = entries.get(f"{NAME}/{VERSION_FILE}")
        version = archive.read(version_entry).decode("utf-8").strip() if version_entry else None
        batch = {name: archive.read(name) for name in entries if name.lower().endswith(".bat")}

    problems = _name_problems(zip_path, version)
    for rel in required:
        entry = entries.get(f"{NAME}/{rel}")
        if entry is None:
            problems.append(f"缺少必要的檔案：{NAME}/{rel}")
        elif entry.file_size == 0:
            problems.append(f"必要的檔案是空的：{NAME}/{rel}")
    leaked = []
    for name in sorted(entries):
        rel = name.removeprefix(f"{NAME}/")
        reason = runtime_data(rel)
        if reason:
            leaked.append(f"不該打包：{name}（{reason}）")
        elif not _allowed(rel):
            leaked.append(f"不該打包：{name}（不在 TRACKED_PATHS 裡）")
    problems += leaked[:MAX_LISTED]
    if len(leaked) > MAX_LISTED:
        problems.append(f"不該打包的還有 {len(leaked) - MAX_LISTED} 個，沒有列出")
    for name, data in sorted(batch.items()):
        problems += [f"批次檔 {name} {problem}" for problem in batch_file_problems(data)]
    return problems


def plant(root: Path = ROOT) -> list[Path]:
    created = []
    for rel in PLANTED:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as f:
                f.write(PLANTED_CONTENT)
        except FileExistsError:
            continue
        created.append(path)
    return created


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/release_zip.py", description="建置與檢查發布包。")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("plant", help="建置前放進執行期資料，模擬用過的開發環境（CI 用；只新增，不覆寫）")
    build_parser = commands.add_parser("build", help="建出 build/subsidy-agent-<版本>.zip（要先建置前端）")
    build_parser.add_argument("version", help="版本號，例如 v0.1.1.106；CI 用 ci")
    check_parser = commands.add_parser("check", help="檢查 zip 的結構，以及沒有執行期資料")
    check_parser.add_argument("zip", type=Path)
    args = parser.parse_args(argv)

    if args.command == "plant":
        created = plant()
        print(f"放進 {len(created)} 個執行期資料的檔案（已經存在的 {len(PLANTED) - len(created)} 個沒動）：")
        for path in created:
            print(f"  {path.relative_to(ROOT).as_posix()}")
        return 0
    if args.command == "build":
        try:
            target = build(args.version)
        except ValueError as e:
            print(f"失敗：{e}", file=sys.stderr)
            return 1
        print(f"{target}（{target.stat().st_size:,} 位元組）")
        return 0

    problems = check(args.zip)
    with zipfile.ZipFile(args.zip) as archive:
        infos = sorted(archive.infolist(), key=lambda info: info.filename)
    print(f"{args.zip} 的內容（{len(infos)} 個檔案，位元組）：")
    for info in infos:
        print(f"  {info.file_size:>12}  {info.filename}")
    if problems:
        print(f"{args.zip} 有 {len(problems)} 個問題：")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"{args.zip}：必要的 {len(REQUIRED)} 個檔案都在，只有白名單裡的檔案，沒有執行期資料")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    sys.exit(main())
