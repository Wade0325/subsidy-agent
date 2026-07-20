"""Agentic RAG 的工具層：把法規檢索與後設資訊包成 LLM 可自主呼叫的工具。

設計原則：
- 工具回傳一律是「可讀的 JSON 字串」，讓模型能直接理解結果並決定下一步
- 工具永不拋例外：錯誤也以 {"error": …} 形式回給模型，讓 agent 自己修正參數
- 檢索結果按「子查詢」分組累積在 ToolContext，供生成階段分組呈現與 RRF 融合

**這裡刻意沒有試算工具**。曾經有過（estimate_subsidy），但那是個錯誤的設計：
CalcInput 有六個必填欄位，一旦讓 LLM 呼叫試算引擎，它就必須發明使用者沒說過的
事實才能湊齊參數。實測它會補上 housing_legal=true（頂加、違建是硬性排除條件）、
捏造行政區（分區縣市最多差 1,400 元/月），然後自信地給出一個金額。後續加的
grounding 與佐證關卡都只是在補這條縫，而每補一層又長出新的繞過方式。

金額一律走問卷流程（/api/estimate）：每個欄位都由使用者逐題明確確認，
不推斷任何事情。對話端只負責回答法規問題並附條號引用。

兩個關鍵設計決定（皆為實測 bug 的修正，詳見下方對應註解）：
1. 每次 search_law 以「該子查詢自己」重排，不用使用者的完整原始問題
2. 跨呼叫的最終排序用 RRF（只吃名次、不吃分數），繞開分數不可比的問題
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field

from app.calc.loader import latest_ruleset
from app.chat.models import RetrievedChunk
from app.chat.retrieve import retrieve_multi

logger = logging.getLogger("rent.tools")

# RRF 常數：Cormack et al., SIGIR'09（https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf）
# 原論文以前導實驗定為 60 後未再更動；作用是抑制「離群排名器給的高名次」的衝擊。
RRF_K = 60

TOPICS = {
    "rent": "租金補貼／租屋（住宅法、300億租金補貼專案）",
    "ltc": "長期照顧十年計畫 3.0（長照服務給付與支付基準）",
    "career": "職涯補助（產業新尖兵計畫、就業保險失業給付）",
}

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "search_law",
            "description": (
                "檢索法規語料，回傳最相關的條文片段。需要法規「規則與依據」時呼叫；"
                "可針對不同面向分次呼叫（例如先查資格、再查加碼規則、再查應備文件）。"
                "本工具只回傳法規條文，不會回傳個案試算金額。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "檢索查詢，請用法規用語而非口語，例如「65歲以上 長者 加碼 倍數」",
                    },
                    "topic": {
                        "type": "string",
                        "enum": list(TOPICS),
                        "description": "限定主題分包；不確定屬於哪個主題時省略此參數以全語料檢索",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_meta",
            "description": (
                "取得系統後設資訊：可查詢的補助主題、現行規則版本、支援的縣市與"
                "需選行政區之縣市。不確定問題屬於哪個主題、或需確認縣市／行政區時呼叫。"
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


@dataclass
class ToolContext:
    """一次 agent 迴圈共用的狀態：按子查詢分組累積檢索結果與工具觀察。"""

    default_topic: str | None = None
    results: list[tuple[str, list[RetrievedChunk]]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    call_args: list[dict] = field(default_factory=list)  # 與 calls 等長；供評測與重複偵測
    seen_chunks: set[str] = field(default_factory=set)  # 已回給模型看過的 chunk

    def _by_id(self) -> dict[str, RetrievedChunk]:
        """同一 chunk 可能被多個子查詢撈到，保留分數較高者作為代表。"""
        best: dict[str, RetrievedChunk] = {}
        for _query, hits in self.results:
            for h in hits:
                cur = best.get(h.chunk.id)
                if cur is None or h.score > cur.score:
                    best[h.chunk.id] = h
        return best

    def ranked_hits(self, n: int = 6) -> list[RetrievedChunk]:
        """跨子查詢融合成單一有序清單（給使用者的引用編號）。

        用 RRF 而非分數排序：每個子查詢各自重排，分數量尺互不相同，直接比大小
        會讓「單面向但精準」的段落被「多面向但普通」的段落壓過去（實測 bug）。
        RRF 只吃名次，天然免疫；且某 chunk 未出現在某清單只是不貢獻該項加總，
        而非被罰分。
        """
        scores: dict[str, float] = defaultdict(float)
        for _query, hits in self.results:
            for rank, h in enumerate(hits, start=1):
                scores[h.chunk.id] += 1.0 / (RRF_K + rank)
        by_id = self._by_id()
        ordered = sorted(scores, key=lambda cid: scores[cid], reverse=True)
        return [by_id[cid] for cid in ordered[:n]]

    def groups_for(self, hits: list[RetrievedChunk]) -> list[tuple[str, list[str]]]:
        """把最終命中按「當初撈到它的子查詢」分組，回傳 [(子查詢, [chunk id])]。

        生成階段據此分組呈現：多面向問題（怎麼算／要什麼文件／能領多少）攤平成
        單一排序會丟失「哪份文件回答哪個面向」的結構訊號。同一 chunk 歸屬到它
        名次最前的那個子查詢。
        """
        best: dict[str, tuple[str, int]] = {}
        for query, qhits in self.results:
            for rank, h in enumerate(qhits, start=1):
                cur = best.get(h.chunk.id)
                if cur is None or rank < cur[1]:
                    best[h.chunk.id] = (query, rank)
        grouped: dict[str, list[str]] = {}
        for h in hits:
            label = best.get(h.chunk.id, ("相關依據", 0))[0]
            grouped.setdefault(label, []).append(h.chunk.id)
        return list(grouped.items())


def _tool_search_law(args: dict, ctx: ToolContext) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return json.dumps({"error": "query 不可為空"}, ensure_ascii=False)
    topic = args.get("topic")
    # 先驗型別再比對：模型偶爾會回 topic=["rent"]，對 dict 做 in 會因不可雜湊而拋錯，
    # 被 dispatch 接成工具錯誤，整次檢索空手而歸——與「退回全語料」的原意相反。
    if not isinstance(topic, str) or topic not in TOPICS:
        topic = None
    # 以「子查詢自己」重排，不用使用者的完整原始問題：agent 每次呼叫是一個有獨立
    # 意圖的子問題，拿全域問題重排等於抵銷 agent 拆解問題的意義——實測「附表四
    # 每月租金補貼金額上限」以子查詢重排排第 1（0.9988），以完整原始問題重排則
    # 完全掉出前 5，agent 因此拿不到目標、反覆換句話重搜直到燒光預算。
    hits = retrieve_multi([query], rerank_query=query, topic=topic, n=5)
    if not hits and topic is not None:
        # 主題分包零命中多半是主題猜錯，自動以全語料再試一次
        hits = retrieve_multi([query], rerank_query=query, topic=None, n=5)
    ctx.results.append((query, hits))

    # 新穎率回饋：一條新東西都沒撈到時明講，讓模型改變策略而不是換句話再問一次。
    # 硬上限（MAX_TOOL_CALLS）是最後的防呆；這裡是更早、更便宜的介入點。
    fresh = [h for h in hits if h.chunk.id not in ctx.seen_chunks]
    ctx.seen_chunks.update(h.chunk.id for h in hits)
    if hits and not fresh:
        logger.info("查詢 %r 未帶來新資料（全部已見過）", query)
        return json.dumps(
            {
                "count": len(hits),
                "note": "這次檢索沒有帶來任何新段落，全部都是先前已經看過的內容。"
                "換句話重查同一件事不會有幫助——請改查別的面向，或依現有依據收工。",
            },
            ensure_ascii=False,
        )
    return json.dumps(
        {
            "count": len(hits),
            "results": [
                {
                    "law_name": h.chunk.law_name,
                    "ref": h.chunk.ref,
                    "revised": h.chunk.revised,
                    "text": h.chunk.text[:600],
                }
                for h in hits
            ],
        },
        ensure_ascii=False,
    )


def _tool_get_meta() -> str:
    rules = latest_ruleset()
    district_counties = sorted(
        name for name, rule in rules.counties.items() if rule.requires_district()
    )
    return json.dumps(
        {
            "topics": TOPICS,
            "rule_version": rules.rule_version,
            "counties": sorted(rules.counties),
            "counties_requiring_district": district_counties,
        },
        ensure_ascii=False,
    )


def dispatch(name: str, args: dict, ctx: ToolContext) -> str:
    """執行工具並回傳給模型的字串結果。未知工具與例外都轉成 error 字串。"""
    # 完全相同的呼叫直接短路，不再打一次檢索：模型重複同一個呼叫代表它卡住了，
    # 再跑一次只會得到相同結果並繼續卡。明講「已經做過」比靜默重跑更能讓它改變策略。
    signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
    previous = [
        (n, json.dumps(a, sort_keys=True, ensure_ascii=False))
        for n, a in zip(ctx.calls, ctx.call_args)
    ]
    ctx.calls.append(name)
    ctx.call_args.append(args if isinstance(args, dict) else {})
    if signature in previous:
        logger.info("重複的工具呼叫 %s%s，直接短路", name, args)
        return json.dumps(
            {
                "error": "你已經用完全相同的參數呼叫過這個工具了",
                "hint": "重複呼叫不會得到不同結果。請改查別的面向、改用別的工具，"
                "或依現有資料收工。",
            },
            ensure_ascii=False,
        )
    try:
        if name == "search_law":
            return _tool_search_law(args, ctx)
        if name == "get_meta":
            return _tool_get_meta()
    except Exception as exc:  # noqa: BLE001 — 工具錯誤回給模型自行修正，不中斷迴圈
        logger.warning("工具 %s 執行失敗：%s", name, exc)
        return json.dumps({"error": f"工具執行失敗：{exc}"}, ensure_ascii=False)
    return json.dumps({"error": f"未知工具：{name}"}, ensure_ascii=False)
