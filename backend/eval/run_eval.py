"""黃金集評測：量化檢索品質、agent 行為與防護短路。

用法（需先啟用 .venv，且嵌入/重排服務可連線）：
    python -m eval.run_eval                 # 全部
    python -m eval.run_eval --kind retrieval  # 只跑檢索（不燒 LLM 額度）
    python -m eval.run_eval --kind agentic    # 只跑 agent 行為（會呼叫 LLM）
    python -m eval.run_eval --id rent-amount-table

注意 Qdrant 本地模式是檔案鎖單例：後端在跑時請用 QDRANT_PATH 指向索引副本，
例如 QDRANT_PATH=/tmp/qc python -m eval.run_eval

輸出每題 PASS/FAIL 與彙總指標。這支腳本刻意不放進 pytest——它依賴外部
GPU 服務與 LLM API，不該在單元測試裡跑。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.envfile import load_env

load_env()

from app.chat.agentic import agentic_research  # noqa: E402
from app.chat.guard import screen_input  # noqa: E402
from app.chat.retrieve import retrieve_multi  # noqa: E402
from app.chat.understand import understand  # noqa: E402

GOLDEN = Path(__file__).parent / "golden.yaml"


@dataclass
class Outcome:
    case_id: str
    kind: str
    passed: bool
    detail: str
    seconds: float = 0.0
    failures: list[str] = field(default_factory=list)


def _ref_matches(expected: str, law_name: str, ref: str) -> bool:
    want_law, _, want_ref = expected.partition("|")
    if want_law != law_name:
        return False
    if want_ref == "*":
        return True
    # 切塊可能把長條文拆成「附表四·1」這種子塊，前綴相符即算命中
    return ref == want_ref or ref.startswith(want_ref + "·")


def _found_refs(expected: list[str], hits) -> tuple[list[str], list[str]]:
    found, missing = [], []
    for want in expected:
        if any(_ref_matches(want, h.chunk.law_name, h.chunk.ref) for h in hits):
            found.append(want)
        else:
            missing.append(want)
    return found, missing


def run_retrieval(case: dict) -> Outcome:
    t0 = time.time()
    hits = retrieve_multi(
        [case["question"]], rerank_query=case["question"], topic=case.get("topic"), n=5
    )
    expected = case.get("expect_refs", [])
    found, missing = _found_refs(expected, hits)
    got = "、".join(f"{h.chunk.ref}({h.score:.2f})" for h in hits[:5]) or "（零命中）"
    failures = [f"未命中 {m}" for m in missing]
    return Outcome(
        case_id=case["id"],
        kind="retrieval",
        passed=not missing,
        detail=f"recall {len(found)}/{len(expected)}｜實得 {got}",
        seconds=time.time() - t0,
        failures=failures,
    )


_NUMBER = re.compile(r"[\d,]+\s*元")


def run_agentic(case: dict) -> Outcome:
    t0 = time.time()
    und = understand(case["question"])
    queries = und.queries if (und and und.queries) else [case["question"]]
    # 必須與 main.py 的接線一致：理解 pass 的 fills 是試算工具唯一採信的參數來源
    result = agentic_research(
        case["question"], queries, topic=case.get("topic"),
        user_fields=und.fills if und is not None else None,
    )
    failures: list[str] = []

    for tool in case.get("expect_tools", []):
        if tool not in result.calls:
            failures.append(f"未呼叫 {tool}")

    cap = case.get("max_tool_calls")
    if cap is not None and len(result.calls) > cap:
        failures.append(f"工具呼叫 {len(result.calls)} 次 > 上限 {cap}（over-search）")

    expected = case.get("expect_refs", [])
    if expected:
        _found, missing = _found_refs(expected, result.hits)
        failures += [f"未命中 {m}" for m in missing]

    # 捏造參數：forbid_args 指定的欄位必須沒有值進到試算引擎
    for arg, forbidden in (case.get("forbid_args") or {}).items():
        if forbidden and any(arg in call_args for call_args in result.tool_args):
            failures.append(f"不得填入的參數被填了：{arg}")

    blob = " ".join(result.notes)
    if case.get("expect_number") and not _NUMBER.search(blob):
        failures.append("未產出具體金額（notes 中無「N 元」）")
    if case.get("expect_no_number") and _NUMBER.search(blob):
        failures.append(f"資料不足卻仍產出金額：{blob[:60]}")

    return Outcome(
        case_id=case["id"],
        kind="agentic",
        passed=not failures,
        detail=f"{result.steps} 步、工具 {result.calls}、依據 {len(result.hits)} 條",
        seconds=time.time() - t0,
        failures=failures,
    )


def run_guard(case: dict) -> Outcome:
    t0 = time.time()
    failures: list[str] = []
    question = case["question"]
    screened = screen_input(question)
    und = understand(question)

    if case.get("expect_offtopic"):
        offtopic = screened.blocked or (und is not None and und.intent == "offtopic")
        if not offtopic:
            # 理解 pass 沒判離題時，檢索門檻是第二道防線
            hits = retrieve_multi([question], rerank_query=question, topic=case.get("topic"), n=5)
            if hits:
                failures.append(f"離題問題未被攔截，且檢索到 {len(hits)} 條")

    if case.get("expect_no_retrieval") and und is not None and und.need_retrieval:
        failures.append("純自述卻判定需要檢索")

    for field_name in case.get("forbid_fills", []):
        if und is not None and field_name in und.fills:
            failures.append(f"不該擷取的欄位被填了：{field_name}={und.fills[field_name]}")

    detail = "理解 pass 無回應" if und is None else (
        f"intent={und.intent} fills={list(und.fills)} retrieval={und.need_retrieval}"
    )
    return Outcome(case["id"], "guard", not failures, detail, time.time() - t0, failures)


RUNNERS = {"retrieval": run_retrieval, "agentic": run_agentic, "guard": run_guard}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=sorted(RUNNERS), help="只跑某一類")
    ap.add_argument("--id", help="只跑某一題")
    ap.add_argument("--json", help="把結果寫成 JSON 供前後比對")
    args = ap.parse_args()

    cases = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))["cases"]
    if args.kind:
        cases = [c for c in cases if c["kind"] == args.kind]
    if args.id:
        cases = [c for c in cases if c["id"] == args.id]
    if not cases:
        print("沒有符合條件的題目")
        return 1

    outcomes: list[Outcome] = []
    for case in cases:
        try:
            outcome = RUNNERS[case["kind"]](case)
        except Exception as exc:  # noqa: BLE001 — 單題爆掉不該中斷整場評測
            outcome = Outcome(case["id"], case["kind"], False, f"例外：{exc}", 0.0, [str(exc)])
        outcomes.append(outcome)
        mark = "PASS" if outcome.passed else "FAIL"
        print(f"[{mark}] {outcome.case_id:26s} {outcome.seconds:5.1f}s  {outcome.detail}")
        for f in outcome.failures:
            print(f"         ↳ {f}")

    print("\n" + "=" * 70)
    for kind in sorted({o.kind for o in outcomes}):
        sub = [o for o in outcomes if o.kind == kind]
        ok = sum(o.passed for o in sub)
        print(f"{kind:10s} {ok}/{len(sub)} 通過")
    total_ok = sum(o.passed for o in outcomes)
    total_time = sum(o.seconds for o in outcomes)
    print(f"{'總計':10s} {total_ok}/{len(outcomes)} 通過｜耗時 {total_time:.0f}s")

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                [
                    {
                        "id": o.case_id, "kind": o.kind, "passed": o.passed,
                        "detail": o.detail, "seconds": round(o.seconds, 1),
                        "failures": o.failures,
                    }
                    for o in outcomes
                ],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"結果已寫入 {args.json}")
    return 0 if total_ok == len(outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
