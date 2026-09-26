"""黃金集評測：量化檢索品質、agent 行為、防護短路與引用準確度。

用法（需先啟用 .venv，且嵌入/重排服務可連線）：
    python -m eval.run_eval                 # 全部
    python -m eval.run_eval --kind retrieval  # 只跑檢索（不燒 LLM 額度）
    python -m eval.run_eval --kind agentic    # 只跑 agent 行為（會呼叫 LLM）
    python -m eval.run_eval --kind citation --chat-mode fullcontext  # 引用準確度
    python -m eval.run_eval --id rent-amount-table

注意 Qdrant 本地模式是檔案鎖單例：後端在跑時請用 QDRANT_PATH 指向索引副本，
例如 QDRANT_PATH=/tmp/qc python -m eval.run_eval

輸出每題 PASS/FAIL 與彙總指標。這支腳本刻意不放進 pytest——它依賴外部
GPU 服務與 LLM API，不該在單元測試裡跑。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.envfile import load_env

load_env()

from app.chat.agentic import agentic_research  # noqa: E402
from app.chat.generate import chat_completion  # noqa: E402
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
    metrics: dict = field(default_factory=dict)  # citation 題的計數，供彙總
    record: dict = field(default_factory=dict)  # 寫進 --json 的明細（答案、逐句判讀）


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


def run_agentic(case: dict) -> Outcome:
    t0 = time.time()
    und = understand(case["question"])
    queries = und.queries if (und and und.queries) else [case["question"]]
    result = agentic_research(case["question"], queries, topic=case.get("topic"))
    failures: list[str] = []

    for tool in case.get("expect_tools", []):
        if tool not in result.calls:
            failures.append(f"未呼叫 {tool}")

    cap = case.get("max_searches")
    searches = result.calls.count("search_law")
    if cap is not None and searches > cap:
        failures.append(f"檢索 {searches} 次 > 上限 {cap}（over-search）")

    expected = case.get("expect_refs", [])
    if expected:
        _found, missing = _found_refs(expected, result.hits)
        failures += [f"未命中 {m}" for m in missing]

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
            # 前置理解沒判離題時，檢索門檻是第二道防線
            hits = retrieve_multi([question], rerank_query=question, topic=case.get("topic"), n=5)
            if hits:
                failures.append(f"離題問題未被攔截，且檢索到 {len(hits)} 條")

    if case.get("expect_no_retrieval") and und is not None and und.need_retrieval:
        failures.append("純自述卻判定需要檢索")

    for field_name in case.get("forbid_fills", []):
        if und is not None and field_name in und.fills:
            failures.append(f"不該擷取的欄位被填了：{field_name}={und.fills[field_name]}")

    detail = "前置理解無回應" if und is None else (
        f"intent={und.intent} fills={list(und.fills)} retrieval={und.need_retrieval}"
    )
    return Outcome(case["id"], "guard", not failures, detail, time.time() - t0, failures)


# ---------- citation：引用準確度 ----------

# 由 main() 依 --chat-mode／--no-judge 設定
CHAT_MODE = os.environ.get("RENT_CHAT_MODE", "rag")
JUDGE = True
COMPARE_CHECK = False  # 同一份答案也判讀核對前的版本（成對比較核對層的效果）

# 答案裡的引用標記：[n]、[來源 n]、【n】，以及句段編號 [n.k]、[n.k1,k2]
_MARK = re.compile(r"[\[【]\s*(?:來源\s*)?(\d{1,3})(?:\s*[.．]\s*(\d{1,3}(?:\s*,\s*\d{1,3})*))?\s*[\]】]")
_SENT_END = re.compile(r"(?<=[。！？\n])")
_LEADING_MARKS = re.compile(r"^\s*((?:[\[【][^\]】\n]{1,12}[\]】]\s*)+)")

_JUDGE_PROMPT = (
    "你是法規引用的審查員。判斷【原文】是否足以支持【答案句】。\n"
    "- 支持：答案句的主要內容（含數字、條件、對象）都能在原文中找到依據\n"
    "- 部分：只有部分內容有依據，或原文只是相關、沒有直接講到\n"
    "- 不支持：原文沒有提到答案句的內容，或內容不符\n"
    "只輸出一個詞：支持、部分或不支持。"
)
_judge_cache: dict[tuple[str, str], float | None] = {}


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _answer_sentences(answer: str) -> list[str]:
    """答案切句；模型把標記放在句號後面（「…。[1]」）時，歸回前一句。"""
    out: list[str] = []
    for seg in _SENT_END.split(answer):
        lead = _LEADING_MARKS.match(seg)
        if lead and out and _MARK.search(lead.group(1)):
            out[-1] += lead.group(1)
            seg = seg[lead.end():]
        if seg.strip():
            out.append(seg)
    return out


def _claim_text(sentence: str) -> str:
    """去掉標記與 markdown 記號，只留下要判讀的內容。"""
    text = _MARK.sub("", sentence)
    text = re.sub(r"[*#>|`]", " ", text)
    text = re.sub(r"^\s*[-•]\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _judge(claim: str, source: str) -> float | None:
    """LLM 判讀原文是否支持答案句：支持 1、部分 0.5、不支持 0；呼叫失敗回 None。"""
    key = (claim, source)
    if key not in _judge_cache:
        reply = chat_completion(
            [
                {"role": "system", "content": _JUDGE_PROMPT},
                {"role": "user", "content": f"【答案句】\n{claim}\n\n【原文】\n{source}"},
            ],
            temperature=0.0,
            timeout=60,
        )
        score = None
        if reply:
            if "不支持" in reply:
                score = 0.0
            elif "部分" in reply:
                score = 0.5
            elif "支持" in reply:
                score = 1.0
        _judge_cache[key] = score
    return _judge_cache[key]


def _highlights(cite: dict, unit: str | None) -> list[str]:
    """某個標記點開後會標亮的原文。沒有精準標記（前端退回提問關鍵字）時回空。"""
    if cite.get("segments"):  # 句段編號：[n.k1,k2] 只標這幾段
        wanted = {int(k) for k in re.split(r"\s*,\s*", unit)} if unit else set()
        return [cite["text"][s["start"]:s["end"]] for s in cite["segments"] if s["k"] in wanted]
    quote = cite.get("quote")  # 舊版：模型抄錄的引句（每個來源一句）
    return [quote] if quote else []


def _covers(highlight: str, evidence: str) -> bool:
    """標亮的原文是否涵蓋依據：包含依據，或是依據中夠長的一段。"""
    hl, ev = _norm(highlight), _norm(evidence)
    return bool(hl) and (ev in hl or (hl in ev and len(hl) * 2 >= len(ev)))


@dataclass
class ChatRun:
    answer: str  # 最終版答案（標記核對、改寫後）
    cites: list[dict]  # 最終版 citations
    raw: str  # 串流送出的原文（標記未經核對）
    sources: dict  # 生成時的來源編號 → chunk
    retrieved: list = field(default_factory=list)  # RAG 檢索命中的 chunk


def _run_chat(question: str, topic: str) -> ChatRun:
    """照 /api/chat 的流程跑一次問答。"""
    import app.main as main  # 延後載入：其他 kind 不需要建 FastAPI app
    from app.chat.fullcontext import corpus_sources

    retrieved: list = []
    prompt_chunks: list = []
    orig = (main.agentic_research, main.retrieve_multi, main.stream_answer)

    def spy_agentic(*args, **kwargs):
        result = orig[0](*args, **kwargs)
        retrieved.extend(h.chunk for h in result.hits)
        return result

    def spy_retrieve(*args, **kwargs):
        hits = orig[1](*args, **kwargs)
        retrieved.extend(h.chunk for h in hits)
        return hits

    def spy_stream(message, chunks, *args, **kwargs):
        prompt_chunks[:] = chunks  # 生成時的來源順序＝[來源 n] 編號
        return orig[2](message, chunks, *args, **kwargs)

    main.agentic_research, main.retrieve_multi, main.stream_answer = spy_agentic, spy_retrieve, spy_stream
    try:
        und = understand(question)
        events: list[dict] = []
        sources: dict = {}
        if CHAT_MODE == "fullcontext":
            events = list(main.fullcontext_events(question, topic))
            sources = corpus_sources(topic)
        if not events:  # 與 api_chat 相同：全語料沒吐字就退回 RAG
            events = [json.loads(line) for line in main._rag_events(question, topic, und)]
            sources = {i + 1: c for i, c in enumerate(prompt_chunks)}
    finally:
        main.agentic_research, main.retrieve_multi, main.stream_answer = orig
    raw = "".join(e["text"] for e in events if e["type"] == "delta")
    finals = [e for e in events if e["type"] == "citations"]
    # RAG 先送檢索預覽、答案寫完再送實際引用的版本（附改寫後的完整答案）：取最後一個
    last = finals[-1] if finals else {}
    return ChatRun(last.get("answer") or raw, last.get("citations", []), raw, sources, retrieved)


def _unchecked(run: ChatRun) -> tuple[str, list[dict]]:
    """同一份答案不經核對的版本：只把標記對應回句段（階段 3 的行為）。"""
    from app.chat.citations import build, parse_marks

    answer, cites = build(run.raw, parse_marks(run.raw), run.sources)
    return answer, [c.model_dump() for c in cites]


def _score(answer: str, cites: list[dict], case: dict, retrieved: list) -> tuple[dict, dict, list[str]]:
    """一份答案的引用指標：回傳（metrics, record, failures）。"""
    by_n = {c["n"]: c for c in cites}
    pairs: list[dict] = []
    claims: list[dict] = []  # 帶標記的句子，與它所有標記標亮的原文
    invalid: list[str] = []
    shown: dict[int, list[str]] = {}  # 每個來源實際被標亮的原文
    for sentence in _answer_sentences(answer):
        claim = _claim_text(sentence)
        first = len(pairs)
        for m in _MARK.finditer(sentence):
            n, unit = int(m.group(1)), m.group(2)
            cite = by_n.get(n)
            if cite is None:
                invalid.append(m.group(0))
                continue
            highlights = _highlights(cite, unit)
            shown.setdefault(n, []).extend(highlights)
            pairs.append({"claim": claim, "n": n, "unit": unit, "highlights": highlights})
        if len(pairs) > first:
            union = list(dict.fromkeys(h for p in pairs[first:] for h in p["highlights"]))
            claims.append({"claim": claim, "highlights": union})

    for c in claims:
        # 句子涵蓋率（同 ALCE 的 citation recall）：一句話所有標記標亮的原文合起來是否支持它
        if JUDGE and c["claim"]:
            c["support"] = _judge(c["claim"], "\n".join(c["highlights"])) if c["highlights"] else 0.0

    for pair in pairs:
        if not JUDGE or not pair["claim"]:
            continue
        cite = by_n[pair["n"]]
        pair["highlight_score"] = (
            _judge(pair["claim"], "\n".join(pair["highlights"])) if pair["highlights"] else 0.0
        )
        # 標亮的原文已支持就不必再判整段；否則看引用的整段是否支持（區分「標錯句」與「引錯條」）
        pair["source_score"] = (
            1.0 if pair["highlight_score"] == 1.0 else _judge(pair["claim"], cite["text"])
        )

    used = {p["n"] for p in pairs}
    ev_rows = []
    for ev in case.get("evidence", []):
        law, text = ev["law"], ev["text"]
        cited = [c for c in cites if c["n"] in used and c["law_name"] == law
                 and _norm(text) in _norm(c["text"])]
        ev_rows.append({
            "law": law,
            "text": text,
            "cited": bool(cited),
            "highlighted": any(_covers(h, text) for c in cited for h in shown.get(c["n"], [])),
            "retrieved": any(ch.law_name == law and _norm(text) in _norm(ch.text) for ch in retrieved),
        })

    judged = [p for p in pairs if p.get("highlight_score") is not None]
    judged_claims = [c for c in claims if c.get("support") is not None]
    metrics = {
        "claims": len(judged_claims),
        "claim_support": sum(c["support"] for c in judged_claims),
        "pairs": len(judged),
        "highlight": sum(p["highlight_score"] for p in judged),
        "source": sum(p["source_score"] or 0.0 for p in judged),
        "evidence": len(ev_rows),
        "evidence_highlighted": sum(r["highlighted"] for r in ev_rows),
        "evidence_cited": sum(r["cited"] for r in ev_rows),
        "evidence_retrieved": sum(r["retrieved"] for r in ev_rows),
        "invalid": len(invalid),
        "listed": len(cites),
        "used": len(used),
    }
    failures = [f"依據未標到：《{r['law']}》{r['text']}" for r in ev_rows if not r["highlighted"]]
    failures += [f"引用不存在的來源 {m}" for m in invalid]
    if judged and metrics["highlight"] / len(judged) < 0.8:
        failures.append(f"標記精準率 {metrics['highlight'] / len(judged):.0%} < 80%")
    if not pairs:
        failures.append("答案沒有任何引用標記")
    record = {"answer": answer, "claims": claims, "pairs": pairs, "evidence": ev_rows,
              "invalid": invalid}
    return metrics, record, failures


def run_citation(case: dict) -> Outcome:
    t0 = time.time()
    run = _run_chat(case["question"], case.get("topic", "rent"))
    metrics, record, failures = _score(run.answer, run.cites, case, run.retrieved)
    if COMPARE_CHECK and run.sources:
        # 成對比較：同一份答案核對前的版本（生成本身的變動不影響比較）
        pre_answer, pre_cites = _unchecked(run)
        pre_metrics, pre_record, _ = _score(pre_answer, pre_cites, case, run.retrieved)
        metrics |= {f"pre_{k}": v for k, v in pre_metrics.items()}
        record["unchecked"] = pre_record
    detail = (
        f"句子 {metrics['claim_support']:.1f}/{metrics['claims']}｜"
        f"標記 {metrics['highlight']:.1f}/{metrics['pairs']}｜"
        f"來源 {metrics['source']:.1f}/{metrics['pairs']}｜"
        f"依據標到 {metrics['evidence_highlighted']}/{metrics['evidence']}｜"
        f"列出 {metrics['listed']} 用到 {metrics['used']}"
    )
    if "pre_pairs" in metrics:
        detail += (
            f"｜核對前：句子 {metrics['pre_claim_support']:.1f}/{metrics['pre_claims']}、"
            f"標記 {metrics['pre_highlight']:.1f}/{metrics['pre_pairs']}"
        )
    return Outcome(
        case_id=case["id"],
        kind="citation",
        passed=not failures,
        detail=detail,
        seconds=time.time() - t0,
        failures=failures,
        metrics=metrics,
        record=record,
    )


def _citation_summary(outcomes: list[Outcome], prefix: str = "", label: str = "") -> list[str]:
    keys = (
        "claims", "claim_support",
        "pairs", "highlight", "source", "evidence", "evidence_highlighted",
        "evidence_cited", "evidence_retrieved", "invalid", "listed", "used",
    )
    total = {k: sum(o.metrics.get(prefix + k, 0) for o in outcomes) for k in keys}

    def ratio(num: str, den: str) -> str:
        return f"{total[num] / total[den]:.0%}" if total[den] else "—"

    lines = [
        f"引用（{CHAT_MODE}{label}）句子涵蓋率 {ratio('claim_support', 'claims')}（{total['claims']} 句）",
        f"標記精準率 {ratio('highlight', 'pairs')}"
        f"｜來源正確率 {ratio('source', 'pairs')}（{total['pairs']} 個標記）",
        f"依據標到率 {ratio('evidence_highlighted', 'evidence')}"
        f"｜依據引用率 {ratio('evidence_cited', 'evidence')}"
        + (f"｜依據檢索命中率 {ratio('evidence_retrieved', 'evidence')}" if CHAT_MODE == "rag" else "")
        + f"（{total['evidence']} 條依據）",
        f"無效編號 {total['invalid']}｜列出來源 {total['listed']}、答案用到 {total['used']}",
    ]
    return lines


RUNNERS = {
    "retrieval": run_retrieval,
    "agentic": run_agentic,
    "guard": run_guard,
    "citation": run_citation,
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=sorted(RUNNERS), help="只跑某一類")
    ap.add_argument("--id", help="只跑某一題")
    ap.add_argument("--json", help="把結果寫成 JSON 供前後比對")
    ap.add_argument("--chat-mode", choices=["fullcontext", "rag"],
                    help="citation 題的問答模式（預設取 RENT_CHAT_MODE）")
    ap.add_argument("--no-judge", action="store_true",
                    help="citation 題不做 LLM 判讀，只算依據命中")
    ap.add_argument("--compare-check", action="store_true",
                    help="citation 題同時判讀同一份答案核對前的版本（成對比較核對層）")
    args = ap.parse_args()

    global CHAT_MODE, JUDGE, COMPARE_CHECK
    if args.chat_mode:
        CHAT_MODE = args.chat_mode
    JUDGE = not args.no_judge
    COMPARE_CHECK = args.compare_check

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
        if kind == "citation":
            for line in _citation_summary(sub):
                print(f"           {line}")
            if any("pre_pairs" in o.metrics for o in sub):
                for line in _citation_summary(sub, "pre_", "，核對前"):
                    print(f"           {line}")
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
                        "failures": o.failures, "metrics": o.metrics, **o.record,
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
