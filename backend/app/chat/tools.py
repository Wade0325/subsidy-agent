"""Agentic RAG 的工具層：把法規檢索與規則表查詢包成 LLM 可自主呼叫的工具。

界線：工具參數只能是「查表條件」（縣市、行政區、級距、加碼類別），不能是
使用者屬性。「板橋區第三級的上限是多少」是規則問題，工具回答；「你能領多少」
是個案問題，只走問卷。因此模型結構上無法捏造使用者事實，所有算術也都在
確定性程式碼裡完成，模型只負責引述。

工具一律回傳可讀的 JSON 字串、永不拋例外——錯誤也以 {"error": …} 回給模型，
讓 agent 自行修正參數。
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field

from app import logs
from app.calc.loader import latest_ruleset
from app.chat.models import RetrievedChunk
from app.chat.retrieve import retrieve_multi

logger = logging.getLogger("rent.tools")

# RRF 常數，Cormack et al., SIGIR'09（https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf）
RRF_K = 60

TOPICS = {
    "rent": "租金補貼／租屋（住宅法、300億租金補貼專案）",
    "ltc": "長期照顧十年計畫 3.0（長照服務給付與支付基準）",
    "career": "職涯補助（產業新尖兵計畫、就業保險失業給付）",
}

# 加碼表的類別：描述「規則有哪些加碼」，而非「使用者屬於哪一種」
BONUS_CATEGORIES = {
    "single_youth": "單身青年",
    "newlywed_before_115": "新婚家庭（114/12/31 前登記結婚）",
    "newlywed_after_115": "新婚家庭（115/1/1 後登記結婚）",
    "child_before_115": "育有未成年子女（114/12/31 前）",
    "child_after_115": "育有未成年子女（含 115/1/1 後新生兒）",
    "economically_disadvantaged": "經濟弱勢",
    "socially_disadvantaged": "社會弱勢",
}

# 單一倍數的類別；育兒（child_*）倍數依子女數而定，另行處理
_FLAT_BONUS = {
    "single_youth": lambda b: b.single_youth,
    "newlywed_before_115": lambda b: b.newlywed.before_115,
    "newlywed_after_115": lambda b: b.newlywed.after_115,
    "economically_disadvantaged": lambda b: b.economically_disadvantaged,
    "socially_disadvantaged": lambda b: b.socially_disadvantaged,
}


def _json(obj: dict) -> str:
    """模型讀得懂中文，逃脫成 \\uXXXX 只是浪費 token。"""
    return json.dumps(obj, ensure_ascii=False)


def _error(message: str, **extra) -> str:
    """錯誤回給模型自行修正（missing_fields／hint／valid 等提示放 extra）。"""
    return _json({"error": message, **extra})


def _multiplier(category: str, num_children: int | None) -> tuple[float, str] | dict:
    """依加碼類別取倍數；參數無效時回傳可讓模型自我修正的 error dict。"""
    bonus = latest_ruleset().bonus
    if category in _FLAT_BONUS:
        return _FLAT_BONUS[category](bonus), BONUS_CATEGORIES[category]
    if category in ("child_before_115", "child_after_115"):
        if not (isinstance(num_children, int) and num_children >= 1):
            return {
                "error": "育兒加碼的倍數依子女數而定",
                "missing_fields": ["num_children"],
                "hint": "請指明要查詢幾名未成年子女的倍數（這是規則查詢，不是問使用者有幾個小孩）",
            }
        scale = getattr(bonus, category)
        return scale.multiplier(num_children), f"{BONUS_CATEGORIES[category]} {num_children} 人"
    return {"error": f"未知的加碼類別：{category}", "valid": list(BONUS_CATEGORIES)}


def _spec(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    parameters: dict = {"type": "object", "properties": properties}
    if required:
        parameters["required"] = required
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


_COUNTY_PROP = {"type": "string", "description": "縣市全名，用「臺」字"}

TOOL_SPECS = [
    _spec(
        "search_law",
        "檢索法規語料，回傳最相關的條文片段。需要法規「規則與依據」時呼叫；"
        "可針對不同面向分次呼叫（例如先查資格、再查加碼規則、再查應備文件）。"
        "本工具只回傳法規條文，不會回傳個案試算金額。",
        {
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
        ["query"],
    ),
    _spec(
        "get_amount_limit",
        "查詢某縣市（行政區）的每月補貼金額上限，可一併帶入加碼類別"
        "取得加碼後的上限。這是規則查詢，不是個案試算——參數是查表條件"
        "（縣市、行政區、級距、加碼類別），不是使用者的個人資料。"
        "回答金額相關問題時用它取值，不要自己從條文裡讀數字或自己做乘法。"
        "回答「可以補多少」「最高多少」這類還不知道級距的問題時，"
        "請省略 level 取得全部三級的上限，不要只挑其中一級。",
        {
            "county": _COUNTY_PROP,
            "level": {
                "type": "integer",
                "enum": [1, 2, 3],
                "description": "補貼金額的級距；省略則一次回傳全部三級的上限",
            },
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
        ["county"],
    ),
    _spec(
        "get_bonus_multiplier",
        "查詢租金補貼的加碼倍數。規則查詢，參數是加碼類別而非使用者身分。",
        {
            "category": {"type": "string", "enum": list(BONUS_CATEGORIES)},
            "num_children": {"type": "integer", "description": "child_* 類別的子女數"},
        },
        ["category"],
    ),
    _spec(
        "get_income_threshold",
        "查詢租金補貼的家庭成員平均每人每月所得基準。規則查詢，"
        "參數是縣市與家庭類型，不是使用者的實際所得。",
        {
            "county": _COUNTY_PROP,
            "household_type": {
                "type": "string",
                "enum": ["normal", "married_or_child"],
                "description": "normal＝一般（3.0 倍）；married_or_child＝新婚或育有未成年子女（3.5 倍）",
            },
        },
        ["county", "household_type"],
    ),
    _spec(
        "get_meta",
        "取得系統後設資訊：可查詢的補助主題、現行規則版本、支援的縣市與"
        "需選行政區之縣市。不確定問題屬於哪個主題、或需確認縣市／行政區時呼叫。",
        {},
    ),
]


@dataclass
class ToolContext:
    """一次 agent 迴圈共用的狀態：按子查詢分組累積檢索結果與工具觀察。"""

    default_topic: str | None = None
    results: list[tuple[str, list[RetrievedChunk]]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    call_args: list[dict] = field(default_factory=list)  # 與 calls 等長；供評測與重複偵測
    seen_chunks: set[str] = field(default_factory=set)  # 已回給模型看過的 chunk
    rule_facts: list[str] = field(default_factory=list)  # 規則查詢工具查得的事實（非個案試算）

    def ranked_hits(self, n: int = 6) -> list[RetrievedChunk]:
        """跨子查詢融合成單一有序清單（給使用者的引用編號）。

        用 RRF 而非分數排序：每個子查詢各自重排，分數量尺互不相同，直接比大小
        會讓「單面向但精準」的段落被「多面向但普通」的段落壓過去。RRF 只吃名次，
        且某 chunk 未出現在某清單只是不貢獻該項加總，而非被罰分。
        """
        scores: dict[str, float] = defaultdict(float)
        best: dict[str, RetrievedChunk] = {}
        for _query, hits in self.results:
            for rank, h in enumerate(hits, start=1):
                scores[h.chunk.id] += 1.0 / (RRF_K + rank)
                # 同一 chunk 可能被多個子查詢撈到，保留分數較高者作為代表
                cur = best.get(h.chunk.id)
                if cur is None or h.score > cur.score:
                    best[h.chunk.id] = h
        ordered = sorted(scores, key=lambda cid: scores[cid], reverse=True)
        return [best[cid] for cid in ordered[:n]]

    def groups_for(self, hits: list[RetrievedChunk]) -> list[tuple[str, list[str]]]:
        """把最終命中按「當初撈到它的子查詢」分組，回傳 [(子查詢, [chunk id])]。

        多面向問題（怎麼算／要什麼文件／能領多少）攤平成單一排序會丟失「哪份文件
        回答哪個面向」的對應關係。同一 chunk 歸屬到它名次最前的那個子查詢。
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
        return _error("query 不可為空")
    topic = args.get("topic")
    # 先驗型別：模型偶爾回 topic=["rent"]，對 dict 做 in 會因不可雜湊而拋錯
    if not isinstance(topic, str) or topic not in TOPICS:
        topic = None
    # 以「子查詢自己」重排，不用使用者的完整原始問題：agent 每次呼叫是一個有獨立
    # 意圖的子問題，拿全域問題重排會讓精準的子查詢目標掉出前 5，agent 因此拿不到
    # 想要的段落、反覆換句話重搜直到燒光預算。
    hits = retrieve_multi([query], rerank_query=query, topic=topic, n=5)
    if not hits and topic is not None:
        # 主題分包零命中多半是主題猜錯，自動以全語料再試一次
        hits = retrieve_multi([query], rerank_query=query, topic=None, n=5)
    ctx.results.append((query, hits))

    # 新穎率回饋：一條新東西都沒撈到時明講，讓模型改變策略而不是換句話再問一次
    fresh = [h for h in hits if h.chunk.id not in ctx.seen_chunks]
    ctx.seen_chunks.update(h.chunk.id for h in hits)
    if hits and not fresh:
        logger.info("這次查詢未帶來新資料（全部已見過）")
        return _json({
            "count": len(hits),
            "note": "這次檢索沒有帶來任何新段落，全部都是先前已經看過的內容。"
            "換句話重查同一件事不會有幫助——請改查別的面向，或依現有依據收工。",
        })
    return _json({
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
    })


