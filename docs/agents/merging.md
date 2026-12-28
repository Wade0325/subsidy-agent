# 從開工到合併

開始改動前讀一次，合併前再讀一次。push、開 PR 與合併都由代理自己做，不必先問。

1. **開工**：從 `origin/main` 開新分支。在 worktree 裡不帶使用者的 `backend/.env`（API 金鑰會產生費用），也不連使用者正在用的向量庫。
2. **commit 與 push 前**：git 的 pre-commit（`.githooks/pre-commit`）在每次 commit 前跑快的檢查（資料夾分類、個人資料與敏感資料、lint、型別檢查與棘輪），pre-push（`.githooks/pre-push`）在每次 push 前檢查要推的每一個 commit；clone 之後執行一次 `git config core.hooksPath .githooks` 啟用，worktree 共用這個設定。不准跳過 hook 或檢查：不用 `--no-verify`（`git commit -n`）、不改 `core.hooksPath`、不用 `-c core.hooksPath=…` 之類的方式；檢查因為 main 上的問題失敗時，合併 main 或等修正的 PR，不繞過。
   - 上傳的檔案放在資料夾分類（`tools/folders.py`）裡可以上傳的資料夾。被擋下的檔案移出 commit、留在本機；要上傳的新資料夾或根目錄的檔案，先在那裡分類。
   - 個人資料與敏感資料的檢查（`tools/personal_data.py`）擋下時，照它印的做法改寫還沒推的 commit；誤判就把規則改準（單向門）。截圖與 PDF 它看不出來，打開看過再 commit。
   - 完整的 `tools/check.py` 交給 PR 上的 CI 跑，代理自己不跑，在雲端容器或使用者的電腦上都一樣。開發中照常跑和改動有關的單項（`tools/check.py <項目>`）或單一測試檔。CI 只在 PR、push 到 main 與每週排程時跑，光 push 分支不會跑，所以 push 之後就開 PR，結果在第 5 步看。使用者要求現在就在雲端容器或自己的電腦上跑完整檢查時，照做。
   - skill 或其他指示要求「跑一次完整測試」時，在這個 repo 指的就是 PR 上的 `check`：commit、push、開 PR，`check` 綠燈才算全綠。
   - 只改 `docs/` 底下與根目錄 `*.md` 的 PR，CI 會跳過測試，但有測試讀 `README.md` 與這份文件。這種 PR 開之前，自己跑一次 `tools/check.py pytest`。
3. **改到畫面時**：開 PR 前用錄影比對（`frontend/recordings/`，用法見它的 README）把改前與改後各錄一次。它自己起兩個 app，LLM 是假的，向量庫建在暫存資料夾，不讀 `backend/.env`。比對結果決定能不能自己合併，見下面例外的「改到畫面的 PR」。
   - 操作腳本要走過這次改到的畫面。`flows/` 裡沒有合適的就照 README 寫一份：在任何兩個版本上都能跑的，放進 `flows/` 跟 PR 一起 commit；用了 `only`、只對這次改動有意義的，放在 repo 外面。
   - 錄影比對走不到的畫面（例如要真的 LLM 才會出現的回答），在瀏覽器實際操作一次。在 worktree 起一個獨立的 app：`frontend/` 先 `npm run build`，再在 repo 根目錄執行 `python -m tools.recording_app --data <暫存資料夾> --static frontend/dist --port <沒用到的埠>`，用瀏覽器開那個埠；資料只寫進暫存資料夾。要看全語料模式時加 `--chat-mode fullcontext`。
   - 不要在 worktree 啟動第二套 Docker stack：容器名稱與埠號是固定的，會和使用者正在跑的那套衝突。
4. **PR 內文**：照 `.github/pull_request_template.md` 的段落寫；用 `--body-file` 開 PR 時範本不會自動套用，用 `pr` skill 時照範本開頭寫的對應。CI 檢查「使用者看得到的變更」那一段有內容。標題、內文、issue 與留言一貼上去就公開：先寫成檔案，用 `python -m tools.personal_data file <檔案>` 查過再送出（內文用 `--body-file`）。
   - 改到畫面時，「畫面」貼錄影比對的步驟摘要（輸出的 `summary.md`），寫出不同的地方是不是預期的；手動操作的部分寫出點了什麼、看到什麼。`logs/` 有本機的路徑，不貼。沒有改到畫面就寫「無畫面變更」。
   - 動到下列路徑的 PR 是單向門，內文要標明：`CLAUDE.md`、`docs/agents/`、`.githooks/`、`.gitattributes`、`.github/`、`.gitignore`、進版控的 `.claude/` 檔案；閘門的設定 `tools/check.py`、`tools/folders.py`、`tools/personal_data.py`、`tools/uploads.py`、`tools/typecheck_py.py`、`tools/ratchet.py`、`ruff.toml`、`pytest.ini`、`frontend/eslint.config.js`、`pyrightconfig.json`、`.basedpyright/baseline.json`、`frontend/tsconfig.json`；錄影比對的判定 `frontend/recordings/compare.js`、`frontend/recordings/lib/`；依賴 `backend/requirements*.txt`、`frontend/package.json`、`frontend/package-lock.json`；發布包 `tools/release_zip.py`、`tools/release/`；版本號的算法 `tools/versioning.py`（建了的 tag 不能移動或刪除）。CI 照這份清單在 PR 上留言列出動到的檔案（`tools/pr_checks.py`）。單向門一樣由代理自己驗證、自己合併：在「證據」寫明怎麼驗證，例如用全新的無頭 session 實測設定與 hook。
