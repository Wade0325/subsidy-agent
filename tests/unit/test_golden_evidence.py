"""黃金集寫的依據（citation 題的 evidence、檢索題的 expect_refs）必須真的存在於語料。

切塊方式或附表改版時這裡會先失敗，提醒同步更新評測集——否則評測會默默變成
「依據永遠找不到」而量不到東西。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.chat.parse import build_chunks

GOLDEN = Path(__file__).resolve().parents[2] / "backend" / "eval" / "golden.yaml"


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _cases() -> list[dict]:
    return yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))["cases"]


def test_citation_evidence_exists_in_corpus():
    citation_cases = [c for c in _cases() if c["kind"] == "citation"]
    assert citation_cases, "黃金集沒有 citation 題"
    chunks = build_chunks()
    missing = []
    for case in citation_cases:
        assert case.get("evidence"), f"{case['id']} 沒有 evidence"
        for ev in case["evidence"]:
            needle = _norm(ev["text"])
            if not any(c.law_name == ev["law"] and needle in _norm(c.text) for c in chunks):
                missing.append(f"{case['id']}：《{ev['law']}》{ev['text']}")
    assert not missing, "評測集的依據在語料中找不到：\n" + "\n".join(missing)


def test_expected_refs_exist_in_corpus():
    """expect_refs 寫的是「法規|條號或標題」：語料的標題改了、這裡沒改，要到跑評測才看得到。"""
    refs = {(c.law_name, c.ref) for c in build_chunks()}
    missing = []
    for case in _cases():
        for want in case.get("expect_refs", []):
            law, _, ref = want.partition("|")
            # 和 eval/run_eval.py 的比對相同：「*」是這部法規的任何一條，長條文會拆成「附表四·1」這種子塊
            if not any(
                name == law and (ref in ("*", got) or got.startswith(f"{ref}·")) for name, got in refs
            ):
                missing.append(f"{case['id']}：{want}")
    assert not missing, "評測集的依據在語料中找不到：\n" + "\n".join(missing)
