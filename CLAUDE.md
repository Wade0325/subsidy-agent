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
  - `app/main.py`：API（`/api/health`、`/api/meta`、`/api/estimate`、`/api/scan`、`/api/chat`）
  - `app/calc/`：租補規則引擎（`engine.py`、`loader.py`、`cite.py`、`rules/*.yaml`）
  - `app/calc/schemes/`：補助健檢方案層（`/api/scan` 用）——`base.py`（Scheme 介面、缺欄收集、`Citer` 逐字引句記錄器）、`rent.py`（包住原引擎的轉接層，engine/cite 不動）、`pioneer.py`（產業新尖兵＋學習獎勵金）、`unemployment.py`（失業給付）、`ltc.py`（長照給付＋住宿機構補助）、`rules/*.yaml`（每方案版本化規則表，數字帶 source_url，與 `reference/laws/` 原文由 conformance 測試對帳）。三態輸出：eligible／missing_info（缺哪些欄位）／ineligible
  - `app/chat/`：法規問答管線——語料切塊與主題分包（`parse.py`，依文件版面選切法：法條／行政規則的點／附表逐列／網頁彙整「◎」分段／計畫章節／問答；主題 rent／ltc／career）、句段切分（`segments.py`，引用的最小粒度）、引用標記對應（`citations.py`：模型寫 [來源.句段]，系統依編號取原文、重編號）、生成後引用核對（`cite_check.py`：數字＋IDF 加權雙字比對，標錯改指、無依據撤掉；`RENT_CITE_CHECK=0` 關閉）、全語料直塞模式（`fullcontext.py`）、RAG 檢索（`embed.py` 查詢加 Qwen3 任務指令、`lexical.py` 中文 BM25 稀疏向量、`rerank.py`、`store.py` 向量＋BM25 以 RRF 混合檢索、`retrieve.py`）、Agentic RAG（`agentic.py` tool-calling 迴圈＋`tools.py` 工具層：search_law／規則表查詢／get_meta；刻意不含試算工具，金額一律走問卷流程）、生成端數字出處核對（`verify.py`）、前置理解（`understand.py`）、LLM 生成（`generate.py`）、共用 HTTP JSON 層（`http.py`）與提示注入防護（`guard.py`）；嵌入/重排以環境變數 `RENT_EMBED_URL`／`RENT_RERANK_URL` 切換遠端 llama.cpp，未設定則用內建 mock；`RENT_CHAT_MODE=fullcontext|rag` 切換問答模式
  - `app/schemas/`：Pydantic 資料結構（`calc_io.py` 試算、`chat_io.py` 問答、`rules.py` 租補規則表、`profile.py` 健檢個人資料（全選填）、`scan_io.py` 掃描三態結果、`scheme_rules.py` 各方案規則表）
  - `ingest/`：`crawl.py`（抓法規到 reference）、`build_index.py`（切塊+嵌入+BM25 稀疏向量+建 Qdrant 向量庫；預設沿用既有索引中本文未變段落的向量、只嵌入新增或改過的段落，換嵌入模型時加 `--full` 整包重算）
  - `eval/`：黃金集評測（`run_eval.py`＋`golden.yaml`）：檢索、agent 行為、防護、引用準確度（citation：句子涵蓋率／標記精準率／依據標到率，LLM 判讀；`--compare-check` 同一份答案比較核對前後）
  - `tests/`：pytest 規則對帳與檢索測試
- `frontend/`：Vite + TypeScript + Tailwind 雙分頁前端（`#nav` 切換，進站預設補助健檢頁）
  - `src/api.ts`：前後端通訊層
  - `src/main.ts`：問答頁（問卷流程與畫面）、分頁切換與 boot
  - `src/ui.ts`：跨頁共用 UI 原子與引用渲染（自 main.ts 抽出、去全域狀態）
  - `src/profile.ts`：健檢個人資料欄位定義＋localStorage 存取
  - `src/scan.ts`：健檢頁表單（就地更新、不整頁重繪）＋三級卡片儀表板
  - `e2e/`：Playwright 端到端測試（`smoke.spec.ts` 問答頁、`scan.spec.ts` 健檢頁）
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