5. **合併**：ruleset 是唯一的關卡，對代理沒有例外。
   1. 等 `gh pr checks <PR> --watch` 全綠，綠燈之後才回報；紅燈就讀 CI 的日誌自己修，在自己的環境只重跑失敗的那一項（`tools/check.py <項目>`），push 後回到 1。等很久時放到背景執行並設逾時；結束前停掉自己啟動的背景指令。
      - 「Claude 審查」（`.github/workflows/claude-review.yml`）也在這些檢查裡：PR 開啟或草稿轉為 ready 時，它在 PR 上留行內留言與一則總結。綠燈之後逐條處理：改掉，或回覆不改的理由（行內留言回在那則底下，總結裡的寫成 PR 的一則留言）。為了審查改了程式時，貼上 `agent:review` 標籤重審一次，再處理一次重審報的，就可以合併。
      - 審查沒跑完時，留言會寫原因（例如額度用完或 token 到期）：貼 `agent:review` 再試一次；還是沒跑完就告訴使用者，等它跑完再合併。檢查裡沒有「Claude 審查」時（例如開 PR 時有衝突，GitHub 不觸發），解完衝突後貼 `agent:review`。
   2. 狀態是 `BEHIND` 時執行 `gh pr update-branch`，回到 1。
   3. `gh pr merge --squash`，不加 `--admin` 或 `--delete-branch`。PR 有好幾個 commit 時，commit 訊息用 `--subject` 與 `--body-file` 自己寫，和 PR 內文一樣先查過：標題是 PR 標題加 `(#<PR>)`，內文用幾行寫做了什麼（預設會把每個 commit 的訊息整串接起來）；只有一個 commit 時用預設的。auto 模式的分類器擋下合併時，不換別的方法繞過，請使用者明確說「合併 #<PR>」。
   4. 遠端分支沒有自動刪除時，手動刪掉。要移除 worktree 時，先跑 `git -C <worktree> status --ignored --porcelain`，把被忽略、但還要留的產出（例如誤寫在 worktree 裡的研究筆記）搬到研究區；`git worktree remove` 會不經警告就刪掉它們。

例外：

- **改到畫面的 PR**：錄影比對的結論是「N 步的畫面都相同」，而且沒有只能手動操作的畫面時，照常自己合併。有任何一步不是「相同」（不同、只有改前或只有改後、失敗、沒有執行），或有只能手動操作的畫面，就把比對頁給使用者看（輸出的資料夾裡 `logs/` 以外的檔案，入口是 `index.html`；手動操作的部分附截圖），等使用者明確說可以再合併。使用者要求修改時，改完重錄一次再給使用者看。
- **代理驗不了的 PR**：等使用者在本機驗證並回報通過再合併。包括要連使用者的嵌入或重排服務、而代理連不到的改動。
- **需要評測的 PR**（CI 的路徑提醒標出「要跑評測」）：代理自己跑評測，和 main 比較。
  - CI 照資料夾判定（`tools/pr_checks.py`）：動到 `backend/app/chat/`、`backend/ingest/` 或 `reference/`。決定問答找到哪些原文、寫出什麼的程式都放在前兩個資料夾，新模組也放進去（`tests/unit/test_conventions.py` 守住）。唯一的例外是檢索模式的流程（`backend/app/main.py` 的 `_rag_events`）：改到它呼叫 `app/chat` 的順序或傳進去的內容時，CI 不會提醒，一樣要跑。
  - 在 `backend/` 用 `python -m eval.run_eval` 對 main 與 PR 各跑一次同樣的題目：同一個 LLM 模型、同一個嵌入與重排服務，索引各自用 `python -m ingest.build_index --full` 建在自己的 `QDRANT_PATH`。`--json` 的結果存在研究區（位置見 `CLAUDE.md`）。
  - 檢索題（`--kind retrieval`）不呼叫 LLM，直接跑。沒有設定嵌入與重排服務時用內建的替身，PR 內文要寫明：替身只看得出切塊與 BM25 的差別，看不出語意檢索的差別。
  - 其他三類（`agentic`、`guard`、`citation`）會把題目送到使用者設定的 LLM 供應商並產生費用：先告訴使用者要跑哪幾類、幾題、跑幾次，得到同意再跑。使用者沒有同意時不合併。
  - 通過的題數沒有變少，`citation` 的句子涵蓋率、標記精準率與依據標到率也沒有變低，才自己合併。LLM 每次的輸出不同，變少或變低時再各跑一次確認；還是一樣就停下來，把差異貼在 PR 上，等使用者決定。
  - 只改註解或型別、輸出不可能變時，不必跑：在「評測摘要」寫明理由。
- **規則表的數字**：改到 `backend/app/calc/` 底下的金額、級距或條件時，數字要對得回 `reference/` 的官方原文（`docs/adr/0002`），並附上那一條原文的位置。官方來源互相矛盾，或查不到原文時，停下來問使用者，不自己選一個。
- **tag 與發版**：只推分支，不在本機或用 git 建立、推送任何 tag。commit 的 tag 由「合併時打 tag」（`tag-main.yml`）在合併到 main 時自動建立，包版 tag 由「發測試版」建立（`docs/adr/0007`）。「發測試版」與「轉正式版」只在使用者在 thread 明確要求時才觸發：Pre-release 一發就公開，轉正式版會換掉 Latest。「發測試版」的試跑（`dry_run`）不建 tag、不發布，可以自己跑。
