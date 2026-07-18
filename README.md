# 補貼查詢助手（政府補助試算 + AI 法規問答）

非官方的政府補助查詢助手，目前涵蓋三個主題：**300 億元中央擴大租金補貼**（試算＋問答）、**長照十年計畫 3.0**（問答）、**職涯補助**（產業新尖兵計畫＋失業給付，問答）。租補試算走**確定性規則引擎**（精算、可對帳、附官方出處）；法規問答以官方語料為唯一知識來源（fullcontext 直塞或 RAG 檢索，回答附原文引用）。

## 專案結構

```
backend/        FastAPI + 規則引擎 + 法規問答
  app/calc/rules/     版本化規則資料（依 115 年官方附表一/四/五）
  app/chat/           問答管線：理解 pass、fullcontext 主題分包、RAG 檢索
                      （嵌入/重排/向量庫）、提示注入防護
  ingest/             語料爬取與向量索引重建
  tests/              規則引擎對帳與問答管線測試
frontend/       Vite + TS + Tailwind 對話式前端（主題選單＋租補問卷＋問答）
reference/      官方政策文件與法規語料 + sources.yaml（來源、版本與授權清冊）
```

## 本機啟動

需先啟用 Python 虛擬環境：`source .venv/bin/activate`

**後端**（port 8000）：
```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

**前端**（port 5173，已設定 /api 轉發到後端）：
```bash
cd frontend
npm install        # 首次
npm run dev
```
打開 http://127.0.0.1:5173

## 測試

```bash
cd backend && python -m pytest -q      # 後端測試（規則對帳＋問答管線）
cd frontend && npm run test:e2e        # Playwright 端到端測試（自動起前後端）
```
> Playwright 首次需安裝瀏覽器與系統依賴：`npx playwright install --with-deps chromium`。

## 疑難排解：打開網頁是白畫面？

前端需要**後端一起啟動**才能取得縣市資料。若只開前端而後端沒跑，畫面會顯示「無法連線到試算服務（後端未啟動）」並提供重試，不會是白畫面（已加全域錯誤邊界）。請確認：
1. 後端 `uvicorn app.main:app --port 8000` 有在跑（`curl localhost:8000/api/health` 應回 `{"ok":true}`）。
2. 前端用 `npm run dev` 開啟 http://127.0.0.1:5173 （非直接以檔案開啟 index.html）。
3. 打開瀏覽器 Console 可看到 `[api →]/[api ←]` 通訊 log 與 `[flow]` 流程 log 協助除錯。

## 現況

- ✅ 規則引擎：全國 22 縣市（含新北/臺中/臺南/高雄行政區細分）、附表五加碼（單身青年、依日期之新婚/育兒、弱勢、擇高）
- ✅ 精算前端：對話式引導，含行政區與婚姻/生育日期等精算題目，結果附計算式與官方來源
- ✅ 法規問答：三主題語料分包（rent／ltc／career，各自獨立 context cache）、
  回答附 [n] 引用與左欄原文定位；輸入先過理解 pass（意圖判斷＋問卷欄位擷取）與提示注入防護
- ✅ 語料：官方來源逐字轉錄（來源、版本、授權見 reference/sources.yaml）——
  租補 300 億作業規定與附表、長照 3.0 核定本與給付辦法、產業新尖兵計畫與就業保險法規
- ⏳ 待辦：附表二租金上限、長照/職涯主題的試算功能、部署（Cloudflare Pages + 小型 VM）

> 本工具為非官方查詢，僅供參考；實際核定以各主管機關審查結果為準。
