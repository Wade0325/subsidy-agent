import io
import subprocess

import pytest
from tests.support.git_repo import commit, git, new_repo, push, with_push_hook

from tools import personal_data, uploads

ZERO = "0" * 40

# 都拆開寫：整串寫在一起的話，這個檔案自己就過不了檢查
EMAIL = "somebody" + "@gmail.com"
PHONE = "0912" + "345678"
NATIONAL_ID = "A12345" + "6789"
LAN = "192.168" + ".1.20"
WINDOWS_HOME = "C:" + "\\Users\\王明"
KEY = "sk-" + "a1b2c3d4" * 4


def _kinds(text: str) -> list[str]:
    return [found.kind for found in personal_data.find(text)]


@pytest.mark.parametrize("text, kind", [
    (EMAIL, "信箱"),
    (f"聯絡我：{EMAIL}。", "信箱"),
    ("wang" + "@mail.company.com.tw", "信箱"),
    (PHONE, "手機"),
    ("0912" + "-345-678", "手機"),
    ("0912" + "-345678", "手機"),
    ("09" + "-12345678", "手機"),
    ("+886 912" + " 345 678", "手機"),
    ("+886-9" + "-1234-5678", "手機"),
    ("Tel.0912" + "-345-678", "手機"),
    (f"身分證{NATIONAL_ID}，", "身分證字號"),
    (NATIONAL_ID.lower(), "身分證字號"),
    ("A80000" + "0014", "身分證字號"),
    (LAN, "內部網路位址"),
    ("http://10.0" + ".0.5:8080/v1", "內部網路位址"),
    ("172.31" + ".0.9", "內部網路位址"),
    ("100.101" + ".102.103", "內部網路位址"),
    ("10.10" + ".10.2/24", "內部網路位址"),
    ("10.10" + ".10.2/32", "內部網路位址"),
    ("10.10" + ".10.2/31", "內部網路位址"),
    (f"http://{LAN}/2024/x", "內部網路位址"),
    (f"http://{LAN}/99", "內部網路位址"),
    (f"http://app.{LAN}.nip.io", "內部網路位址"),
    ("http://gpu.tail1234" + ".ts.net:8081", "內部網路位址"),
    (WINDOWS_HOME, "使用者資料夾"),
    (("C:" + "\\Users\\wang\\repo").replace("\\", "\\\\"), "使用者資料夾"),
    ("c:" + "/users/wang/repo", "使用者資料夾"),
    ("file:///c%3A/Users" + "/wang/repo", "使用者資料夾"),
    ("file:///C:/Users" + "/%E7%8E%8B%E6%98%8E/repo", "使用者資料夾"),
    ("/c/Users" + "/wang", "使用者資料夾"),
    ("/mnt/c/Users" + "/wang", "使用者資料夾"),
    ("檔案在/home" + "/wang/repo", "使用者資料夾"),
    ("/Users" + "/wang/repo", "使用者資料夾"),
    ("\\\\wsl.localhost\\Ubuntu\\home" + "\\wang\\repo", "使用者資料夾"),
    ("\\\\wsl$\\Ubuntu\\home" + "\\wang", "使用者資料夾"),
    (f"DASHSCOPE_API_KEY={KEY}", "金鑰"),
    ("gsk_" + "a1B2" * 13, "金鑰"),
    ("ghp_" + "a1B2" * 9, "金鑰"),
    ("github_pat_" + "a1B2" * 12, "金鑰"),
    ("AKIA" + "ABCD1234" * 2, "金鑰"),
    ("AIza" + "a1B2c" * 7, "金鑰"),
    ("hf_" + "a1B2" * 9, "金鑰"),
    ("tskey-auth-" + "a1B2" * 3 + "-c3D4" * 3, "金鑰"),
    ("-----BEGIN OPENSSH" + " PRIVATE KEY-----", "金鑰"),
    ("-----BEGIN PGP" + " PRIVATE KEY BLOCK-----", "金鑰"),
])
def test_finds_personal_and_sensitive_data(text, kind):
    assert _kinds(text) == [kind]


