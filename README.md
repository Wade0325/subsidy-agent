# 租補查詢助手（租金補貼查詢 + AI 問答）

非官方之「300 億元中央擴大租金補貼」查詢助手。試算走**確定性規則引擎**（精算、可對帳、附官方出處）；問答之後走 RAG。

## 專案結構

```
backend/        FastAPI + 規則引擎（app/calc）
  app/calc/rules/     版本化規則資料（依 115 年官方附表一/四/五）
  tests/              規則引擎對帳測試
frontend/       Vite + TS + Tailwind 對話式精算前端
reference/      官方政策文件 + sources.yaml（爬蟲來源與授權）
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
cd backend && python -m pytest -q      # 規則引擎對帳測試（後端）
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
- ⏳ 待辦：附表二租金上限、RAG 問答（語料來源見 reference/sources.yaml）、部署（Cloudflare Pages + 小型 VM）

> 本工具為非官方試算，僅供參考；實際核定以各直轄市、縣（市）政府審查結果為準。