def _tool_get_amount_limit(args: dict, ctx: ToolContext) -> str:
    county_name = str(args.get("county") or "")
    rules = latest_ruleset()
    rule = rules.county(county_name)
    level = args.get("level")
    if level is not None and level not in (1, 2, 3):
        return _error("level 必須是 1、2 或 3；省略則回傳全部三級")
    district = args.get("district") if isinstance(args.get("district"), str) else None
    if rule.requires_district() and not district:
        return _error(
            f"{county_name} 的補貼金額依行政區而定",
            missing_fields=["district"],
            hint="這是規則查詢：請指明要查哪個行政區的金額，或改用 get_meta 取得該縣市的行政區清單",
        )
    amounts = rule.resolve_amounts(district)
    if amounts is None:
        return _error(f"{county_name}{district or ''} 查無對應金額；行政區可能不屬於該縣市")
    # 省略 level＝查整張級距表：只回單級會誘使模型把該級講成「上限」
    levels = [level] if level else [1, 2, 3]
    bases = {lv: getattr(amounts, f"level_{lv}") for lv in levels}
    where = f"{rule.county}{district or ''}"
    result: dict = {"county": rule.county, "district": district}
    if level:
        result |= {"level": level, "base_amount": bases[level]}
        fact = f"{where} 第 {level} 級每月補貼金額上限 {bases[level]:,} 元（{rules.annexes.amount}）"
    else:
        result["base_amounts"] = {f"level_{lv}": v for lv, v in bases.items()}
        joined = "／".join(f"{bases[lv]:,}" for lv in levels)
        fact = f"{where} 第 1／2／3 級每月補貼金額上限分別為 {joined} 元（{rules.annexes.amount}）"

    category = args.get("bonus_category")
    if category:
        got = _multiplier(str(category), args.get("num_children"))
        if isinstance(got, dict):
            return _json(got)
        mult, label = got
        # 乘法在這裡做完，模型只負責引述——它自己算的數字會被生成端出處核對擋下
        totals = {lv: round(bases[lv] * mult) for lv in levels}
        if level:
            result |= {"bonus_category": category, "multiplier": mult,
                       "amount_with_bonus": totals[level]}
            fact += f"；套用「{label}」加碼 {mult} 倍後為 {totals[level]:,} 元（{rules.annexes.bonus}）"
        else:
            result |= {"bonus_category": category, "multiplier": mult,
                       "amounts_with_bonus": {f"level_{lv}": v for lv, v in totals.items()}}
            joined = "／".join(f"{totals[lv]:,}" for lv in levels)
            fact += f"；套用「{label}」加碼 {mult} 倍後分別為 {joined} 元（{rules.annexes.bonus}）"

    ctx.rule_facts.append(fact)
    return _json(result)


