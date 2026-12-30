"""語料清冊（reference/sources.yaml）要和實際放進語料的檔案對得起來（ADR 0008）。"""

from __future__ import annotations

import yaml

from app.chat.parse import CORPUS, REFERENCE_DIR

_REGISTRY = yaml.safe_load((REFERENCE_DIR / "sources.yaml").read_text(encoding="utf-8"))
STATUS = {
    entry["file"]: entry["status"]
    for entries in _REGISTRY.values() if isinstance(entries, list)
    for entry in entries if "file" in entry
}


def test_registered_files_exist():
    assert [f for f in STATUS if not (REFERENCE_DIR / f).is_file()] == []


def test_corpus_files_are_registered_as_current():
    assert {rel: STATUS.get(rel) for rel, *_ in CORPUS if STATUS.get(rel) != "current"} == {}


def test_every_law_file_is_registered():
    # 被新制取代的檔案留著、標成 superseded：沒登記就看不出它是舊的
    on_disk = {f"laws/{p.name}" for p in (REFERENCE_DIR / "laws").iterdir() if p.is_file()}
    assert on_disk - set(STATUS) == set()


def test_rent_rules_of_the_previous_year_are_kept_as_superseded():
    # 115 年底以前的申請仍照舊規定（116 年版第十六點），要能對照
    old = {f for f, status in STATUS.items() if status == "superseded" and "作業規定" in f}
    assert len(old) == 3 and all("115" in f for f in old)
