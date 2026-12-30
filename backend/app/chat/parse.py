"""將 reference/ 的法規文件切成 RAG 用的 Chunk，並標出每段的句段位置。

每份文件依版面選切法（LAYOUTS 指定，未指定則依內容判斷）：
- article：法律與法規命令，以行首「第 X 條」為界（含國字條號與「條之一」）
- point：行政規則，以行首「一、」為界；「壹、」「貳、」大段落各自起算，
  「附件X」自成一塊
- table：附表檔，以「附表X」為界；附表內每筆照顧組合紀錄各成一塊
- section：整理自網頁的彙整檔，以「◎ 標題」為界，每段帶自己的原頁網址
- outline：計畫文件，以「第X節」為界，節內再依「一、」細分
- qa：問答集，以題號為界
- window：沒有可用結構時依句號滑窗
"""

from __future__ import annotations

import html as htmllib
import logging
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from app.chat.links import jump_to, open_at
from app.chat.models import Chunk
from app.chat.refs import ARTICLE_HEAD, cn_int
from app.chat.segments import split_segments

logger = logging.getLogger("rent.parse")

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "reference"
GLRS = "https://glrs.moi.gov.tw/LawContent.aspx?id="
MOL = "https://laws.mol.gov.tw/FLAW/FLAWDAT0202.aspx?id="
MOJ = "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode="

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
    # 房東租給領租金補貼的人，稅可以少繳多少、資格有效多久：房東肯不肯配合常看這個
    ("laws/GL001011_公益出租人資格認定作業要點.html",
     "公益出租人資格認定作業要點", GLRS + "GL001011", "民國114年09月11日", "current", "rent"),
    # 租約可不可以線上簽
    ("laws/J0080037_電子簽章法.txt", "電子簽章法", MOJ + "J0080037", "民國113年05月15日", "current", "rent"),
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
    # 家裡請外籍看護的資格：請了以後長照額度只剩三成，兩件事常一起問
    ("laws/N0090029_外國人工作資格及審查標準_看護與家庭幫傭.txt",
     "外國人從事就業服務法第四十六條第一項第八款至第十款工作資格及審查標準", MOJ + "N0090029",
     "民國115年04月11日", "current", "ltc"),
    # 低收入戶、中低收入戶怎麼認定：決定長照的部分負擔與租金補貼的加碼
    ("laws/D0050078_社會救助法.txt", "社會救助法", MOJ + "D0050078", "民國104年12月30日", "current", "ltc"),
    # 想當照服員：訓練、認證與登錄，以及證明文件的規費
    ("laws/L0070045_長照人員訓練認證繼續教育及登錄辦法.txt",
     "長期照顧服務人員訓練認證繼續教育及登錄辦法", MOJ + "L0070045", "民國115年03月17日", "current", "ltc"),
    ("laws/L0070050_長照人員認證與機構設立許可收費標準.txt",
     "長期照顧服務人員認證證明文件及長期照顧服務機構設立許可證書費用收費標準", MOJ + "L0070050",
     "民國106年12月25日", "current", "ltc"),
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
    # 失業期間的健保費誰付、眷屬算不算，沒有工作時健保怎麼保
    ("laws/N0050019_失業者及其眷屬健保費補助辦法.txt",
     "失業被保險人及其眷屬全民健康保險保險費補助辦法", MOJ + "N0050019", "民國101年11月12日", "current", "career"),
    ("laws/L0060001_全民健康保險法_第一至四章.txt",
     "全民健康保險法", MOJ + "L0060001", "民國112年06月28日", "current", "career"),
    # 身心障礙者就業：定額進用、職務再設計、庇護工場
    ("laws/D0050046_身心障礙者權益保障法.txt",
     "身心障礙者權益保障法", MOJ + "D0050046", "民國114年08月01日", "current", "career"),
    ("laws/N0080024_身心障礙者職務再設計補助準則.txt",
     "身心障礙者職務再設計實施方式及補助準則", MOJ + "N0080024", "民國105年05月25日", "current", "career"),
    ("laws/N0080025_身心障礙者庇護工場設立管理及補助準則.txt",
     "身心障礙者庇護工場設立管理及補助準則", MOJ + "N0080025", "民國105年03月30日", "current", "career"),
    # 中高齡者、新住民與其他就業弱勢者的就業補助
    ("laws/N0090057_在職中高齡者及高齡者穩定就業辦法.txt",
     "在職中高齡者及高齡者穩定就業辦法", MOJ + "N0090057", "民國112年09月04日", "current", "career"),
    ("laws/FL046924_促進新住民就業補助作業要點.txt",
     "促進新住民就業補助作業要點", MOL + "FL046924", "民國114年08月06日", "current", "career"),
    ("laws/FL044919_職場學習及再適應計畫.txt",
     "職場學習及再適應計畫", MOL + "FL044919", "民國114年07月14日", "current", "career"),
    # 原名《育嬰留職停薪實施辦法》。開放資料與勞動部法令系統擷取時都還是舊名稱與舊條文
    ("laws/FL015153_育兒留職停薪及育兒假實施辦法.txt",
     "育兒留職停薪及育兒假實施辦法", "https://laws.gov.taipei/Law/LawSearch/LawArticleContent/FL015153",
     "民國115年12月23日修正，116年1月1日施行", "current", "career"),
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
    "附表一": jump_to("https://pip.moi.gov.tw/Publicize/Info/B1020?y=115&n=%E7%94%B3%E8%AB%8B%E6%A2%9D%E4%BB%B6",
                  "家庭成員之平均每人每月所得基準"),
    "附表四": jump_to("https://has.nlma.gov.tw/house300e/front/infoExtend", "每月租金補貼金額表"),
    "附表五": jump_to("https://has.nlma.gov.tw/house300e/front/infoExtend", "每月租金補貼金額加碼表"),
}

