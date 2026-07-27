"""將 reference/ 的法規文件切成 RAG 用的 Chunk（以「條」或「點」為單位）。"""

from __future__ import annotations

import html as htmllib
import logging
import re
from collections.abc import Callable
from pathlib import Path

from app.chat.models import Chunk

logger = logging.getLogger("rent.parse")

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "reference"
GLRS = "https://glrs.moi.gov.tw/LawContent.aspx?id="
MOL = "https://laws.mol.gov.tw/FLAW/FLAWDAT0202.aspx?id="

# (相對 reference 路徑, 法規名稱, source_url, 修正日期, 狀態, 主題)
# 主題分包：rent＝租金補貼/租屋；ltc＝長照3.0；career＝職涯補助
CORPUS: list[tuple[str, str, str, str, str, str]] = [
    ("laws/GL001395_三百億元中央擴大租金補貼專案計畫作業規定.html",
     "三百億元中央擴大租金補貼專案計畫作業規定", GLRS + "GL001395", "民國115年01月09日", "current", "rent"),
    # 附表一/四/五（所得基準、金額分級、加碼倍數）：精算與問答的權威數字來源。
    # 文字轉錄自 glrs 附表 PDF；顯示用 source_url 依 ref 覆寫成官方網頁（RENT_TABLE_URLS），
    # 引用連結點開要能直接看到數字、不觸發下載
    ("laws/GL001395_作業規定附表_115.txt",
     "三百億元中央擴大租金補貼專案計畫作業規定",
     "https://glrs.moi.gov.tw/Download.ashx?FileID=24830&id=GL001395&type=LAW",
     "民國115年01月09日", "current", "rent"),
    ("laws/GL000315_住宅法.html", "住宅法", GLRS + "GL000315", "民國115年03月04日", "current", "rent"),
    ("laws/GL000438_住宅法施行細則.html", "住宅法施行細則", GLRS + "GL000438", "民國113年12月12日", "current", "rent"),
    ("laws/GL001049_租賃住宅市場發展及管理條例.html",
     "租賃住宅市場發展及管理條例", GLRS + "GL001049", "民國112年02月08日", "current", "rent"),
    ("laws/GL001084_租賃住宅市場發展及管理條例施行細則.html",
     "租賃住宅市場發展及管理條例施行細則", GLRS + "GL001084", "民國113年05月28日", "current", "rent"),
    ("laws/GL000907_住宅租賃定型化契約應記載及不得記載事項.html",
     "住宅租賃定型化契約應記載及不得記載事項", GLRS + "GL000907", "民國114年04月18日", "current", "rent"),
    ("laws/FL003034_土地法.html", "土地法", GLRS + "FL003034", "民國113年08月07日", "current", "rent"),
    # 《住宅補貼作業規定》（FL042799）刻意不收：舊制一般住宅補貼與現行租金補貼
    # 語意高度相近，留在語料只會干擾模型
    ("laws/B0000001_民法_債編租賃_421-463.txt",
     "民法（債編·租賃）", "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=B0000001", "現行", "current", "rent"),
    # 住宅法第4條列舉「特殊境遇家庭」等身分但未定義，認定標準在此條例第4條
    ("laws/D0050075_特殊境遇家庭扶助條例.txt",
     "特殊境遇家庭扶助條例", "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=D0050075",
     "民國110年01月20日", "current", "rent"),
    # ---- 長照十年計畫 3.0 主題 ----
    ("laws/MOHW_長照十年計畫3.0_政策總覽.txt",
     "長照十年計畫3.0 政策總覽", "https://1966.gov.tw/LTC/cp-6572-85008-207.html",
     "民國115年03月09日", "current", "ltc"),
    # 核定本 182 頁僅節選「計畫目標＋執行策略」，節選原因見檔頭
    # 核定本全文無網頁版（182頁 PDF），來源指政策總覽頁：頁面本身有八大面向摘要，
    # 核定本 PDF 掛為頁面附件（點來源不觸發下載）
    ("laws/MOHW_長照十年計畫3.0_核定本節選.txt",
     "長期照顧十年計畫3.0核定本",
     "https://1966.gov.tw/LTC/cp-6572-85008-207.html",
     "民國114年12月31日核定", "current", "ltc"),
    ("laws/L0070040_長期照顧服務法.txt",
     "長期照顧服務法", "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=L0070040",
     "民國110年06月09日", "current", "ltc"),
    # 具體給付項目與額度（長照四包錢、住宿機構補助）：「有什麼補助」類問題的答案來源
    ("laws/MOHW_長照服務項目與給付_1966.txt",
     "長照服務項目與給付", "https://1966.gov.tw/LTC/np-6450-207.html",
     "民國115年07月09日更新", "current", "ltc"),
    # 各長照等級額度、照顧組合單價（含輔具 E 碼）、部分負擔比率：單項金額問題的來源
    ("laws/L0070059_長照給付辦法附表.txt",
     "長期照顧服務申請及給付辦法附表",
     "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=L0070059",
     "民國114年06月19日修正", "current", "ltc"),
    # 本文節選：給付對象等級（第7條）與部分負擔第一/二/三類身分別定義（第14條）
    # ——附表只有比率沒有身分定義，健檢方案引用與規則表對帳需要這段
    ("laws/L0070059_長照給付辦法_本文節選.txt",
     "長期照顧服務申請及給付辦法",
     "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=L0070059",
     "民國114年06月19日修正", "current", "ltc"),
    # ---- 職涯補助主題（產業新尖兵計畫＋失業給付）----
    # 行政規則（無 pcode）取自 laws.mol.gov.tw（law.moj 禁爬，此為合規替代）
    ("laws/FL092538_產業新尖兵計畫.txt",
     "產業新尖兵計畫", MOL + "FL092538", "民國112年06月07日修正", "current", "career"),
    # 學習獎勵金（月8,000/3,000）不在計畫本文內，法源是這部要點
    ("laws/FL094124_失業青年職前訓練獎勵要點.txt",
     "失業青年職前訓練獎勵要點", MOL + "FL094124", "民國112年06月07日", "current", "career"),
    # 問答集無網頁版，來源指下載專區明細頁（網頁，列出常見問題 PDF，點來源不觸發下載）
    ("laws/WDA_產業新尖兵計畫問答集.txt",
     "產業新尖兵計畫問答集",
     "https://elite.taiwanjobs.gov.tw/eDownload/Detail?ED_ID=5",
     "民國113年05月08日", "current", "career"),
    ("laws/FL023221_就業保險法.txt",
     "就業保險法", MOL + "FL023221", "民國111年01月12日", "current", "career"),
    ("laws/FL023222_就業保險法施行細則.txt",
     "就業保險法施行細則", MOL + "FL023222", "民國114年12月02日", "current", "career"),
    ("laws/FL055770_就業保險延長失業給付實施辦法.txt",
     "就業保險延長失業給付實施辦法", MOL + "FL055770", "民國99年09月10日", "current", "career"),
    ("laws/FL022803_就業促進津貼實施辦法.txt",
     "就業促進津貼實施辦法", MOL + "FL022803", "民國114年09月01日", "current", "career"),
    # 失業給付申請實務（金額/期間/眷屬加給/等待期/再認定/提早就業獎助）：
    # 法條用語生硬，這包勞保局說明才是「怎麼領、領多少」口語問題的答案來源
    ("laws/BLI_失業給付與就保給付_彙整.txt",
     "失業給付與就保給付（勞保局彙整）",
     "https://www.bli.gov.tw/0006445.html", "民國115年01月28日更新", "current", "career"),
    # 投保薪資上下限（115年11級：29,500~45,800）：「失業給付最多能領多少」的計算依據
    ("laws/BLI_勞保投保薪資分級表_115.txt",
     "勞工保險投保薪資分級表（115年適用）",
     "https://www.bli.gov.tw/0005475.html", "民國114年11月21日修正發布", "current", "career"),
]

