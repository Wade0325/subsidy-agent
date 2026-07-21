# 專案指示（CLAUDE.md）

## 回覆語言
- **一律使用繁體中文回覆。** 所有說明、註解與對話都必須是繁體中文（程式碼、指令、識別名稱等技術內容維持原文）。

## 準確性要求
- 回覆時**若有任何不確定的地方，必須先上網查詢正確資料再回答**，不可憑印象或臆測作答。
- 查詢後請於回覆中註明依據的來源，讓資訊可被查證。
- 若查詢後仍無法確定，請明確說明「無法確認」，不要編造答案。

## 環境
- 本專案使用 `.venv` 作為 Python 虛擬環境，執行 Python 相關指令前請先啟用：`source .venv/bin/activate`。

## 專案結構與技術版本（現況）

### 目錄
- `backend/`：FastAPI 後端與確定性試算引擎
  - `app/main.py`：API（`/api/health`、`/api/meta`、`/api/estimate`、`/api/chat`）
  - `app/calc/`：規則引擎（`engine.py`、`loader.py`、`cite.py`、`rules/*.yaml`）
  - `app/chat/`：法規問答管線——語料切塊與主題分包（`parse.py`，主題 rent／ltc／career）、全語料直塞模式（`fullcontext.py`）、RAG 檢索（`embed.py`、`rerank.py`、`store.py`、`retrieve.py`）、Agentic RAG（`agentic.py` tool-calling 研究迴圈＋`tools.py` 工具層：search_law／規則座標查詢／get_meta；刻意不含試算工具，金額一律走問卷流程）、生成端數字接地強制（`verify.py`）、前置理解 pass（`understand.py`）、LLM 生成（`generate.py`）、共用 HTTP JSON 層（`http.py`）與提示注入防護（`guard.py`）；嵌入/重排以環境變數 `RENT_EMBED_URL`／`RENT_RERANK_URL` 切換遠端 llama.cpp，未設定則用內建 mock；`RENT_CHAT_MODE=fullcontext|rag` 切換問答模式
  - `app/schemas/`：Pydantic 資料結構（`calc_io.py` 試算、`chat_io.py` 問答、`rules.py` 規則表）
  - `ingest/`：`crawl.py`（抓法規到 reference）、`build_index.py`（切塊+嵌入+建 Qdrant 向量庫）
  - `tests/`：pytest 規則對帳與檢索測試
- `frontend/`：Vite + TypeScript + Tailwind 對話式試算前端
  - `src/api.ts`：前後端通訊層
  - `src/main.ts`：問卷流程與畫面
  - `e2e/`：Playwright 端到端測試
- `reference/`：官方政策文件與 `sources.yaml`

### 後端（Python 3.12.13）
- FastAPI 0.139.0
- Uvicorn 0.51.0
- Pydantic 2.13.4
- PyYAML 6.0.3
- pypdf 6.14.2
- qdrant-client 1.18.0
- pytest 9.1.1

### 前端（Node 24.18.0 / npm 11.16.0）
- Vite 6.4.3
- TypeScript 5.9.3
- Tailwind CSS 4.3.2（@tailwindcss/vite 4.3.2）
- @playwright/test 1.61.1

### 啟動與埠
- 後端：`uvicorn app.main:app --port 8000`
- 前端：`npm run dev`，http://127.0.0.1:5174 ，`/api` 轉發至 8000
- 測試：後端 `pytest`；前端 `npm run test:e2e`