# 長照附表 chunk 的顯示來源：連結點開要看得到那個數字（law.moj 法規頁只有附件下載連結）。
# 附表二各等級額度在 1966「申請長照服務」頁直接列出；附表四的照顧組合，1966 各服務頁
# 有列出價格的代碼改指該頁（見 _ltc_code_urls）；附表五各服務的部分負擔比率沒有中央
# 網頁逐項列出，和其餘的代碼一樣開到附表 PDF 的那一頁
LTC_TABLES_FILE = "laws/L0070059_長照給付辦法附表.txt"
LTC_1966_FILE = "laws/MOHW_長照服務項目與給付_1966.txt"
LTC_TABLE_URLS = {"附表二": jump_to("https://1966.gov.tw/LTC/cp-6533-70777-207.html", "長照服務給付額度表")}

# 官方網頁上只有附件、沒有這些文字的檔案：連結只能開到掛著附件的那一頁（附件點了會下載）
ATTACHMENT_ONLY_FILES = {
    "laws/MOHW_長照十年計畫3.0_核定本節選.txt",
    "laws/WDA_產業新尖兵計畫問答集.txt",
    "laws/BLI_勞保投保薪資分級表_115.txt",
}

# 需要指定切法的檔案；其餘依內容判斷（見 _detect_layout）
LAYOUTS = {
    "laws/MOHW_長照十年計畫3.0_核定本節選.txt": "outline",
    "laws/WDA_產業新尖兵計畫問答集.txt": "qa",
    "laws/MOHW_長照十年計畫3.0_政策總覽.txt": "window",
    "laws/MOHW_長照服務項目與給付_1966.txt": "section",
    "laws/BLI_失業給付與就保給付_彙整.txt": "section",
    "laws/BLI_勞保投保薪資分級表_115.txt": "section",
}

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


# .txt 語料開頭的說明段（來源、擷取日、用途…）是整理時加的，不是法規原文，
# 不能讓它被當成官方條文引用；網頁彙整檔內的頁面資訊行同理
_HEADER_KEY = re.compile(r"^(來源|擷取日|下載網址|檔案|來源網址|附件取得|法規本文|條文取得)[：:]", re.M)
_PAGE_META = re.compile(r"^[ \t]*(資料來源|建檔日期|更新時間)[：:].*\n?", re.M)