@pytest.mark.parametrize("escape", [r"\n", r"\t", r"\u8a71"])
@pytest.mark.parametrize("text, kind", [
    (EMAIL, "信箱"), (PHONE, "手機"), (NATIONAL_ID, "身分證字號"), (LAN, "內部網路位址"),
    (WINDOWS_HOME, "使用者資料夾"), ("/home" + "/wang", "使用者資料夾"), (KEY, "金鑰"),
])
def test_finds_it_right_after_an_escape_in_a_string(escape, text, kind):
    # JSON 與程式裡的字串：跳脫字元的最後一個字是英數字
    assert _kinds(f'{{"message": "電話{escape}{text}"}}') == [kind]


@pytest.mark.parametrize("text", [
    "t@example.com",
    "132046918+Wade0325@users.noreply.github.com",
    "Co-Authored-By: Claude <noreply@anthropic.com>",
    "git@github.com:Wade0325/subsidy-agent.git",
    "service@mail.moi.gov.tw",
    "uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
    "logo@2x.png",
    "http://127.0.0.1:8000",
    "0.0.0.0",
    "8.8.8.8",
    "10.0.19045",
    "10.1.2.3.4",
    "192.168.0.0/16",
    "內部網段是 10.0.0.0/8。",
    "10.0.0.0/8.",
    "192.168.x.x",
    "1922、1966、02-2312-3456",
    "0.0912345678",
    "a0912345678b",
    "D0070206",
    "/home/<帳號>/repo",
    "/home/runner/work",
    "/home/node/app",
    r"C:\Users\someone\repo",
    r"C:\Users\runneradmin\AppData\Local\Temp",
    r"C:\Users\RUNNER~1\AppData\Local\Temp",
    r"C:\Users\%USERNAME%\repo",
    r"C:\Users\…\repo",
    "/Users/$USER/repo",
    "https://www.example.com/home/wang",
    "GET /users/wang",
    "sk-...",
    "risk-assessment-for-the-rental-subsidy",
])
def test_public_values_and_placeholders_pass(text):
    assert _kinds(text) == []


def test_says_where_it_is():
    [found] = personal_data.find(f"第一行\n第二行 {EMAIL}\n")
    assert (found.line, found.column, found.kind) == (2, 5, "信箱")


def test_masks_the_whole_value():
    assert personal_data.masked(f"申請/{NATIONAL_ID}_{PHONE}.txt") == "申請/…_….txt"
    assert personal_data.masked("docs/x.md") == "docs/x.md"


def test_long_lines_do_not_take_forever():
    # 一整行的 base64 或壓縮過的程式碼
    assert personal_data.find("a1" * 1_000_000) == []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = new_repo(tmp_path / "repo")
    monkeypatch.setattr(uploads, "ROOT", repo)
    return repo


def _push(*shas: str) -> int:
    refs = "".join(f"refs/heads/topic {sha} refs/heads/topic {ZERO}\n" for sha in shas)
    return personal_data.main(["push", "origin"], stdin=io.StringIO(refs))


class TestIndex:
    def test_blocks_a_staged_file(self, repo, capsys):
        (repo / "notes.md").write_text(f"第一行\n{PHONE}\n", encoding="utf-8")
        git(repo, "add", "notes.md")
        assert personal_data.main([]) == 1
        assert "notes.md:2:1 手機" in capsys.readouterr().out

    def test_reads_what_is_staged_not_what_is_on_disk(self, repo):
        (repo / "notes.md").write_text(PHONE, encoding="utf-8")
        git(repo, "add", "notes.md")
        (repo / "notes.md").write_text("改掉了但沒有 add", encoding="utf-8")
        assert personal_data.main([]) == 1

    def test_checks_file_names_too(self, repo, capsys):
        commit(repo, {f"reference/申請書_{NATIONAL_ID}.txt": "x"})
        assert personal_data.main([]) == 1
        assert "reference/申請書_….txt 的檔名：身分證字號" in capsys.readouterr().out

    def test_skips_the_contents_of_binary_files(self, repo):
        (repo / "photo.png").write_bytes(b"\x89PNG\0" + EMAIL.encode())
        git(repo, "add", "photo.png")
        assert personal_data.main([]) == 0

    def test_reads_utf16_files(self, repo, capsys):
        # Windows PowerShell 的 > 存出來的檔案
        (repo / "output.txt").write_bytes(f"第一行\r\n{PHONE}\r\n".encode("utf-16"))
        git(repo, "add", "output.txt")
        assert personal_data.main([]) == 1
        assert "output.txt:2:" in capsys.readouterr().out

    def test_counts_every_problem_even_when_the_list_is_cut_short(self, repo, capsys):
        commit(repo, {"docs/x.md": f"{PHONE}\n" * (uploads.MAX_LISTED + 5)})
        assert personal_data.main([]) == 1
        out = capsys.readouterr().out
        assert out.count("手機") == uploads.MAX_LISTED
        assert "還有 5 個" in out

    def test_passes_a_clean_repo(self, repo, capsys):
        commit(repo, {"docs/空的.md": "", "docs/x.md": "t@example.com"})
        assert personal_data.main([]) == 0
        assert "3 個檔案" in capsys.readouterr().out


