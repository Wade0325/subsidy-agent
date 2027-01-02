<div align="center">
  <h1>🩺 補貼查詢助手</h1>
  <p><strong>補助健檢、租金補貼試算、法規問答</strong></p>
  <p>填一次資料，看自己符合哪些政府補助、能領多少；也可以直接打字問規定。每個金額都附計算步驟，每句回答都點得回官方原文。在自己的電腦上執行，用瀏覽器操作。</p>
  <p><sub>非官方工具，結果僅供參考，實際資格與金額以主管機關的核定為準。</sub></p>

  ![Python 3.12–3.14](https://img.shields.io/badge/Python-3.12--3.14-3776AB)
  ![License](https://img.shields.io/badge/License-Apache_2.0-blue)
</div>

---

## 📖 目錄

- [✨ 功能特色](#-功能特色)
- [💻 系統需求](#-系統需求)
- [🚀 安裝](#-安裝)
- [📘 使用教學](#-使用教學)
- [🔒 資料與隱私](#-資料與隱私)
- [🐛 回報問題](#-回報問題)
- [🚧 已知限制](#-已知限制)
- [🔧 開發者指南](#-開發者指南)
- [📝 授權](#-授權)

---

## ✨ 功能特色

- **🩺 補助健檢**：填一次個人資料，一次看完五項補助。結果分成符合（附金額與計算步驟）、缺資料（點一下就跳到要補的欄位）、不符合（附原因）三種。
- **🧮 租金補貼試算**：一題一題回答，算出每月大約能領多少，並列出門檻、級距、基礎金額與加碼怎麼來的。涵蓋全國 22 個縣市，金額因行政區而不同的縣市會再問行政區。
- **💬 法規問答**：直接打字問租屋、長照與職涯補助的規定。回答裡的引用標記點下去就看得到那一句原文，並連到官方網頁。
- **🔢 金額不交給 AI**：資格與金額由固定的規則表算出，同樣的資料每次結果都一樣；規則表的數字由測試和官方原文比對。AI 只用來說明規定，寫出沒有出處的金額或替你判定資格的句子會被擋下（[ADR 0001](docs/adr/0001-amounts-come-from-the-rule-engine.md)）。
- **🔑 不用金鑰也能用**：健檢與試算不需要網路或 AI。問答沒有金鑰時會列出相關的法規原文，填了金鑰才由 AI 寫成白話回答。

目前涵蓋的補助：

| 補助 | 健檢會算出什麼 | 主管機關的文件 |
|------|------|------|
| 300 億元中央擴大租金補貼 | 資格、級距、每月最高補貼 | 三百億元中央擴大租金補貼專案計畫作業規定 |
| 產業新尖兵計畫 | 資格、訓練費補助與自付額 | 產業新尖兵計畫 |
| 學習獎勵金 | 每月金額與總額上限 | 失業青年職前訓練獎勵要點 |
| 失業給付 | 每月金額、最長可領幾個月 | 就業保險法 |
| 長照給付（長照十年計畫 3.0） | 各項服務的額度與自付比率、住宿式機構補助 | 長期照顧服務申請及給付辦法 |

---

## 💻 系統需求

| 項目 | 需求 |
|------|------|
| 作業系統 | Windows、macOS 或 Linux，64 位元 |
| Python | Python 3.12 到 3.14，[建議 3.14](https://www.python.org/downloads/latest/python3.14/)。更新的 Python 還不能用，有些依賴還沒有現成的安裝檔 |
| 磁碟空間 | 約 150 MB，都在解壓縮的資料夾裡 |
| 網路 | 第一次啟動時需要；問答用 AI 回答時也需要 |
| API 金鑰 | 不需要。要讓 AI 寫白話回答時，自備[阿里雲百煉（DashScope）](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope)的金鑰，費用由供應商收取 |

不需要顯示卡。

---

## 🚀 安裝

1. 安裝 Python（版本見[系統需求](#-系統需求)）。
2. 到 [**Releases**](https://github.com/Wade0325/subsidy-agent/releases) 下載標 **Latest** 的正式版裡的 `subsidy-agent-v<版本號>.zip`，三種作業系統都用同一個檔案。標 **Pre-release** 的是還在測試中的版本（標題寫「測試中」），想幫忙測試再下載；還沒有正式版時，下載最新的 Pre-release。標題寫「未通過，請勿使用」的不要下載。Releases 頁還是空的時候，可以照[開發者指南](#-開發者指南)從原始碼執行。
3. 解壓縮到任意位置，然後啟動：
   - **Windows**：雙擊 `start.bat`。
   - **macOS、Linux**：在那個資料夾開啟終端機，執行 `python3 start.py`。
4. 第一次啟動會安裝執行環境並建立法規索引，通常一兩分鐘，之後幾秒就好。就緒後自動開啟瀏覽器；沒有開啟時，自己開視窗裡顯示的網址。
5. 關閉視窗（或按 Ctrl+C）就會停止。

8000 埠被占用時，在後面加上別的埠號，例如 `start.bat 8001`。更新時下載新的版本、解壓縮到新的資料夾，再把設定過的 `backend/.env` 複製過去。要移除時刪掉整個資料夾。

### 讓 AI 寫白話回答（選用）

1. 在解壓縮的資料夾裡，把 `backend/.env.example` 複製成 `backend/.env`。
2. 用文字編輯器打開它，在 `DASHSCOPE_API_KEY=` 後面貼上金鑰，重新啟動。

端點與模型也在這個檔案裡改，每一項都有說明。打字問的內容會送到這個供應商，見[資料與隱私](#-資料與隱私)。

---

## 📘 使用教學

### 補助健檢

1. 進站就是「補助健檢」頁。左邊填個人資料，會多少填多少，填了就存在瀏覽器裡，下次打開還在。
2. 按「掃描可申請的補助」，右邊列出每一項補助的結果。
3. 缺資料的卡片列出還差哪幾項，點一下就跳到那個欄位；補好之後再掃描一次。
4. 展開判定依據可以看計算步驟與法規原文。想知道更多，按「問細節」會帶著主題跳到問答頁。

### 試算租金補貼

1. 到「問答與試算」頁，選「300億租金補貼」。
2. 照順序回答：可以按按鈕，也可以直接打字。右邊的「已了解的資訊」會列出答過的內容，隨時可以改。
3. 不想寫出確切的所得時，回答有沒有超過畫面上算好的門檻就可以。
4. 答完就會看到估算的金額與計算步驟，點「來源」看是哪一條規定。

### 問規定

- 在任何一題都可以直接打字問，例如「押金最多可以收幾個月？」；問完會回到原本的題目，進度不會不見。
- 先用「切換主題」選租屋、長照或職涯補助，再問那個主題的問題，會找得比較準。
- 「我能領多少」這類要看個人條件的問題，問答不會推估，請用健檢或試算。

有截圖的操作說明見[使用導覽](docs/使用者操作導覽2.md)（2026 年 7 月寫的，那時還沒有補助健檢頁）。

---

## 🔒 資料與隱私

這個工具不收集任何遙測，也不自動回報錯誤；沒有帳號，也沒有資料庫。「後端」是你自己啟動的那個程式，和瀏覽器在同一台電腦上，所以除了下面寫的例外，填的內容都不會離開你的電腦。

- **補助健檢填的資料**：
  - 存在瀏覽器裡（localStorage，沒有加密），用同一個瀏覽器的人看得到。
  - 按「掃描」時送到後端計算，算完就丟，不保存。
- **問卷的回答**：只留在開著的網頁裡，重新整理就沒了。試算時送到後端計算，算完就丟，不保存。
- **打字問的內容**：
  - 直接回答目前題目的簡短文字（例如「28」「台北」）在瀏覽器裡就處理掉了，其他的會送到後端。
  - **填了 AI 的金鑰時，這些內容會送到你設定的供應商**，預設是阿里雲百煉的國際站。不要在問題裡寫姓名、身分證字號或住址。供應商怎麼處理收到的內容，以它的條款為準。
  - 健檢與問卷填的資料不會跟著問題一起送出去。
  - 自己設定了嵌入或重排服務時，問題也會送到那些服務。
- **執行紀錄**：只印在啟動時的那個視窗，不寫成檔案。裡面有填了哪些欄位、處理到哪一步與錯誤的種類，沒有你填的內容、提問與 AI 的回答（自己設了開發用的 `RENT_LOG_LEVEL=DEBUG` 才會印出後兩者）。資料夾路徑可能有你電腦的使用者名稱，回報問題要貼上之前先換掉。
- **畫面上寫的「不會上傳」**：指的是不會送到你的電腦以外、也不會保存。如果你用的是別人架設的網站，按「掃描」、試算或提問時，內容會送到那個人的伺服器。
- **清掉資料**：在瀏覽器的設定裡清除這個網站的資料，再刪掉解壓縮的資料夾。

---

## 🐛 回報問題

這個工具不會自動回報錯誤，問題與建議都請到 GitHub [開一個 Issue](https://github.com/Wade0325/subsidy-agent/issues/new/choose)（要先登入 GitHub 帳號），選一個範本：

- **Bug 回報**：啟動失敗、錯誤訊息、按了沒反應、畫面不正常。
- **金額或答案不對**：試算金額、健檢結果、問答的答案或引用的原文不對，或規定已經改版。
- **功能建議**：想要新功能，或想加入別的補助。

Issue 是公開的，任何人都看得到：

- 不要貼個人資料：姓名、住址、所得、身心障礙或失能等級，和看得到這些內容的截圖。條件請改成假的數字，只要結果還是一樣就好。
- 不要貼 API 金鑰。
- 附上版本：啟動後視窗裡「補貼查詢助手 v…」那一行，或解壓縮資料夾裡 `README.txt` 的第一行。

這裡不是主管機關，不能代替它們判定你能不能申請。申請進度與個案問題請洽主管機關。

---

## 🚧 已知限制

結果僅供參考，不是核定結果：能不能申請、實際領多少，以主管機關的審查為準。目前還在公開測試期（版本號開頭是 0），下面這些還沒做：

- **規定改版時不會自動更新**：規則表與法規原文隨版本發布，租金補貼的規則表是 2026-07-08 的版本，其他補助是 2026-07-27 的版本。發現規定已經改版時請[回報](#-回報問題)。
- **只涵蓋上面列的五項補助**：沒有列出來的補助，不代表你不能申請。就業促進津貼只能在問答裡查規定，健檢還沒有納入。
- **租金補貼沒有檢查租金上限**：作業規定第五點規定每月租金不得超過附表二的上限，超過就不能申請；健檢與試算還不會問租金，也不會提醒。算出來的是每月最高金額，實際補貼不會超過你付的租金。
- **健檢和問卷的資料是分開的**：兩邊要各填一次。
- **沒有一次清除健檢資料的按鈕**：要在瀏覽器的設定裡清除這個網站的資料。
- **問答可能答錯**：AI 可能漏掉條件，或引用到相近但不是最準的一句。重要的事情請點開原文確認。沒有出處的金額會被擋下，但全語料模式（`RENT_CHAT_MODE=fullcontext`）擋得比較鬆，因為整份法規裡多半找得到相同的數字（[ADR 0001](docs/adr/0001-amounts-come-from-the-rule-engine.md)）。
- **預設的檢索只看字面**：沒有另外設定嵌入與重排服務時，問法和法規的用詞差很多就可能找不到，換成法規的用詞再問一次通常有幫助。
- **「思考模式」的按鈕在預設的問答模式沒有作用**：只有全語料模式會照按鈕切換；預設的檢索模式要在 `backend/.env` 設 `RENT_LLM_ENABLE_THINKING=1`。

不會改變的設計：

- **問答不會告訴你能領多少**：金額與資格只由規則表算，請用健檢或試算（[ADR 0001](docs/adr/0001-amounts-come-from-the-rule-engine.md)）。

---

## 🔧 開發者指南

這一節給要改程式的人。一般使用者照上面的[安裝](#-安裝)使用發布包即可。

### 開發環境

要先安裝 Git、Python 3.12 與 Node 24（版本照 `frontend/.nvmrc`）。

```powershell
git clone https://github.com/Wade0325/subsidy-agent.git
cd subsidy-agent
git config core.hooksPath .githooks            # commit 與 push 前的檢查，見「執行測試」
# commit 的作者名稱與信箱是公開的：用 https://github.com/settings/emails 上寫的 noreply 信箱，不用個人信箱
git config user.name "<GitHub 帳號>"
git config user.email "<ID>+<GitHub 帳號>@users.noreply.github.com"

py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
npm ci --prefix frontend

cd backend
.\.venv\Scripts\python.exe -m ingest.build_index    # 建立法規索引，沒有它問答會查不到東西
```

macOS 與 Linux 用 `python3.12 -m venv backend/.venv`，之後的 `backend\.venv\Scripts\python.exe` 都換成 `backend/.venv/bin/python`。

後端與前端各開一個終端機執行，然後開啟 <http://127.0.0.1:5174>；前端把 `/api` 轉到 8000。API 文件在 <http://127.0.0.1:8000/docs>。

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --reload-dir app --port 8000
```

```powershell
cd frontend
npm run dev
```

在 Git Bash、macOS 或 Linux 也可以用 `./start.sh` 一次開兩個，或用 `./start.sh back`、`./start.sh front` 只開一個。

畫面寫「無法連線到試算服務」時，是後端沒有啟動：<http://127.0.0.1:8000/api/health> 要回 `{"ok":true}`。瀏覽器的 Console 會印出每次 API 的往來（`[api →]`、`[api ←]`）與流程（`[flow]`），不印填的內容與提問；沒接住的錯誤只印種類（`[fatal]`），要看訊息與堆疊時，在 Chrome 開發者工具的 Sources 勾選「Pause on uncaught exceptions」。

#### 環境變數

都是選用的。要設定時把 `backend/.env.example` 複製成 `backend/.env`，每一項的說明都在裡面；`backend/.env` 不進版控。常用的有：

| 變數 | 用途 |
|------|------|
| `DASHSCOPE_API_KEY` | 阿里雲百煉的金鑰，沒有時問答只列法規原文 |
| `RENT_LLM_BASE_URL`、`RENT_LLM_API_KEY`、`RENT_LLM_MODEL` | 換成其他 OpenAI 相容的端點、金鑰與模型；那個端點要能接受 `enable_thinking` 參數 |
| `RENT_CHAT_MODE` | 問答模式：`rag`（檢索模式，預設）或 `fullcontext`（全語料模式） |
| `RENT_RAG_AGENTIC` | `1` 開啟代理檢索 |
| `RENT_EMBED_URL`、`RENT_RERANK_URL` | 嵌入與重排服務（llama.cpp server）的位址，沒有時用內建的替身。換了嵌入服務要用 `python -m ingest.build_index --full` 重建索引 |
| `QDRANT_PATH`、`QDRANT_URL` | 索引的資料夾，或改連 Qdrant server |
| `RENT_LOG_LEVEL` | `DEBUG` 讓視窗也印出提問、改寫的查詢與模型的輸出；印出來的內容不要貼到 GitHub |

本機的索引同一時間只能有一個程式開著：後端在執行時，不能另外跑建索引或評測，除非用 `QDRANT_PATH` 指到別的資料夾。

### Docker 模式（開發用）

> ⚠️ Docker 模式只供開發，**不要開放到外網**：後端（8000）與前端（5174）綁在主機的所有網路介面上，防火牆沒擋時同一個網路的其他電腦連得到，而且沒有帳號與權限。要開放給別人用，見下面的「對外開放」。

只需要 Docker Desktop，不必安裝 Python 與 Node。第一次啟動時自動建立法規索引；要用 AI 回答時先建好 `backend/.env`。

```powershell
.\dc.bat                            # 第一次 / 改了依賴後：build + up -d
.\dc.bat start                      # 只是要執行（不 build，最常用）
.\dc.bat stop                       # 收工：停止但保留容器
.\dc.bat logs backend-service       # 看單一服務的 log
.\dc.bat down                       # 停止並移除全部容器
.\dc.bat help                       # 看全部用法
```

開啟 <http://localhost:5174>。程式碼以 volume 掛載，改後端與前端都會自動更新。改了語料或切法時要重建索引：

```powershell
.\dc.bat stop
docker compose run --rm backend-service python -m ingest.build_index --full
.\dc.bat start
```

### 專案架構

兩條路分開：金額與資格走規則引擎，規定的說明走問答。試算的程式不能載入任何會連外部服務的模組，測試會檢查。

```
瀏覽器 ──/api/scan、/api/estimate──▶ 規則引擎（app/calc）──▶ 規則表（YAML）
   │                                                          ▲ 測試逐項比對
   │                                                  官方原文（reference/laws）
   │                                                          ▼ 切塊、建索引
   └────────/api/chat──────────────▶ 問答（app/chat）
                                        前置理解 → 檢索（向量＋BM25、重排）→ LLM 作答 → 出處核對 → 引用核對
```

#### 技術棧

| 層級 | 主要技術 |
|------|---------|
| 前端 | TypeScript 5.9、Vite 6、Tailwind CSS 4，沒有框架 |
| 後端 | Python 3.12、FastAPI 0.139、Pydantic 2、PyYAML |
| 問答 | Qdrant（本機模式）、中文 BM25、Qwen3 嵌入與重排（llama.cpp，選用）、阿里雲百煉的 Qwen（選用） |
| 測試 | pytest、Vitest、Playwright、ruff、basedpyright、ESLint |

#### 目錄概覽

```
subsidy-agent/
├── backend/
│   ├── app/
│   │   ├── main.py          # API：health、meta、estimate、scan、chat
│   │   ├── calc/            # 租金補貼的規則引擎與規則表（rules/）
│   │   │   └── schemes/     # 補助健檢：一個方案一個檔，規則表在 rules/
│   │   ├── chat/            # 問答：切塊、檢索、作答、引用與出處核對
│   │   └── schemas/         # API 的資料結構
│   ├── ingest/              # 抓法規、建立索引
│   └── eval/                # 評測與評測題（golden.yaml）
├── frontend/
│   ├── src/                 # main.ts（問答與試算）、scan.ts（補助健檢）、api.ts（和後端的通訊）
│   ├── e2e/                 # 瀏覽器測試
│   └── recordings/          # 錄影比對
├── reference/               # 官方文件；來源與版本登記在 sources.yaml
├── tests/                   # 後端與工具的測試：unit/、integration/
├── tools/                   # 檢查、發版與發布包
└── docs/                    # 決策紀錄（adr/）、代理的工作流程（agents/）與說明文件
```

#### 說明文件

用語的定義在 [`GLOSSARY.md`](GLOSSARY.md)，重要的決策在 [`docs/adr/`](docs/adr/)，程式碼的規範在 [`CODING_STANDARDS.md`](CODING_STANDARDS.md)。下面幾份是 2026 年 7 月寫的深入說明，檔案位置、行號與測試的數量可能和現在不同：

- [後端程式流程與設計架構](docs/後端程式流程與設計架構.md)
- [RAG 流程完整報告](docs/RAG流程完整報告.md)
- [切塊設計與 RAG 資料處理全流程](docs/切塊設計與RAG資料處理全流程.md)
- [離線建庫逐行導讀](docs/離線建庫逐行導讀.md)
- [Agentic RAG 演示](docs/Agentic-RAG-演示.md)

### 新增或更新補助的規則

1. 把官方原文放進 `reference/laws/`，來源、版本與授權登記在 `reference/sources.yaml`（[ADR 0008](docs/adr/0008-corpus-comes-from-official-sources.md)）。要讓問答也查得到，再加進 `backend/app/chat/parse.py` 的 `CORPUS`。「官方來源」的連結會自己指到那一條（`backend/app/chat/links.py`）；PDF 附表在內文寫上「（來源：網址#page=頁碼）」，官方網頁上只有附件時列進 `ATTACHMENT_ONLY_FILES`。
2. 數字寫進規則表：租金補貼在 `backend/app/calc/rules/`，其他在 `backend/app/calc/schemes/rules/`，檔名帶日期，程式讀日期最新的那一份。每一組數字附上看得到它的官方網址。
3. 在 `tests/unit/test_rules_conformance*.py` 加上和原文比對的測試（[ADR 0002](docs/adr/0002-rule-tables-must-match-the-official-text.md)）。
4. 新的補助另外寫一個方案（`backend/app/calc/schemes/`，照現有的寫），登記在 `schemes/__init__.py` 的 `ALL_SCHEMES`。需要新的個人資料欄位時，後端的 `app/schemas/profile.py`、前端的 `src/api.ts` 與 `src/profile.ts` 一起加，測試會檢查有沒有漏。
5. 動到語料時重建索引，並照 [`docs/agents/merging.md`](docs/agents/merging.md) 跑評測。

### 執行測試

```powershell
backend\.venv\Scripts\python.exe tools/check.py           # 依序跑 folders → personal-data → ruff → basedpyright → pytest → ESLint → tsc → vitest → Playwright → ratchet
backend\.venv\Scripts\python.exe tools/check.py pytest    # 只跑指定的項目
```

測試不連外部服務，也不讀 `backend/.env`。瀏覽器測試（`frontend/e2e/`）起真的後端與前端，只有 LLM 是假的，索引建在暫存資料夾。第一次跑之前在 `frontend/` 裝一次 Chromium：

```powershell
cd frontend
npx playwright install chromium   # 只要一次；Playwright 升版後再裝一次
npm run test:browser              # 或從 repo 根目錄 backend\.venv\Scripts\python.exe tools/check.py playwright
```

clone 之後執行一次下面這行，讓 git 在每次 commit 前跑快的檢查（資料夾分類、個人資料與敏感資料、lint、型別檢查與棘輪；測試交給 CI），並在每次 push 前用前兩項檢查要推的每一個 commit。只影響開發用的 git checkout，發布包的使用者不需要：

```powershell
git config core.hooksPath .githooks
```

> `tools/check.py` 是唯一的檢查清單，CI 與 pre-commit 跑的也是它。資料夾分類（`tools/folders.py`）列出哪些資料夾的檔案可以上傳到 GitHub；`.env`、向量庫、錄影之類只留本機的檔案，commit 與 push 時都會被擋下。新增最上層的資料夾或根目錄的檔案時，先在那裡分類。型別檢查只擋新增的錯誤：既有的 Python 錯誤記在錯誤清單 `.basedpyright/baseline.json`；ratchet 確認它和前端的 `// @ts-nocheck` 都沒有比 `origin/main` 多。修掉清單裡的錯誤時，basedpyright 會自己改寫錯誤清單，記得把它一起 commit。
>
> 個人資料與敏感資料不能上 GitHub，推上去就公開了，之後刪掉也還看得到。`tools/personal_data.py` 檢查檔案、commit 訊息、作者信箱，以及 PR 的標題與內文，找個人信箱、手機、身分證字號、內部網路位址、有使用者名稱的資料夾路徑與金鑰。姓名、地址、圖片與 PDF 裡的字它看不出來，上傳前自己看過。要貼到 issue、PR 或留言的文字，先存成檔案再用 `python -m tools.personal_data file <檔案>` 查一次。從 fork 來的 commit 不查作者與提交者自己的信箱，用哪一個是他們的決定。hook 執行的是目前分支裡的檢查，這項檢查加進來之前開的分支，先合併 `main` 再 push。

### 錄影比對畫面的改動（開發者工具）

`frontend/recordings/` 把改前、改後兩個版本照同一份操作腳本各錄一次，照步驟對齊成一頁比對頁：兩支錄影並排同步播放，每一步做完時的截圖逐像素比對，標出哪一步的畫面不同、不同在哪裡。改到畫面的 PR 用它把改動給人看。LLM 是假的，資料寫在暫存資料夾。

```powershell
cd frontend
node recordings/compare.js --flow scan   # HEAD 與 origin/main 的分岔點 vs. 這份工作目錄
```

準備、輸出與操作腳本的寫法見 [`frontend/recordings/README.md`](frontend/recordings/README.md)。

### 評測問答品質

評測題在 `backend/eval/golden.yaml`，分四類：檢索、代理行為、防護與引用準確度。它會連你設定的嵌入、重排與 LLM 服務，所以不在 `tools/check.py` 裡。在 `backend/` 執行：

```powershell
.\.venv\Scripts\python.exe -m eval.run_eval --kind retrieval                                  # 檢索：不呼叫 LLM，沒有費用
.\.venv\Scripts\python.exe -m eval.run_eval --kind citation --chat-mode fullcontext           # 引用準確度，會呼叫 LLM
.\.venv\Scripts\python.exe -m eval.run_eval --kind citation --chat-mode rag --compare-check   # 同一份答案比較引用核對前後
```

引用準確度由 LLM 判讀三個數字：句子涵蓋率（一句話的標記合起來是否支持它）、標記精準率（每個標記各自是否支持）、依據標到率（標準依據有沒有被標到）。哪些 PR 要跑、怎麼判定見 [`docs/agents/merging.md`](docs/agents/merging.md)。

### 建置發布包

```powershell
npm run build --prefix frontend
backend\.venv\Scripts\python.exe -m tools.release_zip build v0.1.1.106
backend\.venv\Scripts\python.exe -m tools.release_zip check build/subsidy-agent-v0.1.1.106.zip
```

產出 `build/subsidy-agent-v0.1.1.106.zip`，三種作業系統共用。裡面是後端、建置好的前端與官方文件，Python 套件由使用者第一次啟動時從 PyPI 安裝。後端與官方文件只收 git 追蹤的檔案，沒進版控的東西不會被打包；`check` 再確認一次沒有 `.env`、向量庫之類的執行期資料。

發布包的啟動程式是 `tools/release/start.py`：在解壓縮的資料夾裡建虛擬環境、安裝依賴、建立索引，再啟動伺服器，只綁 `127.0.0.1`。支援的 Python 版本寫在它的 `MIN_PYTHON` 與 `MAX_PYTHON`，要改時先確認釘版的依賴在那一版都有現成的安裝檔，並跟著改 `start.bat`、`README.txt`（都在 `tools/release/`）、本 README 與 `.github/workflows/first-launch.yml`；測試會檢查有沒有漏。

CI 的 `package` job 在每個 PR 上也建置並檢查一次，不上傳、不發布。

### 版本號與發版

版本號寫成 `vA.B.C.N`，例如 `v0.1.1.106`（[ADR 0007](docs/adr/0007-four-part-versions-and-button-releases.md)）：

- **N**：這個 commit 是 main 上的第幾個 commit（`git rev-list --count --first-parent`），只增不減，PR 裡面的 commit 不算；只看 N 就找得到 commit。
- **C**：包版的次數。每按一次「發測試版」加 1；合併進來的 commit 帶最近一次包版的 C，還沒包過版時是 0。
- **A.B**：`tools/versioning.py` 的 `BASE`，只用 PR 改。A 等公開測試期結束才變 1；A 或 B 一變，C 從 0 重來，N 照算。

每次合併到 main，GitHub Actions（`.github/workflows/tag-main.yml`）在那個 commit 上建 commit 的 tag，例如 `v0.1.0.106`，`git checkout v0.1.0.106` 就拿到那一版；這些 tag 不建置、不發布。有些號碼可能空著，原因見 ADR 0007。

發版用兩個按鈕，都在 GitHub 的 [Actions](https://github.com/Wade0325/subsidy-agent/actions) 頁：左邊選 workflow，按「Run workflow」，分支選 main。

1. **發測試版**（`.github/workflows/release.yml`）：算出版本號、建包版 tag，跑一次完整的 CI 並建置，先建草稿 Release、上傳附件，確認附件齊全、大小與 SHA-256 都對之後，以 Pre-release 公開，標題「補貼查詢助手 v0.1.1.106（測試中）」。release notes 的「已知限制」取自本 README 的[已知限制](#-已知限制)。任何一步失敗都只留下草稿，workflow 會刪掉它（tag 不動），不會半發布；在那次執行按「Re-run failed jobs」，版本號不變。勾「試跑」時一樣跑 CI、建置與首次啟動，但不建 tag、不發布，附件留在那次執行的 Artifacts 7 天；試跑可以選 main 以外的分支，在合併前驗證改到發布流程的 PR。
2. **轉正式版**（`.github/workflows/promote.yml`）：填版本號、選結果。通過時把同一個 Release 改成正式版並標成 Latest，標題拿掉「（測試中）」，附件不重建，使用者拿到的 zip 就是測過的那一個；沒通過時標題改成「（未通過，請勿使用）」，留在 Releases 頁，修好之後再發一次測試版（C 再加 1）。

附件、標題與 release notes 由 `tools/release_assets.py` 產生與檢查。兩個按鈕之間跑發布前固定流程：

| 步驟 | 做什麼 | 誰做 |
|---|---|---|
| 1. 發測試版 | 按「發測試版」 | 維護者，或維護者在 thread 請代理按 |
| 2. 建置並發 Pre-release | 上面的自動流程 | 自動 |
| 3. 下載驗證 | 下載這個 Pre-release 的附件，SHA-256 對 `SHA256SUMS`，解壓檢查結構 | 代理 |
| 4. 乾淨環境首次啟動 | 「發測試版」建置完自動跑（`.github/workflows/first-launch.yml`）：在 GitHub 的 Windows、Linux 與 macOS 機器上解壓縮、首次啟動、問幾個 API，再啟動一次確認不會重新安裝，結果在那次執行的頁面。網路不穩而失敗時，到 Actions 選「乾淨環境首次啟動」、填版本號，從 Release 下載再測一次 | 自動 |
| 5. 介面整套走一遍 | 在這個版本的 commit 上跑瀏覽器測試與三份錄影比對（和上一個正式版比），LLM 是假的 | 代理 |
| 6. 問答評測 | 用維護者的 LLM 與嵌入服務跑評測，通過的題數不能比上一個正式版少。會產生費用，先徵得維護者同意 | 代理 |
| 7. 試用（可略） | 用這個 Pre-release 實際查一次 | 維護者 |
| 8. 轉正式版 | 按「轉正式版」 | 維護者 |

tag 的規則：repo 有一條 ruleset 限制 `v*` tag 的更新與刪除（不限制建立），tag 建了就不能移動或刪除，版本號和 commit 的對應永遠不變。不要手動建或推 `v*` tag：版本號由上面的 workflow 算，手動建的 tag 會讓 C 或 N 對不上。代理也不建、不推 tag，「發測試版」與「轉正式版」只在維護者在 thread 明確要求時才按（[`docs/agents/merging.md`](docs/agents/merging.md)）。

### 對外開放（分享給別人用）

前端建置後由後端用同一個埠提供，再用 Cloudflare Tunnel 取得公開的 HTTPS 網址：

```powershell
npm run build --prefix frontend        # 改了前端要重跑
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --no-access-log   # 不加 --reload；存取紀錄會印出訪客的 IP，所以關掉

# 另開一個終端機；免帳號，網址每次重啟會變
cloudflared tunnel --url http://127.0.0.1:8000
```

開放之前先想清楚這幾件事：

- **別人填的內容會經過你的電腦**：算完就丟，也不會印在執行紀錄裡。不要設 `RENT_LOG_LEVEL=DEBUG`，它會印出別人的提問。
- **問答會用你的 LLM 額度**：每個 IP 每 5 分鐘限 10 題（`RENT_RATE_LIMIT`、`RENT_RATE_WINDOW`）。它用 `X-Forwarded-For` 的第一段認人，這個標頭可以偽造，擋不住有心人；要長期開放時，在 Cloudflare 另外設限流，並替金鑰設用量上限。
- **沒有帳號與權限**：拿到網址的人都能用，API 文件（`/docs`）也看得到。

---

## 📝 授權

本專案採用 [Apache License 2.0](LICENSE)，理由見 [ADR 0006](docs/adr/0006-license-apache-2.md)。

`reference/` 的法規與政府文件不是本專案的著作，來源與使用條件見 [`reference/sources.yaml`](reference/sources.yaml) 與 [`NOTICE`](NOTICE)。Python 套件由使用者第一次啟動時從 PyPI 安裝，各依自己的授權。

---

<div align="center">
  <p>Made with ❤️ by Wade</p>
  <p>
    <a href="https://github.com/Wade0325/subsidy-agent">⭐ Star</a> •
    <a href="https://github.com/Wade0325/subsidy-agent/issues">🐛 Issues</a> •
    <a href="https://github.com/Wade0325/subsidy-agent/pulls">✨ PR</a>
  </p>
</div>