def strip_header(text: str) -> str:
    lines = text.split("\n")
    # 慣例：檔頭最後一行是「擷取日：」；有些檔案檔頭與正文之間沒有空行
    cut = next((i for i, ln in enumerate(lines[:15]) if ln.startswith("擷取日")), None)
    if cut is not None:
        text = "\n".join(lines[cut + 1:])
    else:
        head, sep, rest = text.partition("\n\n")
        if sep and head.count("\n") < 12 and _HEADER_KEY.search(head):
            text = rest
    return _PAGE_META.sub("", text)


@dataclass(frozen=True)
class Piece:
    ref: str
    body: str
    url: str | None = None  # 段落自己的原頁網址（section 切法）；None 用整份文件的網址
    group: int = 0  # 迷你塊只在同一群組（同一大段落／附表／節）內合併
    no: str = ""  # 官方網站寫法的條號或點次（「19-2」）；沒有條號的段落是空字串


MIN_BODY_CHARS = 6  # 比這更短的段落是空標題或殘渣，不成塊

class _Collector:
    """逐行累積段落；flush 時依長度決定是否成塊。"""

    def __init__(self) -> None:
        self.pieces: list[Piece] = []
        self.ref: str | None = None
        self.lines: list[str] = []
        self.url: str | None = None
        self.no = ""
        self.group = 0

    def start(self, ref: str | None, lines: list[str], url: str | None = None,
              new_group: bool = False, no: str = "") -> None:
        self.flush()
        if new_group:
            self.group += 1
        self.ref, self.lines, self.url, self.no = ref, lines, url, no

    def flush(self) -> None:
        body = "\n".join(self.lines).strip()
        if self.ref is not None and len(body) >= MIN_BODY_CHARS:
            self.pieces.append(Piece(self.ref, body, self.url, self.group, self.no))
        self.lines = []


# ---------- article：法律與法規命令 ----------

# 章節標題夾在兩條之間，會被併進前一條的尾巴，切掉
_CHAPTER_LINE = re.compile(r"^[ \t　]*第\s*[一二三四五六七八九十百]+\s*[編章節](?:[ \t　].*)?\n?", re.M)


def _split_articles(text: str) -> list[Piece]:
    marks = list(ARTICLE_HEAD.finditer(text))
    pieces = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = _CHAPTER_LINE.sub("", text[m.start():end]).strip()
        no = f"{cn_int(m['num'])}" + (f"-{m['dash']}" if m["dash"] else "")
        ref = f"第{no}條"
        if m["sub"]:
            ref += f"之{cn_int(m['sub'])}"
            no += f"-{cn_int(m['sub'])}"
        if len(body) >= MIN_BODY_CHARS:
            pieces.append(Piece(ref, body, no=no))
    return pieces


# ---------- point：行政規則 ----------

_POINT_HEAD = re.compile(r"^[ \t　]*([一二三四五六七八九十百]{1,4})、")
_PART_HEAD = re.compile(r"^[ \t　]*[壹貳參肆伍陸柒捌玖拾]+、\s*(\S.*?)\s*$")
_ANNEX_HEAD = re.compile(r"^[ \t　]*(附件[一二三四五六七八九十]+)")


def _split_points(text: str) -> list[Piece]:
    """「一、」為界。《住宅租賃定型化契約應記載及不得記載事項》分「壹、應記載事項」
    與「貳、不得記載事項」兩段、點次各自從一起算，ref 須帶段名才分得開；其後的
    附件一～三自成一塊，附件內的「一、」不再切點（曾被整包黏進「不得記載事項」第十點）。"""
    lines = text.split("\n")
    multi_part = sum(1 for ln in lines if _PART_HEAD.match(ln)) >= 2
    out = _Collector()
    out.start("前言", [])
    part = ""
    pending: list[str] = []  # 大段落標題行，接到該段第一點開頭
    in_annex = False
    for ln in lines:
        if m := _PART_HEAD.match(ln):
            out.start(None, [], new_group=True)
            part = m.group(1) if multi_part else ""
            pending, in_annex = [ln], False
            continue
        if m := _ANNEX_HEAD.match(ln):
            out.start(m.group(1), pending + [ln], new_group=True)
            pending, in_annex = [], True
            continue
        if not in_annex and (m := _POINT_HEAD.match(ln)):
            out.start(f"{part}第{m.group(1)}點", pending + [ln], no=str(cn_int(m.group(1))))
            pending = []
            continue
        if pending or out.ref is None:
            pending.append(ln)
        else:
            out.lines.append(ln)
    if pending:
        out.start(f"{part}前言" if part else "前言", pending)
    out.flush()
    return out.pieces