class TestPush:
    @pytest.mark.parametrize("who", ["GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"])
    def test_blocks_a_personal_email_on_the_commit(self, repo, monkeypatch, capsys, who):
        monkeypatch.setenv(who, EMAIL)
        head = commit(repo, {"docs/x.md": "x"})
        assert _push(head) == 1
        out = capsys.readouterr().out
        assert f"commit {git(repo, 'rev-parse', '--short', head)} 的作者或提交者：信箱" in out
        assert "--reset-author" in out
        assert "@example.com" not in out  # 舉例用的提示，不是要拿來當作者信箱

    def test_lists_each_commit_once(self, repo, capsys):
        # 作者與提交者通常是同一個人
        assert _push(commit(repo, {"docs/x.md": "x"}, email=EMAIL)) == 1
        assert capsys.readouterr().out.count("的作者或提交者") == 1

    def test_blocks_personal_data_in_the_commit_message(self, repo, capsys):
        head = commit(repo, {"docs/x.md": "x"}, message=f"標題\n\n打 {PHONE} 找我")
        assert _push(head) == 1
        out = capsys.readouterr().out
        assert "的訊息第 3 行：手機" in out
        assert "--reset-author" not in out

    def test_blocks_a_file_that_a_later_commit_cleaned_up(self, repo, capsys):
        added = commit(repo, {"docs/x.md": LAN})
        head = commit(repo, {"docs/x.md": "<內部網路位址>"})
        assert _push(head) == 1
        out = capsys.readouterr().out
        assert "docs/x.md:1:1 內部網路位址" in out
        assert git(repo, "rev-parse", "--short", added) in out
        assert "push 已經取消" in out

    def test_never_repeats_what_it_found(self, repo, capsys):
        # CI 的執行紀錄也是公開的
        secrets = (EMAIL, PHONE, NATIONAL_ID, LAN, WINDOWS_HOME, KEY)
        text = "\n".join(secrets)
        assert _push(commit(repo, {f"docs/{NATIONAL_ID}.md": text}, message=text, email=EMAIL)) == 1
        out = capsys.readouterr().out
        for secret in (*secrets, "somebody", "王明"):
            assert secret not in out

    def test_checks_files_changed_while_resolving_a_merge(self, repo):
        git(repo, "checkout", "-q", "-b", "side")
        commit(repo, {"docs/a.md": "a"})
        git(repo, "checkout", "-q", "main")
        commit(repo, {"docs/b.md": "b"})
        git(repo, "merge", "-q", "--no-commit", "--no-ff", "side")
        assert _push(commit(repo, {"docs/c.md": PHONE})) == 1

    def test_skips_only_what_that_remote_already_has(self, repo):
        # 私有的備份 repo 也可能是這個 checkout 的遠端
        old = commit(repo, {"docs/x.md": PHONE}, email=EMAIL)
        head = commit(repo, {"docs/x.md": "x"})
        git(repo, "update-ref", "refs/remotes/backup/old", old)
        assert _push(head) == 1
        git(repo, "update-ref", "refs/remotes/origin/old", old)
        assert _push(head) == 0

    def test_checks_every_ref(self, repo):
        clean = commit(repo, {"docs/x.md": "x"})
        git(repo, "checkout", "-q", "-b", "other")
        assert _push(clean, commit(repo, {"docs/y.md": PHONE})) == 1

    def test_checks_the_person_who_made_an_annotated_tag(self, repo, capsys):
        # commit 已經在遠端上，新的只有 tag
        git(repo, "tag", "-a", "v1", "-m", "x", email=EMAIL)
        tag = git(repo, "rev-parse", "v1")
        assert _push(tag) == 1
        assert f"tag {tag[:7]} 第 4 行：信箱" in capsys.readouterr().out

    def test_passes_clean_commits(self, repo, capsys):
        assert _push(commit(repo, {"docs/x.md": "x"})) == 0
        assert "1 個檔案與 1 個 commit" in capsys.readouterr().out

    def test_deleting_a_remote_branch_uploads_nothing(self, repo):
        line = f"(delete) {ZERO} refs/heads/topic {git(repo, 'rev-parse', 'HEAD')}\n"
        assert personal_data.main(["push", "origin"], stdin=io.StringIO(line)) == 0

    def test_input_it_cannot_read_blocks_the_push(self, repo, capsys):
        assert personal_data.main(["push", "origin"], stdin=io.StringIO("refs/heads/topic\n")) == 1
        assert "看不懂" in capsys.readouterr().out


