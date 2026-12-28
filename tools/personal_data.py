"""找要上 GitHub 的文字裡有沒有個人資料與敏感資料，包括 commit 的作者信箱。

圖片與 PDF 裡的字、姓名與地址查不到，要自己看過。只印開頭兩個字：CI 的執行紀錄也是公開的。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import TextIO

from tools import folders

PUBLIC_DOMAINS = ("example.com", "example.net", "example.org", "github.com", "gov.tw")
INTERNAL_NETWORKS = tuple(ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"))
PLACEHOLDER_USERS = frozenset({"someone", "runner", "vscode"})

EMAIL = "信箱"


def _public_email(address: str) -> bool:
    local, _, domain = address.lower().rpartition("@")
    return local in ("noreply", "no-reply") or f".{domain}".endswith(tuple(f".{d}" for d in PUBLIC_DOMAINS))


def _not_internal(address: str) -> bool:
    try:
        ip = ip_address(address)
    except ValueError:
        return True
    return not any(ip in network for network in INTERNAL_NETWORKS)


def _placeholder_user(name: str) -> bool:
    return name.lower() in PLACEHOLDER_USERS or name[0] in "$%."


@dataclass(frozen=True)
class Rule:
    kind: str
    pattern: re.Pattern[str]  # 第一組是要遮住的部分
    public: Callable[[str], bool] = lambda value: False


RULES = (
    # 開頭的 (?<!…) 也讓很長的一行只掃一次
    Rule(EMAIL, re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})"),
         _public_email),
    Rule("手機", re.compile(r"(?<![0-9A-Za-z.])((?:\+?886[ -]?|0)9[0-9]{2}[ -]?[0-9]{3}[ -]?[0-9]{3})(?![0-9A-Za-z])")),
    Rule("身分證字號", re.compile(r"(?<![0-9A-Za-z])([A-Z][1289][0-9]{8})(?![0-9A-Za-z])")),
    # 後面接「/數字」的是網段，不是哪一台機器
    Rule("內部網路位址", re.compile(r"(?<![0-9A-Za-z.])([0-9]{1,3}(?:\.[0-9]{1,3}){3})(?![0-9A-Za-z]|[./][0-9])"),
         _not_internal),
    Rule("內部網路位址", re.compile(r"(?<![A-Za-z0-9.-])((?:[A-Za-z0-9-]+\.)+ts\.net)(?![A-Za-z0-9-])")),
    Rule("使用者資料夾", re.compile(
        r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]{1,2}[Uu]sers|(?<![A-Za-z0-9_.])(?:(?:/mnt)?/[a-z])?/(?:Users|home))"
        r"[\\/]{1,2}([^\\/\s\"'`<>|:*?,;()\[\]{}，。、；：（）「」]+)"), _placeholder_user),
    Rule("金鑰", re.compile(
        r"(?<![A-Za-z0-9])(sk-[A-Za-z0-9_-]{20,}|gh[a-z]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
        r"|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}|hf_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")),
)


@dataclass(frozen=True)
class Found:
    line: int
    kind: str
    shown: str


def find(text: str) -> list[Found]:
    found = [Found(text.count("\n", 0, m.start(1)) + 1, rule.kind, f"{m[1][:2]}…")
             for rule in RULES for m in rule.pattern.finditer(text) if not rule.public(m[1])]
    return sorted(found, key=lambda f: f.line)


def masked(text: str) -> str:
    for rule in RULES:
        text = rule.pattern.sub(
            lambda m, rule=rule: m[0] if rule.public(m[1]) else m[0].replace(m[1], f"{m[1][:2]}…"), text)
    return text


def _git(*args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], cwd=folders.ROOT, input=stdin, capture_output=True, check=True).stdout


def _fields(out: bytes) -> list[str]:
    return [field for field in out.decode("utf-8", errors="replace").split("\0") if field]


def _index_blobs() -> dict[tuple[str, str], None]:
    entries = (entry.split("\t", 1) for entry in _fields(_git("ls-files", "-s", "-z")))
    return dict.fromkeys((path, info.split()[1]) for info, path in entries)


def _changed_blobs(revs: Sequence[str]) -> dict[tuple[str, str], None]:
    fields = _fields(_git("log", "--format=", "--raw", "--no-abbrev", "-z", "-m", "--no-renames",
                          "--diff-filter=ACMRT", "--no-show-signature", *revs))
    return dict.fromkeys((path, info.split()[3])
                         for info, path in zip(fields[::2], fields[1::2], strict=True))


def _text(content: bytes) -> str:
    """二進位檔當成空的。"""
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):  # Windows PowerShell 的 > 存成 UTF-16
        return content.decode("utf-16", errors="replace")
    return "" if b"\0" in content else content.decode("utf-8", errors="replace")


def _file_problems(blobs: Iterable[tuple[str, str]], revs: Sequence[str] | None = None) -> list[str]:
    blobs = list(blobs)
    out = _git("cat-file", "--batch", stdin="".join(f"{blob}\n" for _, blob in blobs).encode())
    problems, start = [], 0
    for path, _ in blobs:
        header_end = out.index(b"\n", start)
        _, _, size = out[start:header_end].split()
        content = out[header_end + 1:header_end + 1 + int(size)]
        start = header_end + 1 + int(size) + 1
        found = [f"  {masked(path)} 的檔名：{f.kind}（{f.shown}）" for f in find(path)]
        found += [f"  {masked(path)} 第 {f.line} 行：{f.kind}（{f.shown}）" for f in find(_text(content))]
        if found and revs is not None:
            found.append(f"      新增或改過它的 commit：{'、'.join(folders.commits_touching(path, revs))}")
        problems += found
    return problems


def _commit_problems(commits: Sequence[str], *, emails: bool = True) -> tuple[list[str], list[str]]:
    identity, message = [], []
    for commit in commits:
        sha, who, text = commit.split("\x01")
        if emails:
            identity += dict.fromkeys(f"  commit {sha} 的作者或提交者：{f.kind}（{f.shown}）" for f in find(who))
        message += [f"  commit {sha} 的訊息第 {f.line} 行：{f.kind}（{f.shown}）"
                    for f in find(text) if emails or f.kind != EMAIL]
    return identity, message


_EXAMPLE_HINT = """舉例時寫成看得出是假的：信箱用 @example.com，路徑用 <使用者名稱>，位址用 <內部網路位址>。"""

_PUSH_REMEDY = """這次 push 已經取消，什麼都還沒上傳。改寫這些 commit 之後再 push；
後來的 commit 拿掉了也一樣要改寫：推上去的是每一個 commit。"""

_PR_REMEDY = """這些已經在 GitHub 上了。改寫這個分支的 commit 再推一次，但舊的 commit 用 SHA 還是看得到：
金鑰立刻撤銷、換新的，其他的照 https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository 處理。"""

_IDENTITY_REMEDY = """作者的名稱與信箱是公開的。改用 https://github.com/settings/emails 上寫的 noreply 信箱，再重寫還沒推的 commit：
  git config user.name "<GitHub 帳號>"
  git config user.email "<ID>+<GitHub 帳號>@users.noreply.github.com"
  git rebase --exec "git commit --amend --no-edit --reset-author" origin/main"""


def _report(checked: str, problems: Sequence[str], *remedies: str) -> int:
    if not problems:
        print(f"個人資料：{checked}裡沒有找到")
        return 0
    print("個人資料（tools/personal_data.py）：找到不能上 GitHub 的內容")
    print("\n".join(problems[:folders.MAX_LISTED]))
    if len(problems) > folders.MAX_LISTED:
        print(f"  ……還有 {len(problems) - folders.MAX_LISTED} 個")
    print("\n".join(remedies))
    return 1


def _check_commits(revs: Sequence[str], remedy: str, *, emails: bool = True) -> int:
    commits = _fields(_git("log", "-z", "--format=%h%x01%an <%ae>%n%cn <%ce>%x01%B", "--no-show-signature", *revs))
    blobs = _changed_blobs(revs)
    identity, message = _commit_problems(commits, emails=emails)
    content = [*message, *_file_problems(blobs, revs)]
    return _report(f"{len(blobs)} 個檔案與 {len(commits)} 個 commit ", [*identity, *content],
                   remedy, *([_EXAMPLE_HINT] if content else []), *([_IDENTITY_REMEDY] if identity else []))


def _check_file(name: str) -> int:
    path = Path(name)
    problems = [f"  {path.name} 第 {f.line} 行：{f.kind}（{f.shown}）"
                for f in find(path.read_text(encoding="utf-8"))]
    return _report(f"{path.name} ", problems, _EXAMPLE_HINT)


def main(argv: Sequence[str] | None = None, stdin: TextIO | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if not args:
            blobs = _index_blobs()
            return _report(f"{len(blobs)} 個檔案", _file_problems(blobs), _EXAMPLE_HINT)
        if args[0] == "push" and len(args) == 2:
            revs = folders.pushed_revs((stdin or sys.stdin).read())
            return _check_commits([*revs, "--not", f"--remotes={args[1]}"], _PUSH_REMEDY) if revs else 0
        if args[0] == "commits" and len(args) == 3:
            # 從 fork 來的 commit，用什麼信箱是作者自己決定的
            same_repo = os.environ.get("HEAD_REPO") == os.environ.get("REPO")
            return _check_commits([f"{args[1]}..{args[2]}"], _PR_REMEDY, emails=same_repo)
        if args[0] == "file" and len(args) == 2:
            return _check_file(args[1])
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or b"").decode("utf-8", errors="replace").strip()
        print(f"個人資料：git 失敗，當作不能上傳：{' '.join(map(str, e.cmd))}\n{stderr}")
        return 1
    except (OSError, ValueError) as e:
        print(f"個人資料：{e}，當作不能上傳")
        return 1
    print("用法：python -m tools.personal_data [push <遠端> | commits <base> <head> | file <檔案>]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
