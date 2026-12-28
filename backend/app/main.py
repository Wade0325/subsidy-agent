"""FastAPI 進入點：把確定性試算引擎與法規問答接成 API。

- GET  /api/health   → 健康檢查
- GET  /api/meta     → 縣市清單、需選行政區之縣市與其行政區、各縣市所得門檻
- POST /api/estimate → CalcInput → CalcResult
- POST /api/chat     → 法規問答 NDJSON 串流（主題分包 rent/ltc/career；
                       fullcontext 或 RAG 模式，附來源引用）
"""

from __future__ import annotations

import json as _json
import logging
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.envfile import load_env

load_env()  # 先於其他模組讀環境變數前載入 backend/.env

from app.calc.cite import build_estimate_citations
from app.calc.engine import estimate
from app.calc.loader import latest_ruleset
from app.calc.schemes import ALL_SCHEMES
from app.chat.agentic import agentic_enabled, agentic_research
from app.chat.cite_check import check_marks
from app.chat.citations import build, parse_marks
from app.chat.fullcontext import fullcontext_events
from app.chat.generate import stream_answer
from app.chat.guard import sanitize_input, screen_input
from app.chat.retrieve import retrieve_multi
from app.chat.understand import Understanding, understand
from app.chat.verify import log_ungrounded, stream_grounded
from app.schemas.calc_io import CalcInput, CalcResult
from app.schemas.chat_io import ChatIn, Citation
from app.schemas.profile import Profile
from app.schemas.scan_io import ScanResponse, SchemeResult
from app.version import read_version

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-5s | %(name)s | %(message)s",
)
logger = logging.getLogger("rent.api")

app = FastAPI(title="補貼查詢助手 API", version=read_version())

# 本機開發：允許前端跨域（上線同源服務靜態檔，前端不跨域，此設定僅影響外部呼叫者）。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 濫用防護：問答每則都會燒 LLM tokens，故以來源 IP 限流。
# 單行程記憶體滑動視窗（本服務為單 worker，夠用且免外部依賴）。
RATE_LIMIT = int(os.environ.get("RENT_RATE_LIMIT", "10"))  # 每視窗每 IP 次數
RATE_WINDOW = int(os.environ.get("RENT_RATE_WINDOW", "300"))  # 視窗秒數
_hits: dict[str, deque[float]] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    # 經 Cloudflare Tunnel／反向代理時，真實來源在 XFF 第一段
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _rate_limited(request: Request) -> bool:
    now = time.time()
    seen = _hits[_client_ip(request)]
    while seen and now - seen[0] > RATE_WINDOW:
        seen.popleft()
    if len(seen) >= RATE_LIMIT:
        return True
    seen.append(now)
    return False

# 全台 22 縣市（供前端下拉）；名稱須與規則表一致（未列名者引擎自動套「其餘縣（市）」）
ALL_COUNTIES = [
    "臺北市", "新北市", "桃園市", "臺中市", "臺南市", "高雄市",
    "基隆市", "新竹市", "新竹縣", "苗栗縣", "彰化縣", "南投縣",
    "雲林縣", "嘉義市", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
    "臺東縣", "澎湖縣", "金門縣", "連江縣",
]


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """記錄每個請求的方法、路徑、狀態與耗時。"""
    started = time.perf_counter()
    logger.info("→ %s %s", request.method, request.url.path)
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "← %s %s | %s | %.1fms",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/meta")
def meta():
    rules = latest_ruleset()
    district_counties: dict[str, list[str]] = {}
    for name, rule in rules.counties.items():
        if rule.requires_district():
            districts: list[str] = []
            for group in rule.amount_groups:
                if group.districts:
                    districts.extend(group.districts)
            district_counties[name] = districts
    logger.info(
        "meta 提供：規則版本 %s、縣市 %d、需選區 %s",
        rules.rule_version,
        len(ALL_COUNTIES),
        list(district_counties),
    )
    return {
        "rule_version": rules.rule_version,
        "counties": ALL_COUNTIES,
        "district_counties": district_counties,
        # 附表一所得門檻（元/人/月）：前端據此當場算出全家門檻，供「低於/已達」快選
        "income_thresholds": {
            name: {
                "normal": rules.county(name).income_threshold.normal,
                "married_or_child": rules.county(name).income_threshold.married_or_child,
            }
            for name in ALL_COUNTIES
        },
    }


def _ndjson(obj: dict) -> str:
    return _json.dumps(obj, ensure_ascii=False) + "\n"


# 罐頭文案單一來源：主題範圍變動時只改這裡
OFFTOPIC_REPLY = "我只能協助租金補貼、租屋、長照3.0與職涯補助（產業新尖兵、失業給付）相關的查詢喔，換個問題再問我吧。"
NO_HIT_REPLY = "這個問題目前查無相關法規依據。我能協助租金補貼、租屋、長照3.0與職涯補助的查詢，換個問題或切換主題再試試。"
RETRIEVAL_DOWN_REPLY = "檢索服務暫時無法使用，請稍後再試。"