class TestCommits:
    @pytest.fixture(autouse=True)
    def same_repo(self, monkeypatch):
        monkeypatch.setenv("REPO", "owner/repo")
        monkeypatch.setenv("HEAD_REPO", "owner/repo")

    def test_checks_every_commit_of_the_pr(self, repo, capsys):
        base = git(repo, "rev-parse", "HEAD")
        commit(repo, {"docs/x.md": KEY})
        head = commit(repo, remove=("docs/x.md",), email=EMAIL)
        assert personal_data.main(["commits", base, head]) == 1
        out = capsys.readouterr().out
        assert "docs/x.md:1:1 金鑰" in out
        assert "的作者或提交者：信箱" in out
        assert "撤銷" in out

    def test_people_who_send_a_pr_from_a_fork_choose_their_own_email(self, repo, monkeypatch):
        monkeypatch.setenv("HEAD_REPO", "someone/fork")
        base = git(repo, "rev-parse", "HEAD")
        head = commit(repo, {"docs/x.md": "x"}, email=EMAIL, message=f"標題\n\nSigned-off-by: s <{EMAIL}>")
        assert personal_data.main(["commits", base, head]) == 0
        head = commit(repo, {"docs/x.md": EMAIL})
        assert personal_data.main(["commits", base, head]) == 1

    def test_people_who_send_a_pr_from_a_fork_do_not_choose_for_others(self, repo, monkeypatch, capsys):
        monkeypatch.setenv("HEAD_REPO", "someone/fork")
        base = git(repo, "rev-parse", "HEAD")
        head = commit(repo, {"docs/x.md": "x"}, email=EMAIL, message=f"標題\n\nwang{EMAIL} 回報的")
        assert personal_data.main(["commits", base, head]) == 1
        assert "的訊息第 3 行：信箱" in capsys.readouterr().out

    def test_unknown_revision_blocks(self, repo, capsys):
        assert personal_data.main(["commits", "no-such-base", "HEAD"]) == 1
        assert "git 失敗" in capsys.readouterr().out


class TestFile:
    def test_checks_text_before_it_is_posted(self, tmp_path, capsys):
        body = tmp_path / "body.md"
        body.write_text(f"## 證據\n\n{WINDOWS_HOME}\\repo", encoding="utf-8")
        assert personal_data.main(["file", str(body)]) == 1
        assert "body.md:3:10 使用者資料夾" in capsys.readouterr().out

        body.write_text("## 證據\n", encoding="utf-8")
        assert personal_data.main(["file", str(body)]) == 0

    def test_missing_file_is_not_a_pass(self, tmp_path):
        assert personal_data.main(["file", str(tmp_path / "typo.md")]) == 1


@pytest.mark.parametrize("args", [["bogus"], ["push"], ["file"], ["commits", "main"]])
def test_unknown_command_is_a_usage_error(args):
    assert personal_data.main(args) == 2


def test_pre_push_hook_stops_the_push(tmp_path):
    work, remote = with_push_hook(tmp_path)
    commit(work, {"README.md": "x"}, email=EMAIL)
    code, output = push(work)
    assert code != 0, output
    assert "的作者或提交者：信箱" in output
    refs = subprocess.run(["git", "for-each-ref"], cwd=remote, check=True, capture_output=True)
    assert refs.stdout == b""


def test_pre_push_hook_reports_both_checks_at_once(tmp_path):
    work, _ = with_push_hook(tmp_path)
    commit(work, {"backend/app.db": "x", "docs/x.md": PHONE})
    code, output = push(work)
    assert code != 0, output
    assert "backend/app.db：資料庫" in output
    assert "docs/x.md:1:1 手機" in output
