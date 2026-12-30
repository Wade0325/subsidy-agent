"""依來源清單下載租屋相關法規（內政部 glrs 可爬），存入 reference/laws/，
並擷取法規名稱與修正日期供版本核對。

民法（法務部主管）之全國法規資料庫 robots 禁爬，須改用官方開放資料，另行處理。
"""

from __future__ import annotations

import re
import urllib.request
from pathlib import Path

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "reference"
LAWS_DIR = REFERENCE_DIR / "laws"

# (法規名稱, glrs LawContent id)
GLRS_LAWS: list[tuple[str, str]] = [
    # 三百億元中央擴大租金補貼專案計畫作業規定（GL001395）改收公報：網頁第九點的附表編號
    # 沒有跟著 115 年 10 月的修正改（2026-12-30 比對），見 parse.py
    ("住宅法", "GL000315"),
    ("住宅法施行細則", "GL000438"),
    ("租賃住宅市場發展及管理條例", "GL001049"),
    ("租賃住宅市場發展及管理條例施行細則", "GL001084"),
    ("住宅租賃定型化契約應記載及不得記載事項", "GL000907"),
    # 住宅補貼作業規定（FL042799）已排除語料——舊制一般住宅補貼，見 parse.py
    ("土地法", "FL003034"),
]

BASE = "https://glrs.moi.gov.tw/LawContent.aspx?id="
HEADERS = {"User-Agent": "Mozilla/5.0 (rent-subsidy-helper; research)"}


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=40) as resp:  # noqa: S310
        return resp.read().decode("utf-8", errors="ignore")


def extract_meta(html: str) -> dict[str, str]:
    def find(pattern: str) -> str:
        m = re.search(pattern, html)
        return m.group(1).strip() if m else ""

    title = find(r"<title>([^<]+)</title>")
    name = find(r"法規名稱[：:]\s*</?[^>]*>?\s*([^<\n]+)")
    published = find(r"公發布日[：:]\s*</?[^>]*>?\s*([^<\n]+)")
    revised = find(r"修正日期[：:]\s*</?[^>]*>?\s*([^<\n]+)")
    return {"title": title, "name": name, "published": published, "revised": revised}


def main() -> None:
    LAWS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"{'法規':30} {'公發布日':16} {'修正日期':16} 檔案")
    print("-" * 90)
    for name, law_id in GLRS_LAWS:
        html = fetch(BASE + law_id)
        out = LAWS_DIR / f"{law_id}_{name}.html"
        out.write_text(html, encoding="utf-8")
        meta = extract_meta(html)
        print(
            f"{name[:28]:30} {meta['published'][:14]:16} "
            f"{meta['revised'][:14] or '—':16} {out.name} ({len(html):,}B)"
        )


if __name__ == "__main__":
    main()
