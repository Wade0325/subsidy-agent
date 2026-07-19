"""Agentic RAG 的工具層：把檢索、試算、後設資訊包成 LLM 可自主呼叫的工具。

設計原則：
- 工具回傳一律是「可讀的 JSON 字串」，讓模型能直接理解結果並決定下一步
- 工具永不拋例外：錯誤也以 {"error": …} 形式回給模型，讓 agent 自己修正參數
  （例如 estimate_subsidy 缺欄位時回 missing_fields，agent 就會改去追問使用者）
- 檢索到的 chunk 會累積在 ToolContext.hits，供最終生成階段做引用溯源
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.calc.engine import estimate
from app.calc.loader import latest_ruleset
from app.chat.models import RetrievedChunk
from app.chat.retrieve import retrieve_multi
from app.schemas.calc_io import CalcInput

logger = logging.getLogger("rent.tools")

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
                "檢索法規語料，回傳最相關的條文片段。需要法規依據時呼叫；"
                "可針對不同面向分次呼叫（例如先查資格、再查金額、再查應備文件）。"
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
                "只有在使用者已明確提供足夠個人資料時才呼叫；"
                "欄位不足會回傳 missing_fields，此時應改為向使用者追問，不要自行假設數值。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "county": {"type": "string", "description": "租屋縣市全名，用「臺」字，例：臺北市"},
                    "district": {"type": "string", "description": "行政區，例：板橋區；金額依行政區細分之縣市需提供"},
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
    """一次 agent 迴圈共用的狀態：累積檢索命中與非檢索類工具的觀察結果。"""

    default_topic: str | None = None
    hits: dict[str, RetrievedChunk] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)

    def ranked_hits(self, n: int = 6) -> list[RetrievedChunk]:
        """跨輪合併：同 chunk 取較高分，依重排分數排序取前 n。
        所有輪次都對同一原始問題重排，分數同一量尺可直接比較。"""
        return sorted(self.hits.values(), key=lambda h: h.score, reverse=True)[:n]


def _tool_search_law(args: dict, ctx: ToolContext, rerank_query: str) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return json.dumps({"error": "query 不可為空"}, ensure_ascii=False)
    topic = args.get("topic")
    if topic not in TOPICS:
        topic = None  # 模型給了無效主題就退回全語料，別讓整次檢索空手而歸
    hits = retrieve_multi([query], rerank_query=rerank_query, topic=topic, n=5)
    if not hits and topic is not None:
        # 主題分包零命中多半是主題猜錯，自動以全語料再試一次
        hits = retrieve_multi([query], rerank_query=rerank_query, topic=None, n=5)
    for h in hits:
        existing = ctx.hits.get(h.chunk.id)
        if existing is None or h.score > existing.score:
            ctx.hits[h.chunk.id] = h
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


def _tool_estimate_subsidy(args: dict, ctx: ToolContext) -> str:
    try:
        inp = CalcInput(**args)
    except ValidationError as exc:
        missing = sorted({str(e["loc"][0]) if e["loc"] else "?" for e in exc.errors()})
        return json.dumps(
            {
                "error": "欄位不足或無效，無法試算",
                "missing_fields": missing,
                "hint": "請改為向使用者追問這些欄位，不要自行假設數值",
            },
            ensure_ascii=False,
        )
    try:
        result = estimate(inp, latest_ruleset())
    except Exception as exc:  # noqa: BLE001 — 試算失敗不可拖垮整個問答
        logger.warning("agent 試算失敗：%s", exc)
        return json.dumps({"error": f"試算失敗：{exc}"}, ensure_ascii=False)
    steps = [f"{s.label}：{s.detail}" for s in result.steps]
    ctx.notes.append(
        f"試算引擎結果：每月 {result.estimated_amount} 元\n" + "\n".join(f"- {s}" for s in steps)
    )
    return json.dumps(
        {"estimated_amount": result.estimated_amount, "steps": steps},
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


def dispatch(name: str, args: dict, ctx: ToolContext, rerank_query: str) -> str:
    """執行工具並回傳給模型的字串結果。未知工具與例外都轉成 error 字串。"""
    ctx.calls.append(name)
    try:
        if name == "search_law":
            return _tool_search_law(args, ctx, rerank_query)
        if name == "estimate_subsidy":
            return _tool_estimate_subsidy(args, ctx)
        if name == "get_meta":
            return _tool_get_meta()
    except Exception as exc:  # noqa: BLE001 — 工具錯誤回給模型自行修正，不中斷迴圈
        logger.warning("工具 %s 執行失敗：%s", name, exc)
        return json.dumps({"error": f"工具執行失敗：{exc}"}, ensure_ascii=False)
    return json.dumps({"error": f"未知工具：{name}"}, ensure_ascii=False)
