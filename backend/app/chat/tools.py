"""Agentic RAG 的工具層：把檢索、試算、後設資訊包成 LLM 可自主呼叫的工具。

設計原則：
- 工具回傳一律是「可讀的 JSON 字串」，讓模型能直接理解結果並決定下一步
- 工具永不拋例外：錯誤也以 {"error": …} 形式回給模型，讓 agent 自己修正參數
  （例如 estimate_subsidy 缺欄位時回 missing_fields，agent 就會改去追問使用者）
- 檢索結果按「子查詢」分組累積在 ToolContext，供生成階段分組呈現與 RRF 融合

兩個關鍵設計決定（皆為實測 bug 的修正，詳見下方對應註解）：
1. 每次 search_law 以「該子查詢自己」重排，不用使用者的完整原始問題
2. 跨呼叫的最終排序用 RRF（只吃名次、不吃分數），繞開分數不可比的問題
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.calc.engine import estimate
from app.calc.loader import latest_ruleset
from app.chat.models import RetrievedChunk
from app.chat.retrieve import retrieve_multi
from app.schemas.calc_io import CalcInput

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
                "本工具只回傳法規條文，不會回傳個案試算金額——"
                "使用者問「能領多少」時請改用 estimate_subsidy，不要試圖用條文湊出金額。"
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
            "name": "estimate_subsidy",
            "description": (
                "以確定性規則引擎試算租金補貼金額，回傳金額與逐步計算式。"
                "使用者問「能領多少」「補助多少錢」「金額怎麼算」時就呼叫此工具——"
                "它是金額的唯一正確來源；法規條文只寫規則、不含個案試算結果。"
                "參數只能填使用者明確說出的資料；缺少必要欄位時本工具會回報 missing_fields，"
                "屆時請向使用者追問，不得自行假設或代入常見值。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "county": {"type": "string", "description": "租屋縣市全名，用「臺」字，例：臺北市"},
                    "district": {
                        "type": "string",
                        # 刻意不放範例值：實測模型會直接照抄描述裡的範例（描述寫「例：板橋區」
                        # 時，使用者只說「新北市」也會被填成板橋區）。後端另有 grounding
                        # 檢查兜底，因為模型也會憑空生出描述裡沒有的行政區。
                        "description": (
                            "行政區。只有使用者明確說出時才填，未提及一律留空；"
                            "不可推測、不可代入常見行政區。部分縣市的補貼金額依行政區而定，"
                            "缺少時本工具會要求你向使用者追問。"
                        ),
                    },
                    "age": {"type": "integer", "description": "申請人年齡"},
                    "married": {"type": "boolean", "description": "是否已婚"},
                    "newlywed": {"type": "boolean", "description": "是否為 2 年內新婚"},
                    "marriage_after_115": {"type": "boolean", "description": "是否為 115/1/1 後登記結婚"},
                    "num_children": {"type": "integer", "description": "未成年子女數"},
                    "has_post_115_newborn": {"type": "boolean", "description": "是否有 115/1/1 後出生之新生兒"},
                    "owns_home": {"type": "boolean", "description": "家庭成員是否有自有住宅"},
                    "monthly_income_total": {"type": "integer", "description": "家庭每月總所得（元）"},
                    "income_below_threshold": {"type": "boolean", "description": "所得是否低於門檻（未給總所得時以此自評）"},
                    "household_size": {"type": "integer", "description": "家庭成員人數"},
                    "housing_legal": {"type": "boolean", "description": "租屋是否為合法住宅"},
                    "other_housing_subsidy": {"type": "boolean", "description": "是否正接受政府其他住宅補助"},
                    "disadvantage": {
                        "type": "string",
                        "enum": ["none", "mid_low_income", "low_income"],
                        "description": "經濟弱勢身分",
                    },
                    "social_disadvantage": {"type": "boolean", "description": "是否具社會弱勢身分（身障、原民、特境等）"},
                },
                "required": ["county", "age", "married", "owns_home", "housing_legal", "other_housing_subsidy"],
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

    user_message: str = ""  # grounding 檢查用：驗證參數值確實出自使用者原話
    user_fields: dict | None = None  # 理解 pass 擷取的使用者自述欄位；None＝該 pass 失敗
    default_topic: str | None = None
    results: list[tuple[str, list[RetrievedChunk]]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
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


def _grounded(value: str, message: str) -> bool:
    """字串參數是否確實出自使用者原話（容許省略行政區尾字，如「板橋」→「板橋區」）。

    只剝一個尾字且要求剩餘至少兩字。用 rstrip 會把「中區」剝成「中」、「南區」剝成
    「南」，而這個單字必然出現在縣市名裡（臺中市／臺南市），使檢查恆為真——
    臺中市與臺南市正是金額依行政區分級的縣市，等於這道防線對單字行政區完全失效。
    """
    value = value.strip()
    if not value:
        return False
    if value in message:
        return True
    short = value[:-1] if value[-1] in "區市鄉鎮" else value
    return len(short) >= 2 and short in message


def _corroborate(args: dict, ctx: ToolContext) -> tuple[dict, list[str]]:
    """只保留使用者確實自述過的欄位，回傳 (過濾後參數, 被捨棄的欄位)。

    為什麼需要這道關卡：`CalcInput` 有六個必填欄位，模型為了能呼叫工具**一定得填**，
    即使使用者從沒提過。實測「我30歲住臺北市，月收3萬，自己一個人租房子，能領多少？」
    模型自行補上 married=false、owns_home=false、housing_legal=true、
    other_housing_subsidy=false，然後自信地算出 3,600 元。其中 housing_legal 尤其危險
    ——頂加、違建、無房屋稅籍在台灣租屋市場很常見，那是硬性排除條件，
    假設成「符合」會讓根本不符資格的人拿到一個金額。

    權威來源是理解 pass（understand.py）的 fills：它是專門負責「使用者明確自述了什麼」
    的元件，有欄位白名單、逐欄型別驗證，以及「詢問制度句中的數字絕不擷取」的提示規則。
    模型在工具參數裡自行發明的值，一律不採信。
    """
    if ctx.user_fields is None:
        # 理解 pass 失敗代表沒有任何可佐證的依據。此時寧可不試算（使用者仍會拿到
        # 法規面向的回答），也不要輸出一個無法驗證的金額。
        return {}, ["<理解 pass 無結果，無法佐證任何欄位>"]
    kept: dict = {}
    dropped: list[str] = []
    for field_name, value in args.items():
        if field_name in ctx.user_fields:
            kept[field_name] = ctx.user_fields[field_name]  # 以使用者自述為準
        elif field_name in ("county", "district") and isinstance(value, str) and _grounded(
            value, ctx.user_message
        ):
            kept[field_name] = value  # 字面出現在原話中即可採信
        else:
            dropped.append(field_name)
    # 使用者說過但模型漏填的欄位一併補上（例如模型忘了帶 newlywed）
    for field_name, value in ctx.user_fields.items():
        kept.setdefault(field_name, value)
    return kept, dropped


def _tool_estimate_subsidy(args: dict, ctx: ToolContext) -> str:
    args, dropped = _corroborate(args, ctx)
    if dropped:
        logger.warning("捨棄未經使用者自述的試算欄位：%s", "、".join(dropped))

    rules = latest_ruleset()
    county_rule = rules.county(str(args.get("county") or ""))
    if county_rule is not None and county_rule.requires_district() and not args.get("district"):
        # 這類縣市缺行政區就算不出金額。明確回報缺欄位，而不是讓引擎回 None
        # ——否則 agent 只會看到「算不出來」，然後自己編一個行政區重試。
        return json.dumps(
            {
                "error": f"{args.get('county')} 的補貼金額依行政區而定，缺少行政區無法試算",
                "missing_fields": ["district"],
                "hint": "請向使用者追問實際居住的行政區，不得自行假設",
            },
            ensure_ascii=False,
        )

    try:
        inp = CalcInput(**args)
    except ValidationError as exc:
        missing = sorted({str(e["loc"][0]) if e["loc"] else "?" for e in exc.errors()})
        return json.dumps(
            {
                "error": "使用者尚未提供足夠資料，無法試算",
                "missing_fields": missing,
                "hint": "這些欄位使用者沒有明確說過。請在回答中向使用者追問，"
                "不要自行假設數值，也不要改用法規條文推算金額。",
            },
            ensure_ascii=False,
        )
    try:
        result = estimate(inp, latest_ruleset())
    except Exception as exc:  # noqa: BLE001 — 試算失敗不可拖垮整個問答
        logger.warning("agent 試算失敗：%s", exc)
        return json.dumps({"error": f"試算失敗：{exc}"}, ensure_ascii=False)

    steps = [f"{s.label}：{s.detail}" for s in result.steps]
    if not result.eligible:
        # 不符資格是合法且有用的結論（不是錯誤），照樣寫進 notes 供生成引用
        reasons = result.ineligible_reasons
        ctx.notes.append("試算引擎結果：不符申請資格\n" + "\n".join(f"- {r}" for r in reasons))
        return json.dumps(
            {"eligible": False, "ineligible_reasons": reasons, "steps": steps},
            ensure_ascii=False,
        )
    if result.estimated_amount is None:
        # 符合資格卻算不出金額代表輸入仍有缺口；絕不可回報成功，
        # 否則 notes 會寫入「每月 None 元」並被生成階段當成答案講給使用者。
        logger.warning("試算未產出金額，輸入=%s", sorted(args))
        return json.dumps(
            {
                "error": "資料不足以算出金額",
                "hint": "請確認並向使用者追問缺少的欄位，不要自行假設數值",
            },
            ensure_ascii=False,
        )

    ctx.notes.append(
        f"試算引擎結果：每月 {result.estimated_amount:,} 元\n"
        + "\n".join(f"- {s}" for s in steps)
    )
    return json.dumps(
        {"estimated_amount": result.estimated_amount, "steps": steps, "warnings": result.warnings},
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
    # 完全相同的呼叫直接短路，不再打一次檢索／試算：模型重複同一個呼叫代表它卡住了，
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
        if name == "estimate_subsidy":
            return _tool_estimate_subsidy(args, ctx)
        if name == "get_meta":
            return _tool_get_meta()
    except Exception as exc:  # noqa: BLE001 — 工具錯誤回給模型自行修正，不中斷迴圈
        logger.warning("工具 %s 執行失敗：%s", name, exc)
        return json.dumps({"error": f"工具執行失敗：{exc}"}, ensure_ascii=False)
    return json.dumps({"error": f"未知工具：{name}"}, ensure_ascii=False)