# 租金補貼附表 chunk 的顯示來源：附表一在不動產資訊平台「申請條件」頁（表2），
# 附表四/五在官方申請網站「分級制度說明」頁。key 用 startswith 比對，涵蓋「附表四·1」子塊
RENT_TABLES_FILE = "laws/GL001395_作業規定附表_115.txt"
RENT_TABLE_URLS = {
    "附表一": "https://pip.moi.gov.tw/Publicize/Info/B1020?y=115&n=%E7%94%B3%E8%AB%8B%E6%A2%9D%E4%BB%B6",
    "附表四": "https://has.nlma.gov.tw/house300e/front/infoExtend",
    "附表五": "https://has.nlma.gov.tw/house300e/front/infoExtend",
}

ARTICLE = re.compile(r"第\s*\d+(?:-\d+)?\s*條")
POINT = re.compile(r"^[一二三四五六七八九十百]{1,4}、")
TABLE = re.compile(r"^附表[一二三四五]")

# glrs 網頁殼的導覽與頁尾殘渣（「您的瀏覽器不支援JavaScript…」那批）：
# 不濾掉會整包留在「點」策略的前言塊、以及每檔最後一塊的尾端進入語料。
# 只做「整行」比對——法條內文的完整句子不會剛好等於選單詞，誤殺風險可控。
_CHROME_LINES = {
    "跳到主要內容區塊", "主管法規查詢系統", ":::", "網站導覽", "使用手冊", "回首頁",
    "English", "請輸入關鍵字", "整合查詢", "最新訊息", "法規體系", "法規檢索",
    "草案預告", "相關網站", "現在位置：", "法規內容", "友善列印",
    "法規功能按鈕區", "條文檢索", "法規沿革", "歷史法規", "回上方",
    "電話總機：", "1996",
}
_CHROME_PREFIXES = (
    "您的瀏覽器不支援JavaScript",
    "內政部主管法規共用系統-",
    "跳到主要內容區塊",  # 「跳到主要內容區塊 -->」變體
    "內政部：",  # 頁尾地址
    "傳真電話：",
    "系統版本：",
    "系統更新日期：",
    "瀏覽人數：",
)


