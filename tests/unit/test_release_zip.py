import subprocess
import zipfile
from pathlib import Path

import pytest

from tools import release_zip

ROOT = Path(__file__).resolve().parents[2]
TOP = release_zip.NAME
VERSION = "ci"
ZIP = release_zip.zip_name(VERSION)


def _zip(path: Path, names: list[str], *, empty: tuple[str, ...] = (), version: str = VERSION) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            data = b"" if name in empty else (f"{version}\n".encode() if name.endswith("/VERSION") else b"x")
            archive.writestr(name, data)
    return path


def _good(*extra: str) -> list[str]:
    return [f"{TOP}/{rel}" for rel in [*release_zip.REQUIRED, "backend/app/__init__.py", *extra]]


class TestCheck:
    def test_complete_package_passes(self, tmp_path):
        assert release_zip.check(_zip(tmp_path / ZIP, _good())) == []

    def test_missing_and_empty_required_files_fail(self, tmp_path):
        names = [name for name in _good() if name != f"{TOP}/LICENSE"]
        archive = _zip(tmp_path / ZIP, names, empty=(f"{TOP}/start.py",))

        assert release_zip.check(archive) == [
            f"必要的檔案是空的：{TOP}/start.py",
            f"缺少必要的檔案：{TOP}/LICENSE",
        ]

    def test_files_outside_the_top_folder_fail(self, tmp_path):
        (problem,) = release_zip.check(_zip(tmp_path / ZIP, [*_good(), "README.txt"]))

        assert "README.txt" in problem

    def test_empty_zip_fails(self, tmp_path):
        assert release_zip.check(_zip(tmp_path / ZIP, [])) == ["zip 是空的"]

    @pytest.mark.parametrize("planted", release_zip.PLANTED)
    def test_every_planted_file_fails(self, tmp_path, planted):
        (problem,) = release_zip.check(_zip(tmp_path / ZIP, _good(planted)))

        assert problem.startswith(f"不該打包：{TOP}/{planted}（")

    @pytest.mark.parametrize("extra", [
        "backend/eval/golden.yaml",
        "backend/requirements-dev.txt",
        "backend/app_old/x.py",
        "frontend/src/main.ts",
        "tests/unit/test_engine.py",
        "CLAUDE.md",
    ])
    def test_files_outside_the_whitelist_fail(self, tmp_path, extra):
        assert release_zip.check(_zip(tmp_path / ZIP, _good(extra))) == [
            f"不該打包：{TOP}/{extra}（不在 TRACKED_PATHS 裡）"]

    def test_long_leak_list_is_cut(self, tmp_path):
        extra = [f"tests/{i}.py" for i in range(release_zip.MAX_LISTED + 5)]

        problems = release_zip.check(_zip(tmp_path / ZIP, _good(*extra)))

        assert len(problems) == release_zip.MAX_LISTED + 1
        assert problems[-1] == "不該打包的還有 5 個，沒有列出"

    def test_name_must_carry_the_packaged_version(self, tmp_path):
        assert release_zip.check(_zip(tmp_path / "subsidy-agent-v0.1.1.106.zip", _good())) == [
            f"zip 檔名的版本 v0.1.1.106 和 {TOP}/backend/VERSION 的 ci 不同"]
        (problem,) = release_zip.check(_zip(tmp_path / "python-2-ci.zip", _good()))
        assert "檔名應該是 subsidy-agent-<版本>.zip" in problem


@pytest.mark.parametrize("data, problem", [
    (b"@echo off\r\n", None),
    (b"\xef\xbb\xbf@echo off\r\n", "BOM"),
    ("rem 中文\r\n".encode(), "ASCII"),
    (b"@echo off\n", "CRLF"),
])
def test_batch_files_must_be_readable_by_cmd(data, problem):
    problems = release_zip.batch_file_problems(data)

    assert problems == [] if problem is None else problem in problems[0]


class TestBuild:
    @pytest.fixture
    def repo(self, tmp_path):
        repo = tmp_path / "repo"
        for rel in ("backend/app/main.py", "backend/ingest/build_index.py", "backend/requirements.txt",
                    "backend/.env.example", "reference/sources.yaml", "reference/laws/住宅法.html", "LICENSE", "NOTICE",
                    "tests/unit/test_x.py", "frontend/dist/index.html"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(f"{rel}\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", ".", ":!frontend/dist"], cwd=repo, check=True)
        return repo

    def test_built_zip_passes_its_own_check(self, repo, tmp_path):
        archive = release_zip.build("v0.1.1.106", repo, tmp_path / "build")

        assert archive.name == "subsidy-agent-v0.1.1.106.zip"
        assert release_zip.check(archive) == []
        with zipfile.ZipFile(archive) as opened:
            names = opened.namelist()
            assert opened.read(f"{TOP}/backend/VERSION") == b"v0.1.1.106\n"
        assert f"{TOP}/reference/laws/住宅法.html" in names
        assert not [name for name in names if "tests" in name]

    def test_runtime_data_never_gets_in(self, repo, tmp_path):
        assert len(release_zip.plant(repo)) == len(release_zip.PLANTED)

        assert release_zip.check(release_zip.build(VERSION, repo, tmp_path / "build")) == []

    def test_planting_never_overwrites(self, repo):
        (repo / "backend" / ".env").write_text("DASHSCOPE_API_KEY=x\n", encoding="utf-8")

        release_zip.plant(repo)

        assert (repo / "backend" / ".env").read_text(encoding="utf-8") == "DASHSCOPE_API_KEY=x\n"

    def test_same_content_builds_the_same_zip(self, repo, tmp_path):
        first = release_zip.build(VERSION, repo, tmp_path / "a").read_bytes()

        assert release_zip.build(VERSION, repo, tmp_path / "b").read_bytes() == first

    def test_needs_a_built_frontend(self, repo, tmp_path):
        (repo / "frontend" / "dist" / "index.html").unlink()

        with pytest.raises(ValueError, match="npm run build"):
            release_zip.build(VERSION, repo, tmp_path / "build")

    @pytest.mark.parametrize("version", ["", "../x", "v1 2", "-x"])
    def test_version_must_be_a_safe_file_name(self, repo, tmp_path, version):
        with pytest.raises(ValueError, match="不能當檔名"):
            release_zip.build(version, repo, tmp_path / "build")


class TestStarterFiles:
    def test_windows_files_have_the_line_endings_and_encoding_windows_reads(self):
        assert release_zip.batch_file_problems(release_zip._starter("start.bat", VERSION)) == []
        readme = release_zip._starter("README.txt", "v0.1.1.106")
        assert readme.startswith(b"\xef\xbb\xbf")
        assert readme.replace(b"\r\n", b"").count(b"\n") == 0
        assert "補貼查詢助手 v0.1.1.106" in readme.decode("utf-8-sig")

    def test_every_tracked_path_is_in_the_repo(self):
        assert [path for path in release_zip.TRACKED_PATHS if not (ROOT / path).exists()] == []