# 語料檔裡寫「這一段在哪一頁」的行：引用連結點開就是那一頁
_SECTION_SOURCE = re.compile(r"^（來源：(?P<url>https?://[^\s；;）]+)[^）]*）$")


# ---------- table：附表 ----------

_TABLE_HEAD = re.compile(r"^附表[一二三四五六七八九十]+(?:之[一二三四五六七八九十]+)?")
# 附表四／四之一的照顧組合紀錄：「【喘息服務】GA05 機構住宿式喘息服務：…」
_RECORD_HEAD = re.compile(r"^【(?P<cat>[^】]*)】(?:(?P<code>[A-Z]{2}\d{2}[a-z0-9-]*)\s|(?P<rule>通則))")


def _split_tables(text: str) -> list[Piece]:
    """「附表X」為界。「（來源：…#page=N）」行表示從這裡開始的內容在 PDF 的第 N 頁。"""
    out = _Collector()
    table = None
    url: str | None = None
    for ln in text.split("\n"):
        line = ln.strip()
        if m := _TABLE_HEAD.match(line):
            table, url = m.group(0), None
            out.start(table, [ln], new_group=True)
            continue
        if table is None:
            continue  # 第一個附表標題前的文字不收
        if s := _SECTION_SOURCE.match(line):
            url = s["url"]
            if out.ref == table:
                out.url = url
            continue
        if r := _RECORD_HEAD.match(line):
            if out.ref == table and len(out.lines) == 1:
                out.lines = []  # 附表標題後直接接紀錄：標題不自成只有一行的空塊
            out.start(f"{table}·{r['code'] or r['cat'] + '通則'}", [ln], url)
            continue
        out.lines.append(ln)
    out.flush()
    return out.pieces


# ---------- section：網頁彙整檔 ----------

_SECTION_HEAD = re.compile(r"^◎\s*(?P<title>\S.*?)\s*$")


def _split_sections(text: str) -> list[Piece]:
    out = _Collector()
    for ln in text.split("\n"):
        line = ln.strip()
        if m := _SECTION_HEAD.match(line):
            out.start(m["title"], [line], new_group=True)
            continue
        if out.ref is None:
            continue
        if s := _SECTION_SOURCE.match(line):
            out.url = s["url"]  # 該段的原頁：引用連結點開就是這段內容
            continue
        out.lines.append(ln)
    out.flush()
    return out.pieces


# ---------- outline：計畫文件 ----------

_CHAPTER_HEAD = re.compile(r"^第([一二三四五六七八九十]+)章\s*(.*?)\s*$")
_SECTION_NO = re.compile(r"^第([一二三四五六七八九十]+)節\s*(.*?)\s*$")
_ITEM_HEAD = re.compile(r"^([一二三四五六七八九十]+)、\s*(.*?)\s*$")


def _split_outline(text: str) -> list[Piece]:
    """「第X節」為界、節內再依「一、」細分；ref 寫成「第四章第一節 七、喘息服務」。
    章節標題若緊接著項目，標題行接到第一個項目的開頭，不自成只有標題的空塊。"""
    out = _Collector()
    chapter = section = section_ref = ""
    pending: list[str] = []
    for ln in text.split("\n"):
        line = ln.strip()
        if m := _CHAPTER_HEAD.match(line):
            out.start(None, [], new_group=True)
            chapter, section, pending = f"第{m[1]}章", "", [line]
            continue
        if m := _SECTION_NO.match(line):
            out.start(None, [], new_group=True)
            section = f"第{m[1]}節"
            section_ref = f"{chapter}{section} {m[2]}".strip()
            pending.append(line)
            continue
        if section and (m := _ITEM_HEAD.match(line)):
            out.start(f"{chapter}{section} {m[1]}、{m[2]}", pending + [line])
            pending = []
            continue
        if out.ref is None:
            if section and line:
                out.start(section_ref, pending + [ln])  # 節的引言文字
                pending = []
            else:
                pending.append(ln)
            continue
        out.lines.append(ln)
    out.flush()
    return out.pieces