def _is_chrome(line: str) -> bool:
    """網頁殼殘渣行；行尾 .pdf 是附件連結檔名（曾把「第1條之1修正總說明及條文.pdf」
    誤當成第 1 條的起點，切出一個假條文塊）。"""
    return (
        line in _CHROME_LINES
        or line.startswith(_CHROME_PREFIXES)
        or line.endswith(".pdf")
    )


def clean_html(raw: str) -> str:
    raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</td>|</li>|</h\d>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = htmllib.unescape(raw)
    lines = [re.sub(r"[ \t　]+", " ", ln).strip() for ln in raw.split("\n")]
    return "\n".join(ln for ln in lines if ln and not _is_chrome(ln))


def _split_by_article(text: str) -> list[tuple[str, str]]:
    marks = list(ARTICLE.finditer(text))
    if len(marks) < 5:
        return []
    chunks: list[tuple[str, str]] = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.start():end].strip()
        if len(body) >= 6:
            chunks.append((re.sub(r"\s+", "", m.group()), body))
    return chunks


MIN_BODY_CHARS = 6  # 比這更短的段落是空標題或殘渣，不成塊


def _split_at_lines(
    lines: list[str],
    idxs: list[int],
    ref_of: Callable[[str], str],
    keep_preamble: bool = False,
) -> list[tuple[str, str]]:
    """以「起始行索引」把行切成段：第 i 段是 idxs[i] 到下一個起始行之前。"""
    chunks: list[tuple[str, str]] = []
    if keep_preamble:
        preamble = "\n".join(lines[: idxs[0]]).strip()  # 首個列點前的導語不可丟（如章節目標說明）
        if len(preamble) >= MIN_BODY_CHARS:
            chunks.append(("前言", preamble))
    for j, i in enumerate(idxs):
        end = idxs[j + 1] if j + 1 < len(idxs) else len(lines)
        body = "\n".join(lines[i:end]).strip()
        if len(body) >= MIN_BODY_CHARS:
            chunks.append((ref_of(lines[i]), body))
    return chunks


def _split_by_point(text: str) -> list[tuple[str, str]]:
    lines = text.split("\n")
    idxs = [i for i, ln in enumerate(lines) if POINT.match(ln)]
    if len(idxs) < 5:
        return []
    return _split_at_lines(
        lines, idxs, lambda ln: "第" + POINT.match(ln).group().rstrip("、") + "點", True
    )


def _split_by_window(text: str, size: int = 400) -> list[tuple[str, str]]:
    parts = re.split(r"(?<=[。；\n])", text)
    chunks: list[str] = []
    buf = ""
    for p in parts:
        if len(buf) + len(p) > size and buf:
            chunks.append(buf.strip())
            buf = ""
        buf += p
    if buf.strip():
        chunks.append(buf.strip())
    return [(f"片段{i + 1}", c) for i, c in enumerate(chunks) if len(c) >= 10]