def _canned(text: str):
    """罐頭回覆的固定三段 NDJSON：空引用 → 文案 → 非生成結束。"""
    yield _ndjson({"type": "citations", "citations": []})
    yield _ndjson({"type": "delta", "text": text})
    yield _ndjson({"type": "done", "generated": False})


def _rag_events(message: str, topic: str, und: Understanding | None):
    """RAG 路徑的事件流：檢索（agentic 或一次性）→ citations（檢索命中的預覽）→
    逐句核對出處的 delta → citations（答案實際引用的來源與句段，附改寫後的完整答案）→ done。"""
    queries = und.queries if (und and und.queries) else [message]
    logger.info("問答檢索：%s（查詢 %s、主題 %s）", message, queries, topic)
    id_groups: list[tuple[str, list[str]]] = []
    rule_facts: list[str] = []
    try:
        if agentic_enabled():
            agent = agentic_research(message, queries, topic=topic)
            hits, id_groups, rule_facts = agent.hits, agent.groups, agent.rule_facts
        else:
            hits = retrieve_multi(queries, rerank_query=message, topic=topic)
    except Exception as exc:  # noqa: BLE001 — 檢索服務故障回覆訊息，不讓串流 500
        logger.warning("檢索失敗：%s", exc)
        yield from _canned(RETRIEVAL_DOWN_REPLY)
        return
    if not hits:
        # 跨主題救援：使用者常在租補問卷裡問長照（或反之），主題分包零命中時
        # 改以全語料重試一次，別讓對的問題死在過濾器上
        logger.info("主題 %s 零命中，改全語料重試", topic)
        try:
            hits = retrieve_multi(queries, rerank_query=message, topic=None)
        except Exception as exc:  # noqa: BLE001
            logger.warning("跨主題重試失敗：%s", exc)
    # rule_facts 非空代表 agent 已用規則查詢工具查到可回答的內容，即使沒有條文命中
    # 也值得作答；兩者皆空才是真的查無（含相關性門檻未過的離題問題）
    if not hits and not rule_facts:
        yield from _canned(NO_HIT_REPLY)
        return
    citations = [
        Citation(
            n=i + 1, law_name=h.chunk.law_name, ref=h.chunk.ref, url=h.chunk.source_url,
            revised=h.chunk.revised, text=h.chunk.text,
        )
        for i, h in enumerate(hits)
    ]
    logger.info("檢索命中 %d 條", len(citations))
    # 預覽：生成期間先讓前端列出檢索到的依據；答案寫完後再送實際引用的版本取代
    yield _ndjson({"type": "citations", "citations": [c.model_dump() for c in citations]})

    # 引用編號維持全域一致，[n.k] 引用不受分組影響
    number = {h.chunk.id: i + 1 for i, h in enumerate(hits)}
    groups = [
        (label, [number[cid] for cid in cids if cid in number])
        for label, cids in id_groups
    ]

    template = (
        f"找到 {len(citations)} 則與你問題最相關的法規依據（滑過或點標記可看原文）："
        if citations
        else "已查得相關規則，但這次沒有檢索到可引用的法規條文。"
    )
    stream = stream_answer(message, [h.chunk for h in hits], groups, rule_facts)
    if stream is None:  # 未設 LLM：退回模板
        yield _ndjson({"type": "delta", "text": template})
        yield _ndjson({"type": "done", "generated": False})
        return
    # 依據要含法規名：答案的「參考來源」會寫出法規全名，而「三百億元中央擴大租金
    # 補貼專案計畫」裡的「三百億元」會被金額正則擷到，只給內文會誤報。規則查詢
    # 結果也是合法出處：那些數字取自已與法規原文對帳過的規則表。
    sources = [f"{h.chunk.law_name} {h.chunk.ref}\n{h.chunk.text}" for h in hits] + rule_facts
    emitted = False
    answer = ""
    try:
        # 逐句強制核對數字出處：模型可引述法規裡的金額，但不得產生新的數字
        for delta in stream_grounded(stream, sources):
            emitted = True
            answer += delta
            yield _ndjson({"type": "delta", "text": delta})
    except Exception as exc:  # noqa: BLE001 — 生成失敗不讓問答掛掉
        logger.warning("LLM 串流生成失敗：%s", exc)
        if not emitted:
            yield _ndjson({"type": "delta", "text": template})
    if answer:
        # 標記核對後對應回來源句段；只列答案實際引用的來源，依出現順序重編號
        by_n = {i + 1: h.chunk for i, h in enumerate(hits)}
        final, cited = build(answer, check_marks(answer, parse_marks(answer), by_n), by_n)
        logger.info("RAG 模式：引用 %d 條來源、%d 個句段（檢索命中 %d 條）",
                    len(cited), sum(len(c.segments) for c in cited), len(hits))
        yield _ndjson({
            "type": "citations", "citations": [c.model_dump() for c in cited], "answer": final,
        })
    # 送出的內容已逐句過濾過，此處僅作為 done 事件的欄位來源（真正的攔截在
    # stream_grounded 內，故恆為空）
    ungrounded = log_ungrounded(answer, sources) if answer else []
    done = {"type": "done", "generated": emitted}
    if ungrounded:
        done["ungrounded"] = ungrounded
    yield _ndjson(done)