def _tool_get_bonus_multiplier(args: dict, ctx: ToolContext) -> str:
    got = _multiplier(str(args.get("category") or ""), args.get("num_children"))
    if isinstance(got, dict):
        return _json(got)
    mult, label = got
    ctx.rule_facts.append(f"加碼倍數：{label} 為 {mult} 倍（{latest_ruleset().annexes.bonus}）")
    return _json({"category": args.get("category"), "multiplier": mult, "label": label})


def _tool_get_income_threshold(args: dict, ctx: ToolContext) -> str:
    county_name = str(args.get("county") or "")
    household_type = args.get("household_type")
    if household_type not in ("normal", "married_or_child"):
        return _error("household_type 必須是 normal 或 married_or_child")
    rules = latest_ruleset()
    rule = rules.county(county_name)
    value = getattr(rule.income_threshold, household_type)
    label = "一般（最低生活費 3.0 倍）" if household_type == "normal" else "新婚或育有未成年子女（3.5 倍）"
    ctx.rule_facts.append(
        f"{rule.county} 家庭成員平均每人每月所得基準：{label} {value:,} 元（{rules.annexes.income}）"
    )
    return _json({"county": rule.county, "household_type": household_type, "threshold": value})


def _tool_get_meta(args: dict, ctx: ToolContext) -> str:
    rules = latest_ruleset()
    return _json({
        "topics": TOPICS,
        "rule_version": rules.rule_version,
        "counties": sorted(rules.counties),
        "counties_requiring_district": sorted(
            name for name, rule in rules.counties.items() if rule.requires_district()
        ),
    })