# ---------- qa：問答集 ----------

# 題號獨占一行，或後接問題文字；「1. 本計畫…」這類答案內的條列帶點號，不算題號
_QA_HEAD = re.compile(r"^(\d{1,2})(?:\s+(?=[一-鿿])|\s*$)")


def _split_qa(text: str) -> list[Piece]:
    out = _Collector()
    expected = 1  # 題號必須連號，避免把折行開頭的數字誤當題號
    for ln in text.split("\n"):
        m = _QA_HEAD.match(ln.strip())
        if m and int(m[1]) == expected:
            out.start(f"問答{expected}", [ln])
            expected += 1
            continue
        if out.ref is not None:
            out.lines.append(ln)
    out.flush()
    return out.pieces


# ---------- window：無結構 ----------

def _split_by_window(text: str, size: int = 400) -> list[Piece]:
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
    return [Piece(f"片段{i + 1}", c) for i, c in enumerate(chunks) if len(c) >= 10]


_SPLITTERS = {
    "article": _split_articles,
    "point": _split_points,
    "table": _split_tables,
    "section": _split_sections,
    "outline": _split_outline,
    "qa": _split_qa,
    "window": _split_by_window,
}


def _detect_layout(text: str) -> str:
    if len(ARTICLE_HEAD.findall(text)) >= 2:
        return "article"
    lines = text.split("\n")
    if sum(1 for ln in lines if _TABLE_HEAD.match(ln.strip())) >= 2:
        return "table"
    if sum(1 for ln in lines if _SECTION_HEAD.match(ln.strip())) >= 2:
        return "section"
    if sum(1 for ln in lines if _POINT_HEAD.match(ln)) >= 5:
        return "point"
    return "window"


# chunk 長度上限：超過會讓 llama.cpp rerank 回 500。超過者以滑窗細分為「原ref·n」子塊
MAX_CHUNK_CHARS = 1200
# 迷你塊下限：十幾字的列點碎片（「一、申請書。」）單獨成塊對檢索是雜訊，且會把清單
# 拆散得誰也撈不全，故併回同群組（同一大段落／同一節）的前一塊
MIN_CHUNK_CHARS = 60

_POINT_REF = re.compile(r"^(?P<prefix>.*?第)(?P<first>[一二三四五六七八九十百]+)點(?:至第[一二三四五六七八九十百]+點)?$")


def _range_ref(prev: str, cur: str) -> str:
    """併塊後的 ref 寫成範圍：「不得記載事項第一點」＋「…第二點」→「不得記載事項第一點至第二點」。"""
    a, b = _POINT_REF.match(prev), _POINT_REF.match(cur)
    if a and b and a["prefix"] == b["prefix"]:
        return f"{a['prefix']}{a['first']}點至第{b['first']}點"
    return prev


_MERGE_LAYOUTS = {"point", "outline"}  # 其餘切法的每塊都是獨立引用單位，再短也不併


def _merge_tiny(pieces: list[Piece]) -> list[Piece]:
    merged: list[Piece] = []
    for p in pieces:
        prev = merged[-1] if merged else None
        if prev and len(p.body) < MIN_CHUNK_CHARS and p.group == prev.group:
            # 前言通常只有法規名稱：短的第一點併進來時，改用第一點的 ref。
            # 併成範圍時不留點次：單一點的網頁看不到後面幾點，要開整部法規的頁面
            preface = prev.ref == "前言"
            merged[-1] = replace(
                prev, ref=p.ref if preface else _range_ref(prev.ref, p.ref),
                body=prev.body + "\n" + p.body, no=p.no if preface else "",
            )
        else:
            merged.append(p)
    return merged


