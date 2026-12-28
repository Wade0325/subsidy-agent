"""發布包的啟動程式：第一次執行時建虛擬環境、安裝依賴、建法規索引，之後直接啟動伺服器。

只用標準函式庫：第一次執行時還沒有安裝任何依賴。
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "補貼查詢助手"
# 上限：釘版的依賴在更新的 Python 上還沒有現成的安裝檔（wheel）
MIN_PYTHON = (3, 12)
MAX_PYTHON = (3, 14)
PYTHON_RANGE = " 到 ".join(".".join(map(str, limit)) for limit in (MIN_PYTHON, MAX_PYTHON))
DEFAULT_PORT = 8000
READY_TIMEOUT = 120

NEEDED = ("backend/app/main.py", "backend/requirements.txt", "frontend/dist/index.html", "reference/sources.yaml")

PROVISION_BANNER = "首次啟動：正在安裝執行環境（需要網路，通常一兩分鐘）"
PROVISION_DONE = "執行環境安裝完成"
READY = "伺服器已就緒："


def venv_python(root: Path) -> Path:
    if sys.platform == "win32":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def provisioned_marker(root: Path) -> Path:
    return root / ".venv" / ".provisioned"


def index_marker(root: Path) -> Path:
    """不放在向量庫的資料夾裡：連 Qdrant server（QDRANT_URL）時沒有那個資料夾。"""
    return root / ".venv" / ".indexed"


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def read_version(root: Path) -> str:
    return read_text(root / "backend" / "VERSION").strip() or "dev"


def setting(root: Path, name: str, environ: Mapping[str, str]) -> str:
    """和 backend/app/envfile.py 相同的規則：環境變數優先，其次是 backend/.env。"""
    if name in environ:
        return environ[name]
    for line in read_text(root / "backend" / ".env").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key.strip() == name:
            return value.strip().strip("\"'")
    return ""


def index_state(root: Path, environ: Mapping[str, str]) -> str:
    """換了版本（語料或切法可能不同）、嵌入服務（向量維度不同）或存放的位置，就要重建索引。"""
    settings = (f"{name}={setting(root, name, environ)}\n" for name in ("RENT_EMBED_URL", "QDRANT_PATH", "QDRANT_URL"))
    return f"{read_version(root)}\n{''.join(settings)}"


def index_exists(root: Path, environ: Mapping[str, str]) -> bool:
    if setting(root, "QDRANT_URL", environ):
        return True
    return (root / "backend" / (setting(root, "QDRANT_PATH", environ) or "qdrant_data")).is_dir()


Run = Callable[..., int]


def _call(cmd: Sequence[str], cwd: Path) -> int:
    return subprocess.call(list(cmd), cwd=cwd)


def provision(root: Path, run: Run = _call) -> bool:
    requirements = read_text(root / "backend" / "requirements.txt")
    if read_text(provisioned_marker(root)) == requirements and venv_python(root).is_file():
        return True
    print(PROVISION_BANNER, flush=True)
    shutil.rmtree(root / ".venv", ignore_errors=True)
    steps = (
        [sys.executable, "-m", "venv", str(root / ".venv")],
        # -X utf8：舊版 pip 用系統碼頁讀 requirements 檔，Windows 上遇到中文註解會解碼失敗
        [str(venv_python(root)), "-X", "utf8", "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
         "-r", str(root / "backend" / "requirements.txt")],
    )
    for step in steps:
        code = run(step, cwd=root)
        if code != 0:
            print(f"\n執行環境安裝失敗（結束代碼 {code}）。原因在上面的最後幾行，多半是網路中斷；"
                  "重新執行一次會從頭安裝。", flush=True)
            return False
    provisioned_marker(root).write_text(requirements, encoding="utf-8")
    print(PROVISION_DONE, flush=True)
    return True


def build_index(root: Path, environ: Mapping[str, str], run: Run = _call) -> bool:
    state = index_state(root, environ)
    if read_text(index_marker(root)) == state and index_exists(root, environ):
        return True
    print("正在建立法規索引", flush=True)
    index_marker(root).unlink(missing_ok=True)
    code = run([str(venv_python(root)), "-X", "utf8", "-m", "ingest.build_index", "--full"], cwd=root / "backend")
    if code != 0:
        print(f"\n法規索引建立失敗（結束代碼 {code}），原因在上面的最後幾行。"
              "設了 RENT_EMBED_URL 時，先確認那個服務連得到。", flush=True)
        return False
    index_marker(root).write_text(state, encoding="utf-8")
    return True


def server_command(root: Path, port: int) -> list[str]:
    return [str(venv_python(root)), "-X", "utf8", "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", str(port)]


def port_in_use(port: int) -> bool:
    """用連的，不用綁的：Windows 上別的程式聽 0.0.0.0 時，127.0.0.1 的同一個埠還是綁得起來。"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def is_ready(url: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{url}/api/health", timeout=2) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