def _split_by_table(text: str) -> list[tuple[str, str]]:
    """附表檔案：以「附表X」起始行分段，ref 取「附表X」。標題前的檔頭略過。"""
    lines = text.split("\n")
    idxs = [i for i, ln in enumerate(lines) if TABLE.match(ln)]
    if len(idxs) < 2:
        return []
    # 取完整標題 token：附表四之一≠附表四
    return _split_at_lines(lines, idxs, lambda ln: ln.split()[0][:5])


# chunk 長度上限：超過會讓 llama.cpp rerank 回 500。超過者以滑窗細分為「原ref·n」子塊
MAX_CHUNK_CHARS = 1200
# 迷你塊下限：十幾字的列點碎片（「一、申請書。」）單獨成塊對檢索是雜訊，且會把清單
# 拆散得誰也撈不全，故併回前一塊。「條」ref 不併——法條再短也是獨立引用單位
MIN_CHUNK_CHARS = 60


def _merge_tiny(chunks: list[tuple[str, str]]) -> list[tuple[str, str]]:
    merged: list[tuple[str, str]] = []
    for ref, body in chunks:
        if merged and len(body) < MIN_CHUNK_CHARS and "條" not in ref:
            prev_ref, prev_body = merged[-1]
            merged[-1] = (prev_ref, prev_body + "\n" + body)
        else:
            merged.append((ref, body))
    return merged


def split_chunks(text: str) -> tuple[str, list[tuple[str, str]]]:
    """切塊並回報採用的策略：(策略名, [(ref, body), ...])。"""
    for strategy, splitter in (
        ("條", _split_by_article),
        ("附表", _split_by_table),  # 附表優先於列點：附表內文常帶「一、二、…」列點
        ("點", _split_by_point),
        ("滑窗", _split_by_window),
    ):
        raw = splitter(text)
        if raw:
            break
    chunks = _merge_tiny(raw)
    if len(chunks) < len(raw):
        logger.debug("迷你塊合併：%d 塊（<%d字的碎片）併回前塊", len(raw) - len(chunks), MIN_CHUNK_CHARS)
    capped: list[tuple[str, str]] = []
    for ref, body in chunks:
        if len(body) <= MAX_CHUNK_CHARS:
            capped.append((ref, body))
        else:
            subs = _split_by_window(body, size=800)
            logger.debug("超長塊細分：《%s》%d 字（>%d）→ %d 個「%s·n」子塊",
                         ref, len(body), MAX_CHUNK_CHARS, len(subs), ref)
            for i, (_, sub) in enumerate(subs):
                capped.append((f"{ref}·{i + 1}", sub))
    return strategy, capped


def build_chunks(topic: str | None = None) -> list[Chunk]:
    """組裝語料 chunks；topic 指定時只回傳該主題（None＝全部，RAG 索引用）。"""
    chunks: list[Chunk] = []
    cid = 0
    for rel, name, url, revised, status, entry_topic in CORPUS:
        if topic is not None and entry_topic != topic:
            continue
        path = REFERENCE_DIR / rel
        raw = path.read_text(encoding="utf-8", errors="ignore")
        text = clean_html(raw) if path.suffix == ".html" else raw
        strategy, pieces = split_chunks(text)
        if not pieces:
            logger.warning("切塊 %s：切出 0 塊，來源可能是空檔或格式異常", path.name)
            continue
        lens = [len(b) for _, b in pieces]
        logger.info("切塊 %s：主題=%s 策略=%s → %d 塊（長度 min/avg/max = %d/%d/%d 字）",
                    path.name, entry_topic, strategy,
                    len(pieces), min(lens), sum(lens) // len(lens), max(lens))
        for ref, body in pieces:
            src = url
            if rel == RENT_TABLES_FILE:
                src = next((u for k, u in RENT_TABLE_URLS.items() if ref.startswith(k)), url)
            logger.debug("  chunk[%d]《%s·%s》%d 字｜%s…",
                         cid, name, ref, len(body), body[:40].replace("\n", "␤"))
            chunks.append(Chunk(
                id=str(cid), law_name=name, ref=ref, text=body,
                source_url=src, revised=revised, status=status, topic=entry_topic,
            ))
            cid += 1
    logger.info("切塊完成：共 %d 塊（topic=%s）", len(chunks), topic or "全部")
    return chunks