@app.post("/api/chat")
def api_chat(payload: ChatIn, request: Request) -> StreamingResponse:
    """NDJSON 串流：
    {"type":"understanding","intent":…,"fills":{…}}（前置理解有結果時先送）
    → {"type":"citations","citations":[...]}（RAG：檢索命中的預覽）
    → {"type":"delta","text":"…"}×N
    → {"type":"citations","citations":[...],"answer":"…"}（答案實際引用的來源與句段；
      answer 為標記改寫後的完整答案，前端以它取代串流累積的文字）
    → {"type":"done","generated":bool}（generated=LLM 生成；false=罐頭/模板訊息）
    離題／純自述在理解後即短路，不做檢索；前置理解失敗則退回單一查詢流程。
    """
    message = sanitize_input(payload.message)
    limited = _rate_limited(request)
    if limited:
        logger.warning("限流：%s 於 %d 秒內超過 %d 次", _client_ip(request), RATE_WINDOW, RATE_LIMIT)

    def event_stream():
        # 超量也以 NDJSON 罐頭訊息回覆，前端照常顯示、不需特別處理錯誤碼
        if limited:
            yield from _canned(
                f"你問得有點快，請休息一下再問（每 {RATE_WINDOW // 60} 分鐘限 {RATE_LIMIT} 則）。"
            )
            return
        screen = screen_input(message)
        if screen.blocked:
            logger.warning("阻擋疑似提示注入（樣式：%s）", screen.reason)
            yield from _canned(OFFTOPIC_REPLY)
            return
        und = understand(message)
        if und is not None:
            yield _ndjson({"type": "understanding", "intent": und.intent, "fills": und.fills})
            if und.intent == "offtopic":
                yield from _canned(OFFTOPIC_REPLY)
                return
            if not und.need_retrieval:
                # 純自述：欄位已隨 understanding 事件送出，由前端顯示「已記下」
                yield _ndjson({"type": "done", "generated": False})
                return
        # 全語料直塞模式：不檢索，LLM 直接讀全文作答；一個字都沒吐出來則退回 RAG
        if os.environ.get("RENT_CHAT_MODE", "rag") == "fullcontext":
            answered = False
            for event in fullcontext_events(message, payload.topic, payload.thinking):
                answered = True
                yield _ndjson(event)
            if answered:
                return
        yield from _rag_events(message, payload.topic, und)

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@app.post("/api/estimate", response_model=CalcResult)
def api_estimate(payload: CalcInput) -> CalcResult:
    logger.info(
        "試算輸入：%s%s、%d歲、婚%s/新婚%s、子女%d、弱勢%s、月所得%s、自有%s、合法%s",
        payload.county,
        payload.district or "",
        payload.age,
        payload.married,
        payload.newlywed,
        payload.num_children,
        payload.disadvantage,
        payload.monthly_income_total,
        payload.owns_home,
        payload.housing_legal,
    )
    result = estimate(payload, latest_ruleset())
    result.citations = build_estimate_citations(payload, result)
    logger.info(
        "試算結果：符合=%s、級距=%s、金額=%s、引用=%d、不符原因=%s",
        result.eligible,
        result.level,
        result.estimated_amount,
        len(result.citations),
        result.ineligible_reasons or "無",
    )
    return result


@app.post("/api/scan", response_model=ScanResponse)
def api_scan(payload: Profile) -> ScanResponse:
    """補助健檢：依個人資料一次掃描所有方案，回傳每方案三態結果。

    純確定性查表、不經 LLM，故不掛限流。log 只記「填了哪些欄位」與各方案
    狀態，不印欄位值（個資）。單一方案評估拋錯時記 log 並回該方案評估失敗，
    不讓整批 500。
    """
    filled = [k for k, v in payload.model_dump().items() if v is not None]
    logger.info("健檢掃描：已填欄位 %s", filled)
    results: list[SchemeResult] = []
    for scheme in ALL_SCHEMES:
        try:
            results.append(scheme.evaluate(payload))
        except Exception:  # noqa: BLE001 — 單一方案故障不拖垮整批掃描
            logger.exception("方案 %s 評估失敗", scheme.id)
            results.append(
                SchemeResult(
                    scheme_id=scheme.id,
                    name=scheme.name,
                    topic=scheme.topic,
                    status="ineligible",
                    reasons=["此方案的規則評估暫時故障，請稍後再試。"],
                    rule_version="unavailable",
                )
            )
    logger.info("健檢結果：%s", {r.scheme_id: r.status for r in results})
    return ScanResponse(results=results)


# 對外部署：同一個 port 服務前端建置產物（frontend/dist），API 走同源 /api，
# 免反向代理與 CORS。須掛在所有 /api 路由之後（"/" 會吃掉其餘路徑）。
# 開發時 dist 不存在無妨，前端走 vite dev server。
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    logger.info("已掛載前端靜態檔：%s", FRONTEND_DIST)
else:
    logger.info("未掛載前端靜態檔（%s 不存在，開發模式請用 vite dev server）", FRONTEND_DIST)
