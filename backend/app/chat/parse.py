"""將 reference/ 的法規文件切成 RAG 用的 Chunk（以「條」或「點」為單位）。"""

from __future__ import annotations

import html as htmllib
import re
from pathlib import Path

from app.chat.models import Chunk

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "reference"
GLRS = "https://glrs.moi.gov.tw/LawContent.aspx?id="
MOL = "https://laws.mol.gov.tw/FLAW/FLAWDAT0202.aspx?id="

# (相對 reference 路徑, 法規名稱, source_url, 修正日期, 狀態, 主題)
# 主題語料分包：rent＝租金補貼/租屋；ltc＝長照3.0；career＝職涯補助
# （產業新尖兵計畫＋失業給付）。fullcontext 依主題各自組裝
# system 前綴（獨立 context cache），避免跨主題干擾並降低單次請求 tokens。
CORPUS: list[tuple[str, str, str, str, str, str]] = [
    ("laws/GL001395_三百億元中央擴大租金補貼專案計畫作業規定.html",
     "三百億元中央擴大租金補貼專案計畫作業規定", GLRS + "GL001395", "民國115年01月09日", "current", "rent"),
    # 附表一/四/五（所得基準、金額分級、加碼倍數）——精算與問答的權威數字來源；
    # 缺了它，「弱勢加碼」「各縣市補多少」這類問題會因語料不含答案而答錯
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
    # 《住宅補貼作業規定》（FL042799，102年）已排除：屬被 300 億專案取代的
    # 舊制一般住宅補貼，與現行租金補貼語意高度相近，留在語料只會干擾模型
    ("laws/B0000001_民法_債編租賃_421-463.txt",
     "民法（債編·租賃）", "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=B0000001", "現行", "current", "rent"),
    # 社會弱勢身分的名詞定義來源：住宅法第4條列舉「特殊境遇家庭」等身分但未定義，
    # 認定標準在此條例第4條；缺了它，「怎樣算特殊境遇家庭」只能答查無相關規定
    ("laws/D0050075_特殊境遇家庭扶助條例.txt",
     "特殊境遇家庭扶助條例", "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=D0050075",
     "民國110年01月20日", "current", "rent"),
    # ---- 長照十年計畫 3.0 主題 ----
    ("laws/MOHW_長照十年計畫3.0_政策總覽.txt",
     "長照十年計畫3.0 政策總覽", "https://1966.gov.tw/LTC/cp-6572-85008-207.html",
     "民國115年03月09日", "current", "ltc"),
    # 核定本 182 頁僅節選「計畫目標＋執行策略」（民眾問答最需要的部分），節選原因見檔頭
    ("laws/MOHW_長照十年計畫3.0_核定本節選.txt",
     "長期照顧十年計畫3.0核定本",
     "https://www.mohw.gov.tw/dl-98526-31ea7422-1b07-414b-a2a4-51e38c070ee4.html",
     "民國114年12月31日核定", "current", "ltc"),
    ("laws/L0070040_長期照顧服務法.txt",
     "長期照顧服務法", "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=L0070040",
     "民國110年06月09日", "current", "ltc"),
    # 具體給付項目與額度（長照四包錢、住宿機構補助）——「有什麼補助」類問題的答案來源；
    # 缺了它只能答到策略層，講不出金額與服務內容
    ("laws/MOHW_長照服務項目與給付_1966.txt",
     "長照服務項目與給付", "https://1966.gov.tw/LTC/np-6450-207.html",
     "民國115年07月09日更新", "current", "ltc"),
    # 給付辦法附表：各長照等級額度、各照顧組合單價（含輔具 E 碼租賃/購置金額）、
    # 部分負擔比率——「電動輪椅補助多少」這類單項金額問題的權威來源
    ("laws/L0070059_長照給付辦法附表.txt",
     "長期照顧服務申請及給付辦法附表",
     "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=L0070059",
     "民國114年06月19日修正", "current", "ltc"),
    # ---- 職涯補助主題（產業新尖兵計畫＋失業給付）----
    # 行政規則（無 pcode）與勞動部主管法規全文取自 laws.mol.gov.tw（law.moj 禁爬的合規替代）
    ("laws/FL092538_產業新尖兵計畫.txt",
     "產業新尖兵計畫", MOL + "FL092538", "民國112年06月07日修正", "current", "career"),
    # 學習獎勵金（月8,000/3,000）不在計畫本文內，法源是這部要點；缺了它
    # 「參加產業新尖兵每月領多少」只能答訓練費補助、講不出獎勵金
    ("laws/FL094124_失業青年職前訓練獎勵要點.txt",
     "失業青年職前訓練獎勵要點", MOL + "FL094124", "民國112年06月07日", "current", "career"),
    ("laws/WDA_產業新尖兵計畫問答集.txt",
     "產業新尖兵計畫問答集",
     "https://elite.taiwanjobs.gov.tw/eDownload/Download?EDF_ID=47",
     "民國113年05月08日", "current", "career"),
    ("laws/FL023221_就業保險法.txt",
     "就業保險法", MOL + "FL023221", "民國111年01月12日", "current", "career"),
    ("laws/FL023222_就業保險法施行細則.txt",
     "就業保險法施行細則", MOL + "FL023222", "民國114年12月02日", "current", "career"),
    ("laws/FL055770_就業保險延長失業給付實施辦法.txt",
     "就業保險延長失業給付實施辦法", MOL + "FL055770", "民國99年09月10日", "current", "career"),
    ("laws/FL022803_就業促進津貼實施辦法.txt",
     "就業促進津貼實施辦法", MOL + "FL022803", "民國114年09月01日", "current", "career"),
    # 失業給付申請實務（金額/期間/眷屬加給/等待期/再認定/提早就業獎助）——勞保局官方說明；
    # 法條用語較生硬，這包是「怎麼領、領多少」口語問題的答案來源
    ("laws/BLI_失業給付與就保給付_彙整.txt",
     "失業給付與就保給付（勞保局彙整）",
     "https://www.bli.gov.tw/0006445.html", "民國115年01月28日更新", "current", "career"),
    # 投保薪資上下限（115年11級：29,500~45,800）——「失業給付最多能領多少」的計算依據
    ("laws/BLI_勞保投保薪資分級表_115.txt",
     "勞工保險投保薪資分級表（115年適用）",
     "https://www.bli.gov.tw/0005475.html", "民國114年11月21日修正發布", "current", "career"),
]