def announce(url: str, open_browser: bool, stopped: threading.Event, ready: Callable[[str], bool] = is_ready) -> None:
    deadline = time.monotonic() + READY_TIMEOUT
    while time.monotonic() < deadline and not stopped.is_set():
        if ready(url):
            print(f"\n{READY}{url}\n關閉這個視窗（或按 Ctrl+C）就會停止。\n", flush=True)
            if open_browser:
                webbrowser.open(url)
            return
        stopped.wait(0.5)


def serve(root: Path, port: int, open_browser: bool) -> int:
    process = subprocess.Popen(server_command(root, port), cwd=root / "backend")
    stopped = threading.Event()
    threading.Thread(target=announce, args=(f"http://127.0.0.1:{port}", open_browser, stopped), daemon=True).start()
    try:
        return process.wait()
    except KeyboardInterrupt:
        with contextlib.suppress(KeyboardInterrupt):
            process.wait()
        return 0
    finally:
        stopped.set()


def has_console() -> bool:
    """有沒有真的視窗可以按鍵。不用 isatty()：標準輸入是 NUL 時它也回 True，getch() 會永遠等下去。"""
    if sys.platform != "win32":
        return False
    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(0)
    except OSError:
        return False
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    return bool(kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_uint32())))


def pause() -> None:
    if sys.platform == "win32" and has_console():
        import msvcrt

        print("按任意鍵關閉...", flush=True)
        msvcrt.getch()


def on_another_port(port: int) -> str:
    launcher = "start.bat" if sys.platform == "win32" else "python3 start.py"
    return f"在後面加上別的埠號，例如 {launcher} {port + 1}。"


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="start.py", description=f"啟動{APP_NAME}")
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help=f"埠號，預設 {DEFAULT_PORT}")
    parser.add_argument("--no-browser", action="store_true", help="就緒後不自動開啟瀏覽器")
    return parser.parse_args(argv)


def python_problem(version: tuple[int, int]) -> str | None:
    if MIN_PYTHON <= version <= MAX_PYTHON:
        return None
    newest = ".".join(map(str, MAX_PYTHON))
    return (f"這一版要用 Python {PYTHON_RANGE}，目前是 {version[0]}.{version[1]}："
            f"請到 https://www.python.org/downloads/latest/python{newest}/ 安裝 Python {newest} 後再執行一次。")


def main(argv: Sequence[str], root: Path = ROOT) -> int:
    args = parse_args(argv)
    problem = python_problem(sys.version_info[:2])
    if problem:
        print(problem)
        return 1
    missing = [rel for rel in NEEDED if not (root / rel).is_file()]
    if missing:
        print("找不到 " + "、".join(missing) + "，請確認 zip 已完整解壓。")
        return 1
    print(f"{APP_NAME} {read_version(root)}（Python {sys.version.split()[0]}）", flush=True)
    if port_in_use(args.port):
        print(f"\n埠 {args.port} 已經有程式在用，多半是另一個{APP_NAME}的視窗還開著：先關掉它再執行一次，"
              f"或{on_another_port(args.port)}", flush=True)
        return 1
    if not provision(root) or not build_index(root, os.environ):
        return 1
    code = serve(root, args.port, not args.no_browser)
    if code != 0:
        print(f"\n伺服器停止了（結束代碼 {code}），原因在上面的最後幾行。埠 {args.port} 不能用時，"
              f"{on_another_port(args.port)}", flush=True)
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    result = main(sys.argv[1:])
    if result != 0:
        pause()
    sys.exit(result)