def split_chunks(text: str, layout: str | None = None) -> tuple[str, list[Piece]]:
    """切塊並回報採用的切法：(切法名稱, [Piece, ...])。"""
    layout = layout or _detect_layout(text)
    raw = _SPLITTERS[layout](text)
    pieces = _merge_tiny(raw) if layout in _MERGE_LAYOUTS else raw
    if len(pieces) < len(raw):
        logger.debug("迷你塊合併：%d 塊（<%d字的碎片）併回前塊", len(raw) - len(pieces), MIN_CHUNK_CHARS)
    capped: list[Piece] = []
    for p in pieces:
        if len(p.body) <= MAX_CHUNK_CHARS:
            capped.append(p)
            continue
        subs = _split_by_window(p.body, size=800)
        logger.debug("超長塊細分：《%s》%d 字（>%d）→ %d 個「%s·n」子塊",
                     p.ref, len(p.body), MAX_CHUNK_CHARS, len(subs), p.ref)
        capped.extend(replace(p, ref=f"{p.ref}·{i + 1}", body=s.body) for i, s in enumerate(subs))
    return layout, capped


def source_text(rel: str) -> str:
    """讀一份語料並清成可切塊的純文字（去網頁殼、去整理說明）。"""
    path = REFERENCE_DIR / rel
    raw = path.read_text(encoding="utf-8", errors="ignore")
    return clean_html(raw) if path.suffix == ".html" else strip_header(raw)


_CARE_CODE = re.compile(r"\b([A-Z]{2}\d{2}[a-z]?)\b")


_PRICE = re.compile(r"[\d,]+\s*元")


@lru_cache(maxsize=1)
def _ltc_code_urls() -> dict[str, str]:
    """1966 專區服務頁上連同價格列出的照顧組合代碼 → 該頁網址。

    只收有價格表的頁（金額數至少是代碼數的一半）：輔具頁只列代碼與品項、沒有價格，
    連過去也查不到數字（2026-09-26 查證 EC11、EH01）。喘息頁的表格是轉置的（先列
    全部代碼、再列名稱與價格），所以以整頁判斷，不逐筆找。"""
    mapping: dict[str, str] = {}
    for piece in _split_sections(source_text(LTC_1966_FILE)):
        codes = _CARE_CODE.findall(piece.body)
        if piece.url and codes and len(_PRICE.findall(piece.body)) * 2 >= len(codes):
            for code in codes:
                mapping.setdefault(code, piece.url)
    return mapping


def _source_url(rel: str, piece: Piece, default: str, document: str) -> str:
    """打開就看得到這一段的官方網址：附表指到列出那個數字的網頁或 PDF 的那一頁，條文指到那一條。"""
    if rel == RENT_TABLES_FILE:
        return next((u for k, u in RENT_TABLE_URLS.items() if piece.ref.startswith(k)), default)
    if rel == LTC_TABLES_FILE:
        code = piece.ref.partition("·")[2]
        if page := _ltc_code_urls().get(code):
            return jump_to(page, code)
        return LTC_TABLE_URLS.get(piece.ref) or piece.url or default
    if rel in ATTACHMENT_ONLY_FILES or piece.ref == "前言":
        return default
    return open_at(piece.url or default, piece.no, piece.body, document)


def build_chunks(topic: str | None = None) -> list[Chunk]:
    """組裝語料 chunks；topic 指定時只回傳該主題（None＝全部，RAG 索引用）。"""
    chunks: list[Chunk] = []
    cid = 0
    for rel, name, url, revised, status, entry_topic in CORPUS:
        if topic is not None and entry_topic != topic:
            continue
        document = source_text(rel)
        layout, pieces = split_chunks(document, LAYOUTS.get(rel))
        if not pieces:
            logger.warning("切塊 %s：切出 0 塊，來源可能是空檔或格式異常", rel)
            continue
        lens = [len(p.body) for p in pieces]
        logger.info("切塊 %s：主題=%s 切法=%s → %d 塊（長度 min/avg/max = %d/%d/%d 字）",
                    Path(rel).name, entry_topic, layout,
                    len(pieces), min(lens), sum(lens) // len(lens), max(lens))
        for p in pieces:
            src = _source_url(rel, p, url, document)
            logger.debug("  chunk[%d]《%s·%s》%d 字｜%s…",
                         cid, name, p.ref, len(p.body), p.body[:40].replace("\n", "␤"))
            chunks.append(Chunk(
                id=str(cid), law_name=name, ref=p.ref, text=p.body,
                source_url=src, revised=revised, status=status, topic=entry_topic,
                segments=split_segments(p.body),
            ))
            cid += 1
    logger.info("切塊完成：共 %d 塊（topic=%s）", len(chunks), topic or "全部")
    return chunks
