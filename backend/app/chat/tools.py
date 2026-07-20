"""Agentic RAG 的工具層：把法規檢索與後設資訊包成 LLM 可自主呼叫的工具。

設計原則：
- 工具回傳一律是「可讀的 JSON 字串」，讓模型能直接理解結果並決定下一步
- 工具永不拋例外：錯誤也以 {"error": …} 形式回給模型，讓 agent 自己修正參數
- 檢索結果按「子查詢」分組累積在 ToolContext，供生成階段分組呈現與 RRF 融合

**工具參數只能是「法規座標」，不能是「使用者屬性」**——這是本層最重要的界線。

曾經有過 estimate_subsidy（吃 CalcInput：婚姻、所得、是否合法住宅…）。那是錯的：
必填欄位逼得 LLM 必須發明使用者沒說過的事實才能呼叫工具。實測它補上
housing_legal=true（頂加、違建是硬性排除條件）、捏造行政區（分區縣市最多差
1,400 元/月），然後自信地給出金額。後續加的 grounding 與佐證關卡都只是在補
這條縫，每補一層又長出新的繞過。

現在的規則座標工具（get_amount_limit / get_bonus_multiplier /
get_income_threshold）不接受任何使用者屬性，因此**結構上不可能捏造使用者事實**：
「板橋區第三級的上限是多少」是規則問題，「你能領多少」是個案問題，後者只走問卷。

附帶好處是所有算術都在確定性程式碼裡完成，模型只負責引述——它自己讀附表、
自己做乘法正是先前把單身者讀成「第二級 4,000 元」的原因。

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

# 附表五的加碼類別。這是「法規座標」——描述的是規則本身有哪些加碼，
# 而不是「這個使用者屬於哪一種」。後者是個案判定，只能走問卷。
BONUS_CATEGORIES = {
    "single_youth": "單身青年",
    "newlywed_before_115": "新婚家庭（114/12/31 前登記結婚）",
    "newlywed_after_115": "新婚家庭（115/1/1 後登記結婚）",
    "child_before_115": "育有未成年子女（114/12/31 前）",
    "child_after_115": "育有未成年子女（含 115/1/1 後新生兒）",
    "economically_disadvantaged": "經濟弱勢",
    "socially_disadvantaged": "社會弱勢",
}


def _multiplier(category: str, num_children: int | None) -> tuple[float, str] | dict:
    """依加碼類別取倍數；參數無效時回傳可讓模型自我修正的 error dict。"""
    bonus = latest_ruleset().bonus
    if category == "single_youth":
        return bonus.single_youth, BONUS_CATEGORIES[category]
    if category == "newlywed_before_115":
        return bonus.newlywed.before_115, BONUS_CATEGORIES[category]
    if category == "newlywed_after_115":
        return bonus.newlywed.after_115, BONUS_CATEGORIES[category]
    if category in ("child_before_115", "child_after_115"):
        n = num_children if isinstance(num_children, int) and num_children >= 1 else None
        if n is None:
            return {
                "error": "育兒加碼的倍數依子女數而定",
                "missing_fields": ["num_children"],
                "hint": "請指明要查詢幾名未成年子女的倍數（這是規則查詢，不是問使用者有幾個小孩）",
            }
        scale = getattr(latest_ruleset().bonus, category)
        return scale.multiplier(n), f"{BONUS_CATEGORIES[category]} {n} 人"
    if category == "economically_disadvantaged":
        return bonus.economically_disadvantaged, BONUS_CATEGORIES[category]
    if category == "socially_disadvantaged":
        return bonus.socially_disadvantaged, BONUS_CATEGORIES[category]
    return {"error": f"未知的加碼類別：{category}", "valid": list(BONUS_CATEGORIES)}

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
            "name": "get_amount_limit",
            "description": (
                "查詢「某縣市某行政區某級距」的每月補貼金額上限，可一併帶入加碼類別"
                "取得加碼後的上限。這是規則查詢，不是個案試算——參數是法規座標"
                "（縣市、行政區、級距、加碼類別），不是使用者的個人資料。"
                "回答金額相關問題時用它取值，不要自己從條文裡讀數字或自己做乘法。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "county": {"type": "string", "description": "縣市全名，用「臺」字"},
                    "level": {"type": "integer", "enum": [1, 2, 3], "description": "附表四的級距"},
                    "district": {
                        "type": "string",
                        "description": "行政區；部分縣市金額依行政區而定，此時必填",
                    },
                    "bonus_category": {
                        "type": "string",
                        "enum": list(BONUS_CATEGORIES),
                        "description": "加碼類別；帶入則一併回傳加碼後上限（乘法由本工具計算）",
                    },
                    "num_children": {
                        "type": "integer",
                        "description": "育兒加碼的子女數（bonus_category 為 child_* 時使用）",
                    },
                },
                "required": ["county", "level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_bonus_multiplier",
            "description": (
                "查詢附表五的加碼倍數。規則查詢，參數是加碼類別而非使用者身分。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": list(BONUS_CATEGORIES)},
                    "num_children": {"type": "integer", "description": "child_* 類別的子女數"},
                },
                "required": ["category"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_income_threshold",
            "description": (
                "查詢附表一的家庭成員平均每人每月所得基準。規則查詢，"
                "參數是縣市與家庭類型，不是使用者的實際所得。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "county": {"type": "string", "description": "縣市全名，用「臺」字"},
                    "household_type": {
                        "type": "string",
                        "enum": ["normal", "married_or_child"],
                        "description": "normal＝一般（3.0 倍）；married_or_child＝新婚或育有未成年子女（3.5 倍）",
                    },
                },
                "required": ["county", "household_type"],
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
    rule_facts: list[str] = field(default_factory=list)  # 規則座標工具查得的事實（非個案試算）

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


def _tool_get_amount_limit(args: dict, ctx: ToolContext) -> str:
    county_name = str(args.get("county") or "")
    rule = latest_ruleset().county(county_name)
    level = args.get("level")
    if level not in (1, 2, 3):
        return json.dumps({"error": "level 必須是 1、2 或 3"}, ensure_ascii=False)
    district = args.get("district") if isinstance(args.get("district"), str) else None
    if rule.requires_district() and not district:
        return json.dumps(
            {
                "error": f"{county_name} 的補貼金額依行政區而定",
                "missing_fields": ["district"],
                "hint": "這是規則查詢：請指明要查哪個行政區的金額，或改用 get_meta 取得該縣市的行政區清單",
            },
            ensure_ascii=False,
        )
    amounts = rule.resolve_amounts(district)
    if amounts is None:
        return json.dumps(
            {"error": f"{county_name}{district or ''} 查無對應金額；行政區可能不屬於該縣市"},
            ensure_ascii=False,
        )
    base = getattr(amounts, f"level_{level}")
    where = f"{rule.county}{district or ''}"
    result: dict = {"county": rule.county, "district": district, "level": level, "base_amount": base}
    fact = f"{where} 第 {level} 級每月補貼金額上限 {base:,} 元（附表四）"

    category = args.get("bonus_category")
    if category:
        got = _multiplier(str(category), args.get("num_children"))
        if isinstance(got, dict):
            return json.dumps(got, ensure_ascii=False)
        mult, label = got
        # 乘法在這裡做完，模型只負責引述——它自己算的數字會被生成端接地檢查擋下
        total = round(base * mult)
        result |= {"bonus_category": category, "multiplier": mult, "amount_with_bonus": total}
        fact += f"；套用「{label}」加碼 {mult} 倍後為 {total:,} 元（附表五）"

    ctx.rule_facts.append(fact)
    return json.dumps(result, ensure_ascii=False)


def _tool_get_bonus_multiplier(args: dict, ctx: ToolContext) -> str:
    got = _multiplier(str(args.get("category") or ""), args.get("num_children"))
    if isinstance(got, dict):
        return json.dumps(got, ensure_ascii=False)
    mult, label = got
    ctx.rule_facts.append(f"加碼倍數：{label} 為 {mult} 倍（附表五）")
    return json.dumps({"category": args.get("category"), "multiplier": mult, "label": label},
                      ensure_ascii=False)


def _tool_get_income_threshold(args: dict, ctx: ToolContext) -> str:
    county_name = str(args.get("county") or "")
    household_type = args.get("household_type")
    if household_type not in ("normal", "married_or_child"):
        return json.dumps(
            {"error": "household_type 必須是 normal 或 married_or_child"}, ensure_ascii=False
        )
    rule = latest_ruleset().county(county_name)
    value = getattr(rule.income_threshold, household_type)
    label = "一般（最低生活費 3.0 倍）" if household_type == "normal" else "新婚或育有未成年子女（3.5 倍）"
    ctx.rule_facts.append(
        f"{rule.county} 家庭成員平均每人每月所得基準：{label} {value:,} 元（附表一）"
    )
    return json.dumps(
        {"county": rule.county, "household_type": household_type, "threshold": value},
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
        if name == "get_amount_limit":
            return _tool_get_amount_limit(args, ctx)
        if name == "get_bonus_multiplier":
            return _tool_get_bonus_multiplier(args, ctx)
        if name == "get_income_threshold":
            return _tool_get_income_threshold(args, ctx)
        if name == "get_meta":
            return _tool_get_meta()
    except Exception as exc:  # noqa: BLE001 — 工具錯誤回給模型自行修正，不中斷迴圈
        logger.warning("工具 %s 執行失敗：%s", name, exc)
        return json.dumps({"error": f"工具執行失敗：{exc}"}, ensure_ascii=False)
    return json.dumps({"error": f"未知工具：{name}"}, ensure_ascii=False)
