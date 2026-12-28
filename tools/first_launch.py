"""乾淨環境首次啟動：解壓發布包，照使用者的方式啟動兩次，逐項問過 API。

沒有 LLM 金鑰也沒有嵌入服務，和剛下載、什麼都還沒設定的使用者一樣；要金鑰的白話回答，這一步看不到。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import IO

from tools import release_assets, release_zip
from tools.release import start

FIRST_TIMEOUT = 8 * 60
SECOND_TIMEOUT = 2 * 60
REQUEST_TIMEOUT = 60
INDEXING = "正在建立法規索引"
READY = re.compile(re.escape(start.READY) + r"(http://127\.0\.0\.1:\d+)")

DROPPED_ENV = ("PYTHON", "UV_", "PIP_", "VIRTUAL_ENV", "CONDA", "RENT_", "QDRANT_", "DASHSCOPE")

ESTIMATE = {
    "county": "臺北市", "age": 30, "married": False, "num_children": 0, "owns_home": False,
    "monthly_income_total": 30000, "housing_legal": True, "other_housing_subsidy": False,
}
ESTIMATE_AMOUNT = 3600

PROFILE = {
    "age": 28, "disadvantage": "none", "social_disadvantage": False, "county": "臺北市", "married": False,
    "newlywed": False, "marriage_after_115": False, "num_children": 0, "household_size": 1,
    "monthly_income_total": 30000, "owns_home": False, "housing_legal": True, "other_housing_subsidy": False,
    "employment_status": "involuntary_unemployed", "is_daytime_student": False, "pioneer_participated": False,
    "wants_fulltime_training": True, "ei_years": 2.5, "avg_insured_salary": 38000, "dependents": 0,
}
SCAN_AMOUNTS = {"rent": 3600, "pioneer": 100000, "training_reward": 8000, "unemployment": 22800, "ltc": None}

QUESTION = {"message": "押金最多可以收幾個月？", "topic": "rent", "thinking": False}


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class Launch:
    label: str
    seconds: float = 0.0
    provisioned: bool = False
    indexed: bool = False
    url: str | None = None
    exit_code: int | None = None
    timed_out: bool = False


@dataclass
class Answer:
    status: int | None
    body: bytes = b""

    def json(self) -> object:
        try:
            return json.loads(self.body)
        except ValueError:
            return None

    def events(self) -> list[dict[str, object]]:
        found = []
        for line in self.body.decode("utf-8", errors="replace").splitlines():
            with contextlib.suppress(ValueError):
                event = json.loads(line)
                if isinstance(event, dict):
                    found.append(event)
        return found


def clean_env(environ: Mapping[str, str], python_dir: Path) -> dict[str, str]:
    env = {key: value for key, value in environ.items() if not key.upper().startswith(DROPPED_ENV)}
    path = next((key for key in env if key.upper() == "PATH"), "PATH")
    env[path] = os.pathsep.join(filter(None, (str(python_dir), env.get(path))))
    return env


def python_folder() -> Path:
    """執行這個工具的 Python（不是它的虛擬環境）：發布包的啟動程式會從 PATH 找到它。"""
    base = Path(sys.base_prefix)
    return base if sys.platform == "win32" else base / "bin"


def launch_command(root: Path, port: int, platform: str = sys.platform) -> list[str]:
    if platform == "win32":
        return ["cmd", "/c", str(root / "start.bat"), str(port), "--no-browser"]
    return ["python3", str(root / "start.py"), str(port), "--no-browser"]


def read_console(launch: Launch, text: str) -> None:
    launch.provisioned = start.PROVISION_BANNER in text
    launch.indexed = INDEXING in text
    match = READY.search(text)
    if match:
        launch.url = match[1]


def sums_check(zip_path: Path, sums_path: Path) -> Check:
    name = "發布包的 SHA-256 和 SHA256SUMS 相同"
    sums, problems = release_assets.parse_sums(sums_path.read_text(encoding="ascii", errors="replace"))
    if problems:
        return Check(name, False, "；".join(problems))
    expected = sums.get(zip_path.name)
    if expected is None:
        return Check(name, False, f"SHA256SUMS 沒有列出 {zip_path.name}")
    actual = release_assets.sha256_of(zip_path)
    return Check(name, actual == expected, actual if actual == expected else f"算出 {actual}，SHA256SUMS 寫 {expected}")


def ready_text(launch: Launch, timeout: float) -> str:
    if launch.url is not None:
        return f"{launch.seconds:.0f} 秒就緒"
    if launch.timed_out:
        return f"{timeout / 60:.0f} 分鐘內沒有就緒，停掉了"
    return f"在第 {launch.seconds:.0f} 秒結束了（代碼 {launch.exit_code}），還沒就緒"


def launch_checks(first: Launch, second: Launch | None) -> list[Check]:
    checks = [
        Check("第一次啟動：安裝執行環境並建立索引", first.provisioned and first.indexed,
              f"安裝{'有' if first.provisioned else '沒有'}執行，索引{'有' if first.indexed else '沒有'}建立"),
        Check("第一次啟動：伺服器就緒", first.url is not None, ready_text(first, FIRST_TIMEOUT)),
    ]
    if second is not None:
        checks += [
            Check("第二次啟動：沒有重新安裝或重建索引", not (second.provisioned or second.indexed),
                  "沒有" if not (second.provisioned or second.indexed) else "又做了一次"),
            Check("第二次啟動：伺服器就緒", second.url is not None, ready_text(second, SECOND_TIMEOUT)),
        ]
    return checks


def _status(answer: Answer) -> str:
    return f"HTTP {answer.status}" if answer.status is not None else answer.body.decode("utf-8", errors="replace")


def endpoint_checks(answers: Mapping[str, Answer], version: str) -> list[Check]:
    health = answers["health"]
    openapi = answers["openapi"].json()
    info = openapi.get("info") if isinstance(openapi, dict) else None
    reported = info.get("version") if isinstance(info, dict) else None
    meta = answers["meta"].json()
    counties = meta.get("counties") if isinstance(meta, dict) else None
    county_count = len(counties) if isinstance(counties, list) else 0
    estimate = answers["estimate"].json()
    amount = estimate.get("estimated_amount") if isinstance(estimate, dict) else None
    scan = answers["scan"].json()
    results = scan.get("results") if isinstance(scan, dict) else None
    amounts = {str(r.get("scheme_id")): r.get("estimated_amount") for r in results or [] if isinstance(r, dict)}
    events = answers["chat"].events()
    cited = next((e["citations"] for e in events if e.get("type") == "citations"), None)
    cited_count = len(cited) if isinstance(cited, list) else 0
    finished = bool(events) and events[-1].get("type") == "done"
    home = answers["home"]
    return [
        Check("health", health.status == 200 and health.json() == {"ok": True}, _status(health)),
        Check("版本號是這一版", reported == version, f"回 {reported!r}"),
        Check("縣市清單", county_count == 22, f"{_status(answers['meta'])}，{county_count} 個縣市"),
        Check("試算金額", amount == ESTIMATE_AMOUNT, f"{_status(answers['estimate'])}，{amount} 元（應該是 {ESTIMATE_AMOUNT}）"),
        Check("補助健檢的金額", amounts == SCAN_AMOUNTS, f"{_status(answers['scan'])}，{amounts}"),
        Check("問答：沒有金鑰時列出法規原文", finished and cited_count > 0,
              f"{_status(answers['chat'])}，{cited_count} 則依據，{'有' if finished else '沒有'}正常結束"),
        Check("首頁", home.status == 200 and b'<div id="app">' in home.body, _status(home)),
    ]


def summary_markdown(version: str, checks: Sequence[Check], facts: Sequence[str]) -> str:
    failed = [check for check in checks if not check.ok]
    verdict = f"全部通過（{len(checks)} 項）" if not failed else f"{len(failed)} 項沒過（共 {len(checks)} 項）"
    lines = [f"## 乾淨環境首次啟動：{release_zip.PRODUCT} {version}", "", verdict, "",
             "| 檢查 | 結果 | 說明 |", "| --- | --- | --- |"]
    for check in checks:
        detail = check.detail.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {check.name} | {'通過' if check.ok else '**沒過**'} | {detail} |")
    lines.append("")
    lines += [f"- {fact}" for fact in facts]
    lines += ["- 這一步看不到的：LLM 寫的白話回答與真的嵌入模型（沒有設金鑰與服務）", ""]
    return "\n".join(lines)


def http(url: str, payload: object = None) -> Answer:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            return Answer(response.status, response.read())
    except urllib.error.HTTPError as e:
        return Answer(e.code, e.read())
    except (OSError, ValueError) as e:
        return Answer(None, f"{type(e).__name__}: {e}".encode())


def ask_all(url: str) -> dict[str, Answer]:
    return {
        "health": http(f"{url}/api/health"),
        "openapi": http(f"{url}/openapi.json"),
        "meta": http(f"{url}/api/meta"),
        "estimate": http(f"{url}/api/estimate", ESTIMATE),
        "scan": http(f"{url}/api/scan", PROFILE),
        "chat": http(f"{url}/api/chat", QUESTION),
        "home": http(f"{url}/"),
    }


def spawn(command: Sequence[str], cwd: Path, output: IO[bytes]) -> subprocess.Popen[bytes]:
    env = clean_env(os.environ, python_folder())
    if sys.platform == "win32":
        return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output,
                            stderr=subprocess.STDOUT, start_new_session=True)


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(60)
    time.sleep(1)


def launch(root: Path, label: str, port: int, out: Path, timeout: float) -> tuple[Launch, subprocess.Popen[bytes]]:
    console = out / f"{label}-console.log"
    result = Launch(label)
    started = time.monotonic()
    with console.open("wb") as output:
        process = spawn(launch_command(root, port), root, output)
    while True:
        time.sleep(0.5)
        result.seconds = round(time.monotonic() - started, 1)
        ended = process.poll()
        read_console(result, console.read_bytes().decode("utf-8", errors="replace"))
        if result.url is not None:
            break
        if ended is not None:
            result.exit_code = ended
            break
        if result.seconds > timeout:
            result.timed_out = True
            break
    print(f"{label}：{asdict(result)}", flush=True)
    return result, process


def tree_facts(root: Path) -> str:
    total = files = longest = 0
    for directory, _dirs, names in os.walk(root):
        for name in names:
            path = os.path.join(directory, name)
            files += 1
            with contextlib.suppress(OSError):
                total += os.path.getsize(path)
            longest = max(longest, len(path) - len(str(root)) - 1)
    return f"安裝後的資料夾：{total / 1024 ** 2:.0f} MiB，{files:,} 個檔案，資料夾以下最長的路徑 {longest} 字元"


class Run:
    def __init__(self, zip_path: Path, version: str, sums: Path, out: Path, port: int) -> None:
        self.zip_path = zip_path
        self.version = version
        self.sums = sums
        self.out = out
        self.port = port
        self.root = out / "extracted" / release_zip.NAME
        self.checks: list[Check] = []
        self.facts: list[str] = [f"系統：{sys.platform}"]

    def check(self, *checks: Check) -> bool:
        self.checks += checks
        for check in checks:
            print(f"{'通過' if check.ok else '沒過'}：{check.name}：{check.detail}", flush=True)
        return all(check.ok for check in checks)

    def go(self) -> None:
        if not self.check(sums_check(self.zip_path, self.sums)):
            return
        shutil.rmtree(self.root.parent, ignore_errors=True)
        with zipfile.ZipFile(self.zip_path) as archive:
            archive.extractall(self.root.parent)
        problems = release_zip.check(self.zip_path)
        if not self.check(Check("發布包的結構", not problems, "；".join(problems) or "必要的檔案都在")):
            return

        first, process = launch(self.root, "first", self.port, self.out, FIRST_TIMEOUT)
        try:
            if first.url is not None:
                self.check(*endpoint_checks(ask_all(first.url), self.version))
        finally:
            stop(process)
        second = None
        if first.url is not None:
            second, process = launch(self.root, "second", self.port, self.out, SECOND_TIMEOUT)
            stop(process)
        self.check(*launch_checks(first, second))
        self.facts.append(tree_facts(self.root))

    def finish(self) -> bool:
        shutil.rmtree(self.root.parent, ignore_errors=True)
        results = {"version": self.version, "zip": self.zip_path.name, "facts": self.facts,
                   "checks": [asdict(check) for check in self.checks]}
        (self.out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        text = summary_markdown(self.version, self.checks, self.facts)
        (self.out / "summary.md").write_text(text, encoding="utf-8")
        step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if step_summary:
            with open(step_summary, "a", encoding="utf-8") as f:
                f.write(text)
        print(text, flush=True)
        return bool(self.checks) and all(check.ok for check in self.checks)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.first_launch", description="乾淨環境首次啟動")
    parser.add_argument("zip", type=Path, help="發布包，例如 subsidy-agent-v0.1.1.106.zip")
    parser.add_argument("version", help="版本號，例如 v0.1.1.106；CI 用 ci")
    parser.add_argument("--sums", type=Path, required=True, help="同一個版本的 SHA256SUMS")
    parser.add_argument("--out", type=Path, required=True, help="放結果與視窗輸出的資料夾")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if args.zip.name != release_zip.zip_name(args.version):
        parser.error(f"{args.zip.name} 不是 {args.version} 的發布包（應該是 {release_zip.zip_name(args.version)}）")
    args.out.mkdir(parents=True, exist_ok=True)
    run = Run(args.zip.resolve(), args.version, args.sums.resolve(), args.out.resolve(), args.port)
    try:
        run.go()
    except Exception as e:
        run.check(Check("腳本跑完", False, f"{type(e).__name__}: {e}"))
    return 0 if run.finish() else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
