# 補貼查詢助手（補助健檢 + 政府補助試算 + AI 法規問答）

非官方的政府補助查詢助手，雙分頁介面：

- **補助健檢**：填一次個人資料（僅存瀏覽器 localStorage、不上傳），一鍵掃描五個補助方案——租金補貼、產業新尖兵、學習獎勵金、失業給付、長照給付。結果分三級卡片：✅ 符合（金額＋計算依據＋法規原文引用）／⚠️ 缺資料（點缺項跳回表單補填）／❌ 不符合（附原因與依據）。全部走**確定性規則表**（每個數字與 `reference/laws/` 原文對帳、附逐字引句），不經 LLM。
- **問答與試算**：對話式租補精算問卷＋三主題法規問答（rent／ltc／career），fullcontext 直塞或 RAG 檢索，回答附原文引用。

## 專案結構

```
backend/        FastAPI + 規則引擎 + 方案掃描 + 法規問答
  app/calc/rules/     租補版本化規則資料（依 115 年官方附表一/四/五）
  app/calc/schemes/   補助健檢方案層（/api/scan）：rent 轉接層、產業新尖兵＋
                      學習獎勵金、失業給付、長照給付；rules/*.yaml 每個數字
                      帶來源、Citer 逐字引句
  app/chat/           問答管線：前置理解、fullcontext 主題分包、RAG 檢索
                      （嵌入＋中文 BM25 混合檢索、重排、向量庫）、句段引用
                      （模型寫 [來源.句段]，系統取原文）與生成後引用核對、
                      提示注入防護
  ingest/             語料爬取與向量索引重建
  eval/               黃金集評測：檢索、agent 行為、防護、引用準確度
  tests/              規則引擎/方案對帳與問答管線測試
frontend/       Vite + TS + Tailwind 雙分頁前端（補助健檢＋問卷/問答）
reference/      官方政策文件與法規語料 + sources.yaml（來源、版本與授權清冊）
```

## 本機啟動

需先啟用 Python 虛擬環境：`source .venv/bin/activate`

**後端**（port 8000）：
```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

**前端**（port 5174，已設定 /api 轉發到後端）：
```bash
cd frontend
npm install        # 首次
npm run dev
```
打開 http://127.0.0.1:5174

## 測試

```bash
cd backend && python -m pytest -q      # 後端測試（規則對帳＋問答管線）
cd frontend && npm run test:e2e        # Playwright 端到端測試（自動起前後端）
```
> Playwright 首次需安裝瀏覽器與系統依賴：`npx playwright install --with-deps chromium`。

**評測**（需 LLM API 與嵌入／重排服務，不在 pytest 內）：
```bash
cd backend
python -m eval.run_eval --kind retrieval                                   # 檢索命中
python -m eval.run_eval --kind citation --chat-mode fullcontext            # 引用準確度
python -m eval.run_eval --kind citation --chat-mode rag --compare-check    # 同一份答案比較核對前後
```
引用評測以 LLM 判讀：句子涵蓋率（一句話的標記合起來是否支持它）、標記精準率（每個
標記各自是否支持）、依據標到率（標準依據是否被黃色標記涵蓋）。

## 疑難排解：打開網頁是白畫面？

前端需要**後端一起啟動**才能取得縣市資料。若只開前端而後端沒跑，畫面會顯示「無法連線到試算服務（後端未啟動）」並提供重試，不會是白畫面（已加全域錯誤邊界）。請確認：
1. 後端 `uvicorn app.main:app --port 8000` 有在跑（`curl localhost:8000/api/health` 應回 `{"ok":true}`）。
2. 前端用 `npm run dev` 開啟 http://127.0.0.1:5174 （非直接以檔案開啟 index.html）。
3. 打開瀏覽器 Console 可看到 `[api →]/[api ←]` 通訊 log 與 `[flow]` 流程 log 協助除錯。

## 現況

- ✅ 補助健檢：個人資料表單（localStorage）＋ `/api/scan` 一鍵掃描五方案，三級卡片
  （符合/缺資料/不符合）；長照、職涯皆建確定性規則表（yaml 數字與原文 conformance 對帳、
  引句逐字驗證），缺資料卡點缺項可跳回表單補填、卡片「問細節」帶主題跳問答頁
- ✅ 規則引擎：全國 22 縣市（含新北/臺中/臺南/高雄行政區細分）、附表五加碼（單身青年、依日期之新婚/育兒、弱勢、擇高）
- ✅ 精算前端：對話式引導，含行政區與婚姻/生育日期等精算題目，結果附計算式與官方來源
- ✅ 法規問答：三主題語料分包（rent／ltc／career，各自獨立 context cache）；
  每段條文切成句段（一句、一款或表格一列），模型以 [來源.句段] 標註依據、系統依編號
  取回原文逐句標亮，生成後再核對（標錯句段改指、無依據撤掉）；RAG 以向量＋中文 BM25
  混合檢索；輸入先過前置理解（意圖判斷＋問卷欄位擷取）與提示注入防護
- ✅ 語料：官方來源逐字轉錄（來源、版本、授權見 reference/sources.yaml）——
  租補 300 億作業規定與附表、長照 3.0 核定本與給付辦法（含本文第 7/14 條節選；附表依
  PDF 表格格線逐列轉寫）、產業新尖兵計畫與就業保險法規
- ⏳ 待辦：附表二租金上限、就業促進津貼方案（FL022803）、健檢表單與問卷欄位單向同步、部署（Cloudflare Pages + 小型 VM）

> 本工具為非官方查詢，僅供參考；實際核定以各主管機關審查結果為準。

## 對外開放（分享給外部使用者）

前端建置後由後端同一個 port 服務（同源 `/api`，免反向代理），再以 Cloudflare Tunnel 取得公開 HTTPS 網址：

```bash
# 1) 建置前端（改前端後要重跑）
cd frontend && npm run build

# 2) 正式模式啟動後端（不加 --reload）
cd ../backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 \
    --proxy-headers --forwarded-allow-ips='*'

# 3) 開對外通道（免帳號，網址每次重啟會變）
cloudflared tunnel --url http://127.0.0.1:8000
# → https://xxx-xxx-xxx.trycloudflare.com
```

- 問答限流：每 IP 每 5 分鐘 10 則（`RENT_RATE_LIMIT` / `RENT_RATE_WINDOW` 可調），超量回罐頭訊息，避免外部流量燒 LLM 費用。
- RAG 模式需家中 GPU box 的嵌入／重排服務可連通；GPU box 離線時可改 `RENT_CHAT_MODE=fullcontext`（只靠 LLM API）。
- 需要固定網址時，改用具帳號的 Cloudflare Named Tunnel 或 Tailscale Funnel。