_HANDLERS = {
    "search_law": _tool_search_law,
    "get_amount_limit": _tool_get_amount_limit,
    "get_bonus_multiplier": _tool_get_bonus_multiplier,
    "get_income_threshold": _tool_get_income_threshold,
    "get_meta": _tool_get_meta,
}


def logged_name(name: str) -> str:
    """不存在的工具，名稱是模型編的，可能有提問的內容。"""
    return name if name in _HANDLERS else "（不存在的工具）"


def _signature(name: str, args: dict) -> tuple[str, str]:
    return name, json.dumps(args, sort_keys=True, ensure_ascii=False)


def dispatch(name: str, args: dict, ctx: ToolContext) -> str:
    """執行工具並回傳給模型的字串結果。未知工具與例外都轉成 error 字串。"""
    # 完全相同的呼叫直接短路：模型重複同一個呼叫代表它卡住了，再跑一次只會得到
    # 相同結果並繼續卡。明講「已經做過」比靜默重跑更能讓它改變策略。
    signature = _signature(name, args)
    repeated = any(
        _signature(n, a) == signature for n, a in zip(ctx.calls, ctx.call_args, strict=True)
    )
    ctx.calls.append(name)
    ctx.call_args.append(args if isinstance(args, dict) else {})
    if repeated:
        logger.info("重複的工具呼叫 %s，直接短路", logged_name(name))
        return _error(
            "你已經用完全相同的參數呼叫過這個工具了",
            hint="重複呼叫不會得到不同結果。請改查別的面向、改用別的工具，或依現有資料收工。",
        )
    handler = _HANDLERS.get(name)
    if handler is None:
        return _error(f"未知工具：{name}")
    try:
        return handler(args, ctx)
    except Exception as exc:  # noqa: BLE001 — 工具錯誤回給模型自行修正，不中斷迴圈
        logger.warning("工具 %s 執行失敗：%s", name, logs.failure(exc))
        return _error(f"工具執行失敗：{exc}")