ARTICLE = re.compile(r"第\s*\d+(?:-\d+)?\s*條")
POINT = re.compile(r"^[一二三四五六七八九十百]{1,4}、")
TABLE = re.compile(r"^附表[一二三四五]")


def clean_html(raw: str) -> str:
    raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</td>|</li>|</h\d>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = htmllib.unescape(raw)
    lines = [re.sub(r"[ \t　]+", " ", ln).strip() for ln in raw.split("\n")]
    return "\n".join(ln for ln in lines if ln)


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


def _split_by_point(text: str) -> list[tuple[str, str]]:
    lines = text.split("\n")
    idxs = [i for i, ln in enumerate(lines) if POINT.match(ln)]
    if len(idxs) < 5:
        return []
    chunks: list[tuple[str, str]] = []
    preamble = "\n".join(lines[: idxs[0]]).strip()  # 首個列點前的導語不可丟（如章節目標說明）
    if len(preamble) >= 6:
        chunks.append(("前言", preamble))
    for j, i in enumerate(idxs):
        end = idxs[j + 1] if j + 1 < len(idxs) else len(lines)
        body = "\n".join(lines[i:end]).strip()
        ref = "第" + POINT.match(lines[i]).group().rstrip("、") + "點"
        if len(body) >= 6:
            chunks.append((ref, body))
    return chunks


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
    chunks: list[tuple[str, str]] = []
    for j, i in enumerate(idxs):
        end = idxs[j + 1] if j + 1 < len(idxs) else len(lines)
        body = "\n".join(lines[i:end]).strip()
        if len(body) >= 6:
            chunks.append((lines[i].split()[0][:5], body))  # 取完整標題 token：附表四之一≠附表四
    return chunks


# 單一 chunk 長度上限：遠端重排/嵌入模型的安全長度（實測 5K 字 chunk 會讓
# llama.cpp rerank 500）。超過者以滑窗細分為「原ref·n」子塊；全文內容不變
MAX_CHUNK_CHARS = 1200
# 迷你塊下限：十幾字的列點碎片（如「一、申請書。」）單獨成塊對檢索是雜訊，
# 且會把清單拆散（八大策略各自一塊誰也撈不全）；併回前一塊保持清單完整。
# 「條」ref 不併——法條再短也是獨立引用單位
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


def split_chunks(text: str) -> list[tuple[str, str]]:
    chunks = (
        _split_by_article(text)
        or _split_by_table(text)  # 附表檔優先於列點：附表內文常帶「一、二、…」規範列點
        or _split_by_point(text)
        or _split_by_window(text)
    )
    chunks = _merge_tiny(chunks)
    capped: list[tuple[str, str]] = []
    for ref, body in chunks:
        if len(body) <= MAX_CHUNK_CHARS:
            capped.append((ref, body))
        else:
            for i, (_, sub) in enumerate(_split_by_window(body, size=800)):
                capped.append((f"{ref}·{i + 1}", sub))
    return capped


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
        for ref, body in split_chunks(text):
            chunks.append(Chunk(
                id=str(cid), law_name=name, ref=ref, text=body,
                source_url=url, revised=revised, status=status, topic=entry_topic,
            ))
            cid += 1
    return chunks
