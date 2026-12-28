"""找要上 GitHub 的文字裡有沒有個人資料與敏感資料，包括 commit 的作者信箱。

姓名、地址、圖片與 PDF 裡的字找不到，要自己看過。只印在哪裡、是哪一種，不印內容：CI 的執行紀錄也是公開的。
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from ipaddress import ip_interface, ip_network
from pathlib import Path
from typing import TextIO

from tools import uploads

PUBLIC_DOMAINS = (".example.com", ".example.net", ".example.org", ".github.com", ".gov.tw")
INTERNAL_NETWORKS = tuple(ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"))
# runner 開頭的是 GitHub 的 Linux 與 Windows 主機
PLACEHOLDER_USERS = frozenset({"someone", "user", "vscode", "node", "runner", "runneradmin", "runner~1"})


def _public_email(m: re.Match[str]) -> bool:
    local, _, domain = m[1].lower().rpartition("@")
    return local in ("noreply", "no-reply") or f".{domain}".endswith(PUBLIC_DOMAINS)


def _not_an_internal_host(m: re.Match[str]) -> bool:
    try:
        address = ip_interface(m[1] + (m[2] or ""))
    except ValueError:
        return True  # 版本號之類的
    if address.network.prefixlen < 31 and address.ip == address.network.network_address:
        return True  # 一整個網段，例如 10.0.0.0/8；/31 與 /32 指的是主機自己
    return not any(address.ip in network for network in INTERNAL_NETWORKS)


def _placeholder_user(m: re.Match[str]) -> bool:
    if re.match(r"(?:%[0-9A-Fa-f]{2}){2}", m[1]):
        return False  # 網址裡的中文名稱，例如 %E7%8E%8B
    return m[1].lower() in PLACEHOLDER_USERS or m[1][0] in "$%.…"  # %USERNAME%、$USER


@dataclass(frozen=True)
class Rule:
    kind: str
    pattern: re.Pattern[str]  # 第一組是要遮住的內容
    public: Callable[[re.Match[str]], bool] = lambda m: False


_SEP = r"(?:[\\/]{1,2}|%5[Cc]|%2[Ff])"


def _start(before: str) -> str:
    """前面不能緊接 before 裡的字元，很長的一行才只掃一次；緊接在 \\n、\\t、\\u8a71 這類跳脫字元後面的還是開頭。"""
    return rf"(?:(?<![{before}])|(?<=\\[nrt])|(?<=\\u[0-9A-Fa-f]{{4}}))"


# 0.0912… 與 10.1.2.3.4 的中間不算開頭；「Tel.」後面算
_NUMBER_START = r"(?<![0-9]\.)" + _start("0-9A-Za-z")

RULES = (
    # @2x.png 是高解析度圖片的檔名
    Rule("信箱", re.compile(
        r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@(?![0-9]x\.)(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})"), _public_email),
    Rule("手機", re.compile(
        _NUMBER_START
        + r"((?:\+?886[ -]?|0)9(?:[0-9]{2}[ -]?[0-9]{3}[ -]?[0-9]{3}|[ -]?[0-9]{4}[ -]?[0-9]{4}))(?![0-9A-Za-z])")),
    Rule("身分證字號", re.compile(_start("0-9A-Za-z") + r"([A-Za-z][1289][0-9]{8})(?![0-9A-Za-z])")),
    Rule("內部網路位址", re.compile(
        _NUMBER_START + r"([0-9]{1,3}(?:\.[0-9]{1,3}){3})"
        r"(/(?:3[0-2]|[12]?[0-9])(?![0-9A-Za-z/]|\.[0-9]))?(?![0-9A-Za-z]|\.[0-9])"), _not_an_internal_host),
    Rule("內部網路位址", re.compile(r"(?<![A-Za-z0-9.-])((?:[A-Za-z0-9-]+\.)+ts\.net)(?![A-Za-z0-9-])")),
    Rule("使用者資料夾", re.compile(
        rf"(?:{_start('A-Za-z0-9')}[A-Za-z](?::|%3[Aa]){_SEP}[Uu]sers"  # C:\Users
        rf"|wsl(?:\.localhost|\$){_SEP}[^\\/\s]+{_SEP}home"  # \\wsl.localhost\Ubuntu\home
        rf"|{_start('A-Za-z0-9_.')}(?:(?:/mnt)?/[a-z])?/(?:Users|home))"  # /home、/Users、/c/Users、/mnt/c/Users
        rf"{_SEP}([^\\/\s\"'`<>|:*?,;()\[\]{{}}，。、；：（）「」]+)"), _placeholder_user),
    Rule("金鑰", re.compile(
        _start("A-Za-z0-9") + r"(sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9]{20,}|gh[a-z]_[A-Za-z0-9]{30,}"
        r"|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}|hf_[A-Za-z0-9]{30,}"
        r"|tskey-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----)")),
)


@dataclass(frozen=True, order=True)
class Found:
    line: int
    column: int
    kind: str


def find(text: str, allowed: Collection[str] = ()) -> list[Found]:
    """allowed 是另外准許的值，用小寫寫。"""
    return sorted(
        Found(text.count("\n", 0, m.start(1)) + 1, m.start(1) - text.rfind("\n", 0, m.start(1)), rule.kind)
        for rule in RULES for m in rule.pattern.finditer(text)
        if not rule.public(m) and m[1].lower() not in allowed)


def masked(text: str) -> str:
    for rule in RULES:
        text = rule.pattern.sub(
            lambda m, rule=rule: m[0] if rule.public(m) else m[0].replace(m[1], "…"), text)
    return text


@dataclass(frozen=True)
class Problem:
    text: str
    path: str = ""  # 檔案才有，用來查是哪個 commit 放進來的


def _index_blobs() -> dict[tuple[str, str], None]:
    entries = (entry.split("\t", 1) for entry in uploads.fields(uploads.git("ls-files", "-s", "-z")))
    return dict.fromkeys((path, info.split()[1]) for info, path in entries)


def _changed_blobs(revs: Sequence[str]) -> dict[tuple[str, str], None]:
    fields = uploads.fields(uploads.git(
        "log", "--format=", "--raw", "--no-abbrev", "-z", *uploads.CHANGED_FILES, *revs))
    return dict.fromkeys((path, info.split()[3])
                         for info, path in zip(fields[::2], fields[1::2], strict=True))


def _text(content: bytes) -> str:
    """二進位檔當成空的。"""
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):  # Windows PowerShell 的 > 存成 UTF-16
        return content.decode("utf-16", errors="replace")
    return "" if b"\0" in content else content.decode("utf-8", errors="replace")


def _file_problems(blobs: Iterable[tuple[str, str]]) -> list[Problem]:
    blobs = list(blobs)
    out = uploads.git("cat-file", "--batch", stdin="".join(f"{blob}\n" for _, blob in blobs).encode())
    problems, start = [], 0
    for path, _ in blobs:
        header_end = out.index(b"\n", start)
        _, _, size = out[start:header_end].split()
        content = out[header_end + 1:header_end + 1 + int(size)]
        start = header_end + 1 + int(size) + 1
        name = masked(path)
        problems += [Problem(f"{name} 的檔名：{f.kind}", path) for f in find(path)]
        problems += [Problem(f"{name}:{f.line}:{f.column} {f.kind}", path) for f in find(_text(content))]
    return problems


def _tag_problems(shas: Sequence[str]) -> list[Problem]:
    """有註解的 tag 自己也有作者與訊息。"""
    tags = [sha for sha in shas if uploads.git("cat-file", "-t", sha).strip() == b"tag"]
    return [Problem(f"tag {sha[:7]} 第 {f.line} 行：{f.kind}")
            for sha in tags for f in find(_text(uploads.git("cat-file", "tag", sha)))]


_EXAMPLE_HINT = """舉例時寫成看得出是假的：信箱用 @example.com，路徑用 <使用者名稱>，位址用 <內部網路位址>。"""

_PUSH_REMEDY = """這次 push 已經取消，什麼都還沒上傳。改寫這些 commit 之後再 push；
後來的 commit 拿掉了也一樣要改寫：推上去的是每一個 commit。"""

_PR_REMEDY = """這些已經在 GitHub 上了。改寫這個分支的 commit 再推一次，但舊的 commit 用 SHA 還是看得到：
金鑰立刻撤銷、換新的，其他的照 https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository 處理。"""

_IDENTITY_REMEDY = """作者的名稱與信箱是公開的。改用 https://github.com/settings/emails 上寫的 noreply 信箱，再重寫還沒推的 commit：
  git config user.name "<GitHub 帳號>"
  git config user.email "<ID>+<GitHub 帳號>@users.noreply.github.com"
  git rebase --exec "git commit --amend --no-edit --reset-author" origin/main"""


def _report(checked: str, problems: Sequence[Problem], remedies: Sequence[str],
            revs: Sequence[str] | None = None) -> int:
    if not problems:
        print(f"個人資料與敏感資料：{checked}裡沒有找到")
        return 0

    def describe(problem: Problem) -> str:
        if not problem.path or revs is None:
            return f"  {problem.text}"
        return f"  {problem.text}（commit {uploads.commits_touching(problem.path, revs)}）"

    print("個人資料與敏感資料（tools/personal_data.py）：找到不能上 GitHub 的內容")
    uploads.print_listed(map(describe, problems), len(problems))
    print("\n".join(remedies))
    return 1


def _check_commits(revs: Sequence[str], remedy: str, *, emails: bool = True, shas: Sequence[str] = ()) -> int:
    """emails 是要不要查作者與提交者自己的信箱，別人的一律查；shas 是要推的 ref 指到的東西，可能是 tag。"""
    commits = uploads.fields(uploads.git(
        "log", "-z", "--format=%h%x01%an <%ae>%n%cn <%ce>%x01%ae%x01%ce%x01%B", "--no-show-signature", *revs))
    identity: list[Problem] = []
    content = _tag_problems(shas)
    for commit in commits:
        sha, people, author, committer, message = commit.split("\x01")
        if emails:
            identity += dict.fromkeys(Problem(f"commit {sha} 的作者或提交者：{f.kind}") for f in find(people))
        own = () if emails else (author.lower(), committer.lower())  # 訊息裡的 Signed-off-by 也是自己寫的
        content += [Problem(f"commit {sha} 的訊息第 {f.line} 行：{f.kind}") for f in find(message, own)]
    blobs = _changed_blobs(revs)
    content += _file_problems(blobs)
    remedies = [remedy, *([_EXAMPLE_HINT] if content else []), *([_IDENTITY_REMEDY] if identity else [])]
    return _report(f"{len(blobs)} 個檔案與 {len(commits)} 個 commit ", [*identity, *content], remedies, revs)


@uploads.fail_closed("個人資料與敏感資料")
def main(argv: Sequence[str] | None = None, stdin: TextIO | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        blobs = _index_blobs()
        return _report(f"{len(blobs)} 個檔案", _file_problems(blobs), [_EXAMPLE_HINT])
    if args[0] == "push" and len(args) == 2:
        shas = uploads.pushed_shas((stdin or sys.stdin).read())
        return _check_commits(uploads.missing_on(args[1], shas), _PUSH_REMEDY, shas=shas) if shas else 0
    if args[0] == "commits" and len(args) == 3:
        # 從 fork 來的 commit，用什麼信箱是作者自己決定的
        same_repo = os.environ.get("HEAD_REPO") == os.environ.get("REPO")
        return _check_commits([f"{args[1]}..{args[2]}"], _PR_REMEDY, emails=same_repo)
    if args[0] == "file" and len(args) == 2:
        path = Path(args[1])
        found = find(path.read_text(encoding="utf-8"))
        return _report(f"{path.name} ", [Problem(f"{path.name}:{f.line}:{f.column} {f.kind}") for f in found],
                       [_EXAMPLE_HINT])
    print("用法：python -m tools.personal_data [push <遠端> | commits <base> <head> | file <檔案>]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
